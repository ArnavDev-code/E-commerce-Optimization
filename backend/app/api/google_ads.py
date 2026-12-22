"""Google Ads API router for OAuth 2.0, account discovery, selection, and sync."""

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
from app.integrations.connectors.google_ads.client import (
    GoogleAdsAuthError,
    GoogleAdsClientError,
    GoogleAdsRateLimitError,
)
from app.integrations.connectors.google_ads.connector import GoogleAdsConnector
from app.integrations.connectors.google_ads.oauth import (
    GoogleAdsOAuthError,
    build_google_ads_auth_url,
    exchange_code_for_tokens,
)
from app.integrations.connectors.google_ads.queries import normalize_customer_id
from app.integrations.connectors.google_ads.schemas import (
    GoogleAdsAccountSummary,
    GoogleAdsAccountsResponse,
    GoogleAdsConnectionStatusResponse,
    GoogleAdsSelectAccountRequest,
    GoogleAdsSyncRequest,
    GoogleAdsSyncResponse,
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

router = APIRouter(prefix="/integrations/google-ads", tags=["Google Ads Integration"])


@router.get("/connect")
def initiate_google_ads_oauth(
    merchant: Annotated[Merchant, Depends(get_current_merchant)],
    store: Annotated[ConnectedStore, Depends(get_current_store)],
) -> Dict[str, str]:
    """Generate the Google Ads OAuth 2.0 authorization URL for the active store."""
    state = generate_provider_oauth_state(store.id, "google_ads_oauth")
    try:
        auth_url = build_google_ads_auth_url(state=state)
    except GoogleAdsOAuthError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return {"auth_url": auth_url}


@router.get("/callback")
def google_ads_oauth_callback(
    code: Annotated[Optional[str], Query()] = None,
    state: Annotated[Optional[str], Query()] = None,
    error: Annotated[Optional[str], Query()] = None,
    db: Session = Depends(get_db),
):
    """Handle Google Ads OAuth callback, exchange code for tokens, and persist encrypted credentials."""
    frontend_redirect_base = f"{settings.FRONTEND_URL}/integrations"

    if error:
        return RedirectResponse(url=f"{frontend_redirect_base}?error=google_ads_{error}")

    if not code or not state:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing code or state parameter in Google Ads callback.",
        )

    try:
        store_id = verify_provider_oauth_state(state, "google_ads_oauth")
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid or expired Google Ads OAuth state: {exc}",
        )

    store = db.execute(
        select(ConnectedStore).where(ConnectedStore.id == store_id)
    ).scalar_one_or_none()
    if not store:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Associated store not found.")

    try:
        tokens = exchange_code_for_tokens(code)
    except GoogleAdsOAuthError as exc:
        logger.error("Google Ads token exchange failed: %s", exc)
        return RedirectResponse(url=f"{frontend_redirect_base}?error=google_ads_exchange_failed")

    access_token = tokens["access_token"]
    refresh_token = tokens.get("refresh_token")
    expires_in = int(tokens.get("expires_in", 3600))
    granted_scopes = tokens.get("scope", settings.GOOGLE_ADS_OAUTH_SCOPES)
    now = datetime.now(timezone.utc)
    token_expiry = now + timedelta(seconds=expires_in)

    conn = db.execute(
        select(DataSourceConnection).where(
            DataSourceConnection.store_id == store.id,
            DataSourceConnection.provider == "google_ads",
        )
    ).scalar_one_or_none()

    if not conn:
        conn = DataSourceConnection(
            store_id=store.id,
            provider="google_ads",
            auth_type="oauth",
            encrypted_access_token=encrypt_token(access_token),
            encrypted_refresh_token=encrypt_token(refresh_token) if refresh_token else None,
            token_expiry=token_expiry,
            granted_scopes=granted_scopes,
            connection_status="validating",
        )
        db.add(conn)
    else:
        conn.encrypted_access_token = encrypt_token(access_token)
        if refresh_token:
            conn.encrypted_refresh_token = encrypt_token(refresh_token)
        conn.token_expiry = token_expiry
        conn.granted_scopes = granted_scopes
        conn.connection_status = "validating"
        conn.last_sync_error = None

    db.commit()
    db.refresh(conn)
    if not GoogleAdsConnector(db=db, store_id=store.id, connection=conn).test_connection():
        return RedirectResponse(url=f"{frontend_redirect_base}?error=google_ads_validation_failed")
    return RedirectResponse(url=f"{frontend_redirect_base}?status=google_ads_connected")


