"""Mixpanel integration API endpoints."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Annotated, Any, Dict, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.auth import get_current_store
from app.database import get_db
from app.integrations.connectors.mixpanel.client import (
    MixpanelAuthError,
    MixpanelClient,
    MixpanelClientError,
    MixpanelRateLimitError,
    base_url_for_region,
    validate_project_id,
)
from app.integrations.connectors.mixpanel.connector import MixpanelConnector
from app.integrations.connectors.mixpanel.schemas import (
    MixpanelConnectionStatusResponse,
    MixpanelConnectRequest,
    MixpanelSyncRequest,
    MixpanelSyncResponse,
)
from app.models.connection import DataSourceConnection
from app.models.store import ConnectedStore
from app.utils.security import encrypt_token

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/integrations/mixpanel", tags=["Integrations"])


def _http_error(exc: MixpanelClientError, default_status: int) -> HTTPException:
    if isinstance(exc, MixpanelAuthError):
        code = status.HTTP_401_UNAUTHORIZED
    elif isinstance(exc, MixpanelRateLimitError):
        code = status.HTTP_429_TOO_MANY_REQUESTS
    else:
        code = default_status
    return HTTPException(status_code=code, detail=str(exc))


@router.post("/connect", response_model=MixpanelConnectionStatusResponse)
def connect_mixpanel(
    payload: MixpanelConnectRequest,
    store: Annotated[ConnectedStore, Depends(get_current_store)],
    db: Session = Depends(get_db),
) -> MixpanelConnectionStatusResponse:
    """Validate a Mixpanel Service Account against the project and save it encrypted."""
    try:
        project_id = validate_project_id(payload.project_id)
        base_url = base_url_for_region(payload.region)
        MixpanelClient(
            username=payload.service_account_username,
            secret=payload.service_account_secret,
            project_id=project_id,
            region=payload.region,
        ).test_connection()
    except MixpanelClientError as exc:
        raise _http_error(exc, status.HTTP_400_BAD_REQUEST)

    now = datetime.now(timezone.utc)
    conn = db.execute(
        select(DataSourceConnection).where(
            DataSourceConnection.store_id == store.id,
            DataSourceConnection.provider == "mixpanel",
        )
    ).scalar_one_or_none()
    if not conn:
        conn = DataSourceConnection(store_id=store.id, provider="mixpanel")
        db.add(conn)

    cfg: Dict[str, Any] = dict(conn.config_json or {})
    cfg["service_account_username"] = payload.service_account_username.strip()
    if payload.event_mapping is not None:
        cfg["event_mapping"] = payload.event_mapping
    cfg.pop("tracked_stages", None)

    conn.auth_type = "service_account"
    conn.provider_endpoint = base_url
    conn.provider_property_id = project_id
    conn.provider_property_name = (payload.project_name or "").strip() or f"Mixpanel project {project_id}"
    conn.encrypted_access_token = encrypt_token(payload.service_account_secret.strip())
    conn.connection_status = "connected"
    conn.last_validated_at = now
    conn.last_sync_error = None
    conn.config_json = cfg
    db.commit()
    db.refresh(conn)

    return MixpanelConnectionStatusResponse(**MixpanelConnector(db, store.id, conn).get_sync_status())


@router.get("/status", response_model=MixpanelConnectionStatusResponse)
def get_mixpanel_status(
    store: Annotated[ConnectedStore, Depends(get_current_store)],
    db: Session = Depends(get_db),
) -> MixpanelConnectionStatusResponse:
    return MixpanelConnectionStatusResponse(**MixpanelConnector(db, store.id).get_sync_status())


@router.post("/sync", response_model=MixpanelSyncResponse)
def trigger_mixpanel_sync(
    store: Annotated[ConnectedStore, Depends(get_current_store)],
    db: Session = Depends(get_db),
    payload: Optional[MixpanelSyncRequest] = Body(default=None),
) -> MixpanelSyncResponse:
    """Pull funnel event counts from Mixpanel."""
    connector = MixpanelConnector(db, store.id)
    conn = connector.get_connection()
    if not conn or conn.connection_status != "connected" or not conn.provider_property_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Mixpanel is not connected.")

    req = payload if isinstance(payload, MixpanelSyncRequest) else MixpanelSyncRequest()
    if (req.start_date is None) != (req.end_date is None):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Both start_date and end_date are required for a custom range.",
        )
    if req.start_date and req.end_date:
        if req.start_date > req.end_date:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="start_date must be on or before end_date.",
            )
        if (req.end_date - req.start_date).days >= 90:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Mixpanel syncs cover at most 90 days at a time.",
            )
        if req.incremental:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Custom date ranges cannot be combined with incremental sync.",
            )

    if req.incremental:
        result = connector.incremental_sync()
    elif req.start_date and req.end_date:
        result = connector.initial_sync(date_range=(req.start_date, req.end_date))
    else:
        end_d = datetime.now(timezone.utc).date()
        result = connector.initial_sync(date_range=(end_d - timedelta(days=req.days - 1), end_d))

    if not result.success:
        return MixpanelSyncResponse(
            success=False,
            records_synced=0,
            message="Mixpanel sync failed.",
            error=result.error_message,
        )
    stages = result.details.get("tracked_stages") or []
    return MixpanelSyncResponse(
        success=True,
        records_synced=result.records_synced,
        events_processed=int(result.details.get("events_processed", 0)),
        message=(
            f"Synced {result.details.get('events_processed', 0)} events into "
            f"{result.records_synced} daily records"
            + (f" (tracking: {', '.join(s.replace('_', ' ') for s in stages)})." if stages else
               ". No funnel events (product viewed, add to cart, checkout) were found in this project.")
        ),
    )


@router.post("/disconnect")
def disconnect_mixpanel(
    store: Annotated[ConnectedStore, Depends(get_current_store)],
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    MixpanelConnector(db, store.id).disconnect()
    return {"status": "disconnected", "message": "Mixpanel disconnected successfully."}
