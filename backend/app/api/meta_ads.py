"""Meta Ads API router for OAuth 2.0 (ads_read), ad account discovery, and Insights sync."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Annotated, Any, Dict, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query, status
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.auth import get_current_merchant, get_current_store
from app.config import get_settings
from app.database import get_db
from app.integrations.connectors.meta_ads.client import (
    MetaAdsAuthError,
    MetaAdsClientError,
    MetaAdsRateLimitError,
)
from app.integrations.connectors.meta_ads.connector import MetaAdsConnector
from app.integrations.connectors.meta_ads.oauth import (
    MetaOAuthError,
    build_meta_auth_url,
    exchange_code_for_token,
)
from app.integrations.connectors.meta_ads.schemas import (
    MetaAdAccountSummary,
    MetaAdAccountsResponse,
    MetaConnectionStatusResponse,
    MetaSelectAccountRequest,
    MetaSyncRequest,
    MetaSyncResponse,
)
from app.models.connection import DataSourceConnection
from app.models.merchant import Merchant
from app.models.store import ConnectedStore
from app.utils.security import (
    encrypt_token,
    generate_provider_oauth_state,
    verify_provider_oauth_state,
)

logger = logging.getLogger(__name__)
settings = get_settings()

router = APIRouter(prefix="/integrations/meta-ads", tags=["Meta Ads Integration"])


@router.get("/connect")
def initiate_meta_ads_oauth(
    merchant: Annotated[Merchant, Depends(get_current_merchant)],
    store: Annotated[ConnectedStore, Depends(get_current_store)],
) -> Dict[str, str]:
    """Generate Meta OAuth authorization URL with read-only ads_read scope."""
    state = generate_provider_oauth_state(store.id, "meta_ads_oauth")
    try:
        auth_url = build_meta_auth_url(state=state)
    except MetaOAuthError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return {"auth_url": auth_url}


@router.get("/callback")
def meta_ads_oauth_callback(
    code: Annotated[Optional[str], Query()] = None,
    state: Annotated[Optional[str], Query()] = None,
    error: Annotated[Optional[str], Query()] = None,
    db: Session = Depends(get_db),
):
    """Handle Meta OAuth callback, exchange token, and persist encrypted credentials."""
    frontend_redirect_base = f"{settings.FRONTEND_URL}/integrations"

    if error:
        return RedirectResponse(url=f"{frontend_redirect_base}?error=meta_ads_{error}")

    if not code or not state:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing code or state parameter in Meta callback.",
        )

    try:
        store_id = verify_provider_oauth_state(state, "meta_ads_oauth")
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid or expired Meta OAuth state: {exc}",
        )

    store = db.execute(
        select(ConnectedStore).where(ConnectedStore.id == store_id)
    ).scalar_one_or_none()
    if not store:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Associated store not found.")

    try:
        tokens = exchange_code_for_token(code)
    except MetaOAuthError as exc:
        logger.error("Meta OAuth token exchange failed: %s", exc)
        return RedirectResponse(url=f"{frontend_redirect_base}?error=meta_ads_exchange_failed")

    access_token = tokens["access_token"]
    expires_in = int(tokens.get("expires_in", 5184000))  # ~60 days for long-lived tokens
    now = datetime.now(timezone.utc)
    token_expiry = now + timedelta(seconds=expires_in)

    conn = db.execute(
        select(DataSourceConnection).where(
            DataSourceConnection.store_id == store.id,
            DataSourceConnection.provider == "meta_ads",
        )
    ).scalar_one_or_none()

    if not conn:
        conn = DataSourceConnection(
            store_id=store.id,
            provider="meta_ads",
            auth_type="oauth",
            encrypted_access_token=encrypt_token(access_token),
            token_expiry=token_expiry,
            granted_scopes="ads_read",
            connection_status="validating",
        )
        db.add(conn)
    else:
        conn.encrypted_access_token = encrypt_token(access_token)
        conn.token_expiry = token_expiry
        conn.granted_scopes = "ads_read"
        conn.connection_status = "validating"
        conn.last_sync_error = None

    db.commit()
    db.refresh(conn)
    if not MetaAdsConnector(db=db, store_id=store.id, connection=conn).test_connection():
        return RedirectResponse(url=f"{frontend_redirect_base}?error=meta_ads_validation_failed")
    return RedirectResponse(url=f"{frontend_redirect_base}?status=meta_ads_connected")


@router.get("/status", response_model=MetaConnectionStatusResponse)
def get_meta_ads_status(
    store: Annotated[ConnectedStore, Depends(get_current_store)],
    db: Session = Depends(get_db),
) -> MetaConnectionStatusResponse:
    connector = MetaAdsConnector(db=db, store_id=store.id)
    return MetaConnectionStatusResponse(**connector.get_sync_status())


@router.get("/accounts", response_model=MetaAdAccountsResponse)
def list_meta_ads_accounts(
    store: Annotated[ConnectedStore, Depends(get_current_store)],
    db: Session = Depends(get_db),
) -> MetaAdAccountsResponse:
    connector = MetaAdsConnector(db=db, store_id=store.id)
    conn = connector.get_connection()
    if not conn or conn.connection_status != "connected":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Meta Ads is not connected for this store.",
        )
    try:
        raw_accounts = connector.discover_resources()
    except MetaAdsAuthError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc))
    except MetaAdsRateLimitError as exc:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc))
    except MetaAdsClientError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc))

    accounts = [MetaAdAccountSummary(**a) for a in raw_accounts]
    return MetaAdAccountsResponse(accounts=accounts, total_accounts=len(accounts))


@router.post("/select-account", response_model=MetaConnectionStatusResponse)
def select_meta_ads_account(
    payload: MetaSelectAccountRequest,
    store: Annotated[ConnectedStore, Depends(get_current_store)],
    db: Session = Depends(get_db),
) -> MetaConnectionStatusResponse:
    connector = MetaAdsConnector(db=db, store_id=store.id)
    conn = connector.get_connection()
    if not conn or conn.connection_status != "connected":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Meta Ads is not connected for this store.",
        )

    acct_id = payload.ad_account_id.strip()
    if not acct_id.startswith("act_"):
        acct_id = f"act_{acct_id}"

    try:
        account = next(
            (item for item in connector.discover_resources() if item["ad_account_id"] == acct_id),
            None,
        )
    except MetaAdsAuthError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc))
    except MetaAdsRateLimitError as exc:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc))
    except MetaAdsClientError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc))
    if account is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Meta ad account is not accessible to this connection.",
        )

    conn.provider_property_id = acct_id
    conn.provider_property_name = account["name"]
    cfg = dict(conn.config_json or {})
    cfg["currency_code"] = account["currency"]
    cfg["time_zone"] = account["timezone_name"]
    conn.config_json = cfg
    db.commit()
    db.refresh(conn)
    return MetaConnectionStatusResponse(**connector.get_sync_status())


@router.post("/sync", response_model=MetaSyncResponse)
def sync_meta_ads_data(
    store: Annotated[ConnectedStore, Depends(get_current_store)],
    db: Session = Depends(get_db),
    payload: Optional[MetaSyncRequest] = Body(default=None),
) -> MetaSyncResponse:
    connector = MetaAdsConnector(db=db, store_id=store.id)
    req = payload if isinstance(payload, MetaSyncRequest) else MetaSyncRequest()
    if (req.start_date is None) != (req.end_date is None):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Both start_date and end_date are required for a custom Meta Ads range.",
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
        return MetaSyncResponse(
            success=False,
            records_synced=0,
            message="Meta Ads sync failed.",
            error=result.error_message,
        )
    return MetaSyncResponse(
        success=True,
        records_synced=result.records_synced,
        message=f"Successfully synced {result.records_synced} daily campaign records from Meta Ads.",
    )


@router.post("/disconnect")
def disconnect_meta_ads(
    store: Annotated[ConnectedStore, Depends(get_current_store)],
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    connector = MetaAdsConnector(db=db, store_id=store.id)
    connector.disconnect()
    return {"status": "disconnected", "message": "Meta Ads disconnected successfully."}
