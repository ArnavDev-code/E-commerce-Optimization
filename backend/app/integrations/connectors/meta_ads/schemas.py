"""Pydantic schemas for Meta Ads integration endpoints."""

from __future__ import annotations

from datetime import date, datetime
from typing import List, Optional
from pydantic import BaseModel, Field


class MetaAdAccountSummary(BaseModel):
    ad_account_id: str
    account_id_numeric: Optional[str] = None
    name: str
    currency: str = "USD"
    timezone_name: Optional[str] = None
    account_status: Optional[int] = None


class MetaAdAccountsResponse(BaseModel):
    accounts: List[MetaAdAccountSummary]
    total_accounts: int


class MetaSelectAccountRequest(BaseModel):
    ad_account_id: str
    name: str
    currency: str = "USD"
    timezone_name: Optional[str] = None


class MetaConnectionStatusResponse(BaseModel):
    is_connected: bool
    connection_status: str
    provider_property_id: Optional[str] = None
    provider_property_name: Optional[str] = None
    currency_code: Optional[str] = None
    time_zone: Optional[str] = None
    last_validated_at: Optional[datetime] = None
    last_sync_at: Optional[datetime] = None
    last_sync_error: Optional[str] = None
    token_expired: bool = False


class MetaSyncRequest(BaseModel):
    days: int = Field(default=30, ge=1, le=365)
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    incremental: bool = Field(default=False)


class MetaSyncResponse(BaseModel):
    success: bool
    records_synced: int
    message: str
    error: Optional[str] = None
