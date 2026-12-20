"""Shared advertising performance metrics model for Google Ads and Meta Ads."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    Numeric,
    String,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base

if TYPE_CHECKING:
    from app.models.store import ConnectedStore


class AdPerformanceMetric(Base):
    """Normalized daily campaign-level advertising metrics across ad providers.

    Never mixes platform-attributed conversions/values with authoritative Shopify
    orders or revenue. Preserves native currency, timezone, and attribution window.
    """

    __tablename__ = "ad_performance_metrics"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid.uuid4
    )
    store_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("connected_stores.id", ondelete="CASCADE"), nullable=False, index=True
    )
    connection_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("data_source_connections.id", ondelete="SET NULL"), nullable=True, index=True
    )
    provider: Mapped[str] = mapped_column(
        String(50), nullable=False, index=True, comment="google_ads|meta_ads"
    )
    ad_account_id: Mapped[str] = mapped_column(String(255), nullable=False)
    campaign_id: Mapped[str] = mapped_column(String(255), nullable=False)
    campaign_name: Mapped[str] = mapped_column(String(500), nullable=False)
    campaign_status: Mapped[str | None] = mapped_column(String(50), nullable=True)
    ad_set_id: Mapped[str] = mapped_column(String(255), default="", server_default="", nullable=False)
    ad_set_name: Mapped[str | None] = mapped_column(String(500), nullable=True)
    ad_id: Mapped[str] = mapped_column(String(255), default="", server_default="", nullable=False)
    report_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)

    impressions: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reach: Mapped[int | None] = mapped_column(Integer, nullable=True)
    clicks: Mapped[int | None] = mapped_column(Integer, nullable=True)
    link_clicks: Mapped[int | None] = mapped_column(Integer, nullable=True)
    spend: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    currency: Mapped[str] = mapped_column(String(10), default="USD", nullable=False)
    ctr: Mapped[Decimal | None] = mapped_column(Numeric(10, 4), nullable=True)
    cpc: Mapped[Decimal | None] = mapped_column(Numeric(12, 4), nullable=True)
    frequency: Mapped[Decimal | None] = mapped_column(Numeric(10, 4), nullable=True)

    attributed_conversions: Mapped[Decimal | None] = mapped_column(Numeric(12, 4), nullable=True)
    attributed_conversion_value: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    conversion_actions_json: Mapped[Any | None] = mapped_column(JSON, nullable=True)
    attribution_window: Mapped[str | None] = mapped_column(String(100), nullable=True)
    account_timezone: Mapped[str | None] = mapped_column(String(100), nullable=True)
    device_category: Mapped[str | None] = mapped_column(String(50), nullable=True)
    network_type: Mapped[str | None] = mapped_column(String(50), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    store: Mapped[ConnectedStore] = relationship("ConnectedStore", back_populates="ad_metrics")

    __table_args__ = (
        UniqueConstraint(
            "store_id",
            "provider",
            "ad_account_id",
            "campaign_id",
            "ad_set_id",
            "ad_id",
            "report_date",
            name="uq_ad_perf_identity",
        ),
        Index("ix_ad_perf_store_prov_date", "store_id", "provider", "report_date"),
    )
