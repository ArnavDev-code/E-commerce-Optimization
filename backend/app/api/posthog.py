"""PostHog & multi-provider integration API endpoints."""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Any, Dict, List, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.auth import get_current_store
from app.database import get_db
from app.integrations.connectors.posthog.client import (
    PostHogAuthError,
    PostHogClientError,
    PostHogPermissionError,
    PostHogRateLimitError,
    normalize_posthog_endpoint,
)
from app.integrations.connectors.posthog.connector import PostHogConnector
from app.integrations.connectors.posthog.schemas import (
    PostHogConnectRequest,
    PostHogConnectionStatusResponse,
    PostHogProjectSelectRequest,
    PostHogProjectSummary,
    PostHogProjectsResponse,
    PostHogSyncRequest,
    PostHogSyncResponse,
)
from app.integrations.registry import ConnectorRegistry
from app.models.connection import DataSourceConnection
from app.models.store import ConnectedStore
from app.utils.security import encrypt_token

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/integrations", tags=["Integrations"])


@router.get("/providers")
def list_available_providers(
    store: Annotated[ConnectedStore, Depends(get_current_store)],
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """List all registered analytics providers and their sanitized status for the current store."""
    connections = db.execute(
        select(DataSourceConnection).where(DataSourceConnection.store_id == store.id)
    ).scalars().all()
    conn_by_provider = {c.provider: c for c in connections}

    providers: List[Dict[str, Any]] = []
    for meta in ConnectorRegistry.list_provider_metadata():
        prov = str(meta["provider"])
        conn = conn_by_provider.get(prov)
        providers.append(
            {
                **meta,
                "is_connected": bool(conn and conn.connection_status == "connected"),
                "connection_status": conn.connection_status if conn else "disconnected",
                "provider_property_id": conn.provider_property_id if conn else None,
                "provider_property_name": conn.provider_property_name if conn else None,
                "provider_endpoint": conn.provider_endpoint if conn else None,
                "last_sync_at": conn.last_sync_at if conn else None,
            }
        )

    return {"providers": providers}


@router.post("/posthog/connect", response_model=PostHogConnectionStatusResponse)
def connect_posthog(
    payload: PostHogConnectRequest,
    store: Annotated[ConnectedStore, Depends(get_current_store)],
    db: Session = Depends(get_db),
) -> PostHogConnectionStatusResponse:
    """Validate PostHog Personal API Key and save encrypted connection for this store."""
    if payload.auth_type not in ("personal_api_key", "api_key"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Manual PostHog connections require a Personal API Key (auth_type='personal_api_key').",
        )

    try:
        normalized_endpoint = normalize_posthog_endpoint(payload.endpoint)
        connector = PostHogConnector(db=db, store_id=store.id)
        connector.validate_credentials(
            {"api_key": payload.api_key, "endpoint": normalized_endpoint}
        )
    except PostHogPermissionError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc),
        )
    except PostHogAuthError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
        )
    except PostHogRateLimitError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(exc),
        )
    except PostHogClientError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        )

    now = datetime.now(timezone.utc)
    stmt = select(DataSourceConnection).where(
        DataSourceConnection.store_id == store.id,
        DataSourceConnection.provider == "posthog",
    )
    conn = db.execute(stmt).scalar_one_or_none()
    encrypted_key = encrypt_token(payload.api_key.strip())

    if not conn:
        cfg: Dict[str, Any] = {}
        if payload.event_mapping:
            cfg["event_mapping"] = payload.event_mapping
        if payload.property_mapping:
            cfg["property_mapping"] = payload.property_mapping
        conn = DataSourceConnection(
            store_id=store.id,
            provider="posthog",
            auth_type=payload.auth_type,
            provider_endpoint=normalized_endpoint,
            encrypted_access_token=encrypted_key,
            connection_status="connected",
            last_validated_at=now,
            config_json=cfg or None,
        )
        db.add(conn)
    else:
        conn.auth_type = payload.auth_type
        conn.provider_endpoint = normalized_endpoint
        conn.encrypted_access_token = encrypted_key
        conn.connection_status = "connected"
        conn.last_validated_at = now
        conn.last_sync_error = None
        cfg = dict(conn.config_json or {})
        if payload.event_mapping is not None:
            cfg["event_mapping"] = payload.event_mapping
        if payload.property_mapping is not None:
            cfg["property_mapping"] = payload.property_mapping
        conn.config_json = cfg or None

    db.commit()
    db.refresh(conn)

    connector = PostHogConnector(db=db, store_id=store.id, connection=conn)
    return PostHogConnectionStatusResponse(**connector.get_sync_status())