@router.get("/status", response_model=GoogleAdsConnectionStatusResponse)
def get_google_ads_status(
    store: Annotated[ConnectedStore, Depends(get_current_store)],
    db: Session = Depends(get_db),
) -> GoogleAdsConnectionStatusResponse:
    connector = GoogleAdsConnector(db=db, store_id=store.id)
    return GoogleAdsConnectionStatusResponse(**connector.get_sync_status())


@router.get("/accounts", response_model=GoogleAdsAccountsResponse)
def list_google_ads_accounts(
    store: Annotated[ConnectedStore, Depends(get_current_store)],
    db: Session = Depends(get_db),
) -> GoogleAdsAccountsResponse:
    connector = GoogleAdsConnector(db=db, store_id=store.id)
    conn = connector.get_connection()
    if not conn or conn.connection_status != "connected":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Google Ads is not connected for this store.",
        )
    try:
        raw_accounts = connector.discover_resources()
    except GoogleAdsAuthError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc))
    except GoogleAdsRateLimitError as exc:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc))
    except GoogleAdsClientError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc))

    accounts = [GoogleAdsAccountSummary(**a) for a in raw_accounts]
    return GoogleAdsAccountsResponse(
        accounts=accounts,
        total_accounts=len(accounts),
        warnings=connector.discovery_warnings,
    )


@router.post("/select-account", response_model=GoogleAdsConnectionStatusResponse)
def select_google_ads_account(
    payload: GoogleAdsSelectAccountRequest,
    store: Annotated[ConnectedStore, Depends(get_current_store)],
    db: Session = Depends(get_db),
) -> GoogleAdsConnectionStatusResponse:
    connector = GoogleAdsConnector(db=db, store_id=store.id)
    conn = connector.get_connection()
    if not conn or conn.connection_status != "connected":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Google Ads is not connected for this store.",
        )

    try:
        cid = normalize_customer_id(payload.customer_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    try:
        account = next(
            (item for item in connector.discover_resources() if item["customer_id"] == cid),
            None,
        )
    except GoogleAdsAuthError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc))
    except GoogleAdsRateLimitError as exc:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc))
    except GoogleAdsClientError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc))
    if account is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Google Ads customer account is not accessible to this connection.",
        )

    conn.provider_property_id = cid
    conn.provider_property_name = account["descriptive_name"]
    cfg = dict(conn.config_json or {})
    cfg["login_customer_id"] = account.get("login_customer_id")
    cfg["currency_code"] = account.get("currency_code")
    cfg["time_zone"] = account.get("time_zone")
    conn.config_json = cfg
    db.commit()
    db.refresh(conn)
    return GoogleAdsConnectionStatusResponse(**connector.get_sync_status())


@router.post("/sync", response_model=GoogleAdsSyncResponse)
def sync_google_ads_data(
    store: Annotated[ConnectedStore, Depends(get_current_store)],
    db: Session = Depends(get_db),
    payload: Optional[GoogleAdsSyncRequest] = Body(default=None),
) -> GoogleAdsSyncResponse:
    connector = GoogleAdsConnector(db=db, store_id=store.id)
    req = payload if isinstance(payload, GoogleAdsSyncRequest) else GoogleAdsSyncRequest()
    if (req.start_date is None) != (req.end_date is None):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Both start_date and end_date are required for a custom Google Ads range.",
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
        return GoogleAdsSyncResponse(
            success=False,
            records_synced=0,
            message="Google Ads sync failed.",
            error=result.error_message,
        )
    return GoogleAdsSyncResponse(
        success=True,
        records_synced=result.records_synced,
        message=f"Successfully synced {result.records_synced} daily campaign records from Google Ads.",
    )


@router.post("/disconnect")
def disconnect_google_ads(
    store: Annotated[ConnectedStore, Depends(get_current_store)],
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    connector = GoogleAdsConnector(db=db, store_id=store.id)
    connector.disconnect()
    return {"status": "disconnected", "message": "Google Ads disconnected successfully."}
