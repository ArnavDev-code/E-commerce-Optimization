"""Pydantic schemas for PostHog integration endpoints."""

from __future__ import annotations

from datetime import date, datetime
from typing import Dict, List, Optional
from pydantic import BaseModel, Field


class PostHogConnectRequest(BaseModel):
    api_key: str = Field(..., min_length=8, description="PostHog Personal API Key (phx_...) with project:read & query:read")
    endpoint: str = Field(
        default="https://us.posthog.com",
        description="PostHog Cloud or self-hosted base URL",
    )
    auth_type: str = Field(default="personal_api_key", description="personal_api_key|api_key")
    event_mapping: Optional[Dict[str, str]] = Field(
        default=None,
        description="Optional custom event name mapping to FunnelLeak stages",
    )
    property_mapping: Optional[Dict[str, str]] = Field(
        default=None,
        description="Optional custom property mapping (e.g. product_id_property, variant_id_property)",
    )


class PostHogProjectSummary(BaseModel):
    project_id: str
    name: str
    uuid: Optional[str] = None
    organization_name: Optional[str] = None


class PostHogProjectsResponse(BaseModel):
    projects: List[PostHogProjectSummary]
    total_projects: int


class PostHogProjectSelectRequest(BaseModel):
    project_id: str
    project_name: str
    event_mapping: Optional[Dict[str, str]] = None
    property_mapping: Optional[Dict[str, str]] = None


class PostHogConnectionStatusResponse(BaseModel):
    is_connected: bool
    connection_status: str
    auth_type: str = "personal_api_key"
    provider_endpoint: Optional[str] = None
    provider_property_id: Optional[str] = None
    provider_property_name: Optional[str] = None
    last_validated_at: Optional[datetime] = None
    last_sync_at: Optional[datetime] = None
    last_sync_error: Optional[str] = None
    event_mapping: Optional[Dict[str, str]] = None
    property_mapping: Optional[Dict[str, str]] = None
    supports_product_level: bool = False


class PostHogSyncRequest(BaseModel):
    days: int = Field(default=30, ge=1, le=365)
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    incremental: bool = Field(default=False)


class PostHogSyncResponse(BaseModel):
    success: bool
    records_synced: int
    events_processed: int = 0
    message: str
    error: Optional[str] = None