@router.get("/posthog/status", response_model=PostHogConnectionStatusResponse)
def get_posthog_status(
    store: Annotated[ConnectedStore, Depends(get_current_store)],
    db: Session = Depends(get_db),
) -> PostHogConnectionStatusResponse:
    """Return current PostHog connection status without exposing credentials."""
    connector = PostHogConnector(db=db, store_id=store.id)
    return PostHogConnectionStatusResponse(**connector.get_sync_status())


@router.get("/posthog/projects", response_model=PostHogProjectsResponse)
def list_posthog_projects(
    store: Annotated[ConnectedStore, Depends(get_current_store)],
    db: Session = Depends(get_db),
) -> PostHogProjectsResponse:
    """Discover accessible PostHog projects for the connected store."""
    connector = PostHogConnector(db=db, store_id=store.id)
    conn = connector.get_connection()
    if not conn or conn.connection_status != "connected":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="PostHog is not connected. Please connect your API key first.",
        )

    try:
        raw_projects = connector.discover_resources()
    except PostHogPermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    except PostHogAuthError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc))
    except PostHogRateLimitError as exc:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc))
    except PostHogClientError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc))

    projects = [PostHogProjectSummary(**p) for p in raw_projects]
    return PostHogProjectsResponse(projects=projects, total_projects=len(projects))


@router.post("/posthog/project", response_model=PostHogConnectionStatusResponse)
def select_posthog_project(
    payload: PostHogProjectSelectRequest,
    store: Annotated[ConnectedStore, Depends(get_current_store)],
    db: Session = Depends(get_db),
) -> PostHogConnectionStatusResponse:
    """Save the selected PostHog project (and optional custom event mapping)."""
    connector = PostHogConnector(db=db, store_id=store.id)
    conn = connector.get_connection()
    if not conn or conn.connection_status != "connected":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="PostHog is not connected.",
        )

    try:
        connector.validate_project(payload.project_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))
    except PostHogPermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    except PostHogAuthError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc))
    except PostHogRateLimitError as exc:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc))
    except PostHogClientError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc))

    conn.provider_property_id = payload.project_id
    conn.provider_property_name = payload.project_name
    if payload.event_mapping is not None or payload.property_mapping is not None:
        cfg = dict(conn.config_json or {})
        if payload.event_mapping is not None:
            cfg["event_mapping"] = payload.event_mapping
        if payload.property_mapping is not None:
            cfg["property_mapping"] = payload.property_mapping
        conn.config_json = cfg

    db.commit()
    db.refresh(conn)
    return PostHogConnectionStatusResponse(**connector.get_sync_status())


@router.post("/posthog/sync", response_model=PostHogSyncResponse)
def trigger_posthog_sync(
    store: Annotated[ConnectedStore, Depends(get_current_store)],
    db: Session = Depends(get_db),
    payload: Optional[PostHogSyncRequest] = Body(default=None),
) -> PostHogSyncResponse:
    """Trigger initial or incremental synchronization from PostHog."""
    connector = PostHogConnector(db=db, store_id=store.id)
    conn = connector.get_connection()
    if not conn or conn.connection_status != "connected":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="PostHog is not connected.",
        )
    if not conn.provider_property_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please select a PostHog project before syncing.",
        )

    req = payload if isinstance(payload, PostHogSyncRequest) else PostHogSyncRequest()
    if (req.start_date is None) != (req.end_date is None):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Both start_date and end_date are required for a custom PostHog range.",
        )
    if (
        req.start_date is not None
        and req.end_date is not None
        and req.start_date > req.end_date
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="start_date must be on or before end_date.",
        )
    if req.incremental and req.start_date is not None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Custom date ranges cannot be combined with incremental sync.",
        )
    if req.incremental:
        result = connector.incremental_sync()
    elif req.start_date is not None and req.end_date is not None:
        result = connector.initial_sync(date_range=(req.start_date, req.end_date))
    else:
        end_d = datetime.now(timezone.utc).date()
        start_d = end_d - timedelta(days=req.days - 1)
        result = connector.initial_sync(date_range=(start_d, end_d))

    if not result.success:
        return PostHogSyncResponse(
            success=False,
            records_synced=0,
            events_processed=0,
            message="PostHog sync failed.",
            error=result.error_message,
        )

    return PostHogSyncResponse(
        success=True,
        records_synced=result.records_synced,
        events_processed=int(result.details.get("events_processed", 0)),
        message=(
            f"Successfully synced {result.details.get('events_processed', 0)} events "
            f"into {result.records_synced} metric records."
        ),
    )


@router.post("/posthog/disconnect")
def disconnect_posthog(
    store: Annotated[ConnectedStore, Depends(get_current_store)],
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Revoke/clear stored PostHog credentials for this store."""
    connector = PostHogConnector(db=db, store_id=store.id)
    connector.disconnect()
    return {"status": "disconnected", "message": "PostHog disconnected successfully."}
