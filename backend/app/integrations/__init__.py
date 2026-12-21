"""Integrations package for external connectors and third-party data sources."""

from app.integrations.base import BaseConnector, SyncResult
from app.integrations.registry import ConnectorRegistry
from app.integrations.connectors.ga4.connector import GA4Connector
from app.integrations.connectors.posthog.connector import PostHogConnector
from app.integrations.connectors.mixpanel.connector import MixpanelConnector
from app.integrations.connectors.google_ads.connector import GoogleAdsConnector
from app.integrations.connectors.meta_ads.connector import MetaAdsConnector

# Register default connectors
ConnectorRegistry.register("ga4", GA4Connector)
ConnectorRegistry.register("posthog", PostHogConnector)
ConnectorRegistry.register("mixpanel", MixpanelConnector)
ConnectorRegistry.register("google_ads", GoogleAdsConnector)
ConnectorRegistry.register("meta_ads", MetaAdsConnector)

__all__ = [
    "BaseConnector",
    "SyncResult",
    "ConnectorRegistry",
    "GA4Connector",
    "PostHogConnector",
    "MixpanelConnector",
    "GoogleAdsConnector",
    "MetaAdsConnector",
]
