"""Pydantic schemas for the Mixpanel integration endpoints."""

from __future__ import annotations

from datetime import date, datetime
from typing import Dict, Optional

from pydantic import BaseModel, Field


class MixpanelConnectRequest(BaseModel):
    service_account_username: str = Field(..., min_length=1, max_length=255)
    service_account_secret: str = Field(..., min_length=8, max_length=512)
    project_id: str = Field(..., min_length=1, max_length=32, description="Numeric Mixpanel project ID")
    project_name: Optional[str] = Field(default=None, max_length=255)
    region: str = Field(default="us", description="us | eu | in (Mixpanel data residency)")
    event_mapping: Optional[Dict[str, str]] = Field(
        default=None,
        description="Optional {funnel stage: Mixpanel event name}, e.g. {'add_to_carts': 'Added Item'}",
    )


class MixpanelConnectionStatusResponse(BaseModel):
    is_connected: bool
    connection_status: str
    auth_type: str = "service_account"
    region: Optional[str] = None
    provider_endpoint: Optional[str] = None
    provider_property_id: Optional[str] = None
    provider_property_name: Optional[str] = None
    service_account_username: Optional[str] = None
    last_validated_at: Optional[datetime] = None
    last_sync_at: Optional[datetime] = None
    last_sync_error: Optional[str] = None
    event_mapping: Optional[Dict[str, str]] = None
    tracked_stages: Optional[list[str]] = None


class MixpanelSyncRequest(BaseModel):
    days: int = Field(default=30, ge=1, le=90)
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    incremental: bool = Field(default=False)


class MixpanelSyncResponse(BaseModel):
    success: bool
    records_synced: int
    events_processed: int = 0
    message: str
    error: Optional[str] = None
