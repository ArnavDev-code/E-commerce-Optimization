"""Pydantic schemas for Google Ads integration endpoints."""

from __future__ import annotations

from datetime import date, datetime
from typing import List, Optional
from pydantic import BaseModel, Field


class GoogleAdsAccountSummary(BaseModel):
    customer_id: str
    descriptive_name: str
    currency_code: str = "USD"
    time_zone: Optional[str] = None
    is_manager: bool = False
    login_customer_id: Optional[str] = None


class GoogleAdsAccountsResponse(BaseModel):
    accounts: List[GoogleAdsAccountSummary]
    total_accounts: int
    warnings: List[str] = Field(default_factory=list)


class GoogleAdsSelectAccountRequest(BaseModel):
    customer_id: str
    descriptive_name: str
    currency_code: str = "USD"
    time_zone: Optional[str] = None
    login_customer_id: Optional[str] = None


class GoogleAdsConnectionStatusResponse(BaseModel):
    is_connected: bool
    connection_status: str
    provider_property_id: Optional[str] = None
    provider_property_name: Optional[str] = None
    login_customer_id: Optional[str] = None
    currency_code: Optional[str] = None
    time_zone: Optional[str] = None
    last_validated_at: Optional[datetime] = None
    last_sync_at: Optional[datetime] = None
    last_sync_error: Optional[str] = None
    token_expired: bool = False


class GoogleAdsSyncRequest(BaseModel):
    days: int = Field(default=30, ge=1, le=365)
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    incremental: bool = Field(default=False)


class GoogleAdsSyncResponse(BaseModel):
    success: bool
    records_synced: int
    message: str
    error: Optional[str] = None
