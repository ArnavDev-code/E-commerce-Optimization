"""Registry for external data source connectors."""

from __future__ import annotations

import logging
from typing import Dict, Optional, Type

from app.integrations.base import BaseConnector

logger = logging.getLogger(__name__)


class ConnectorRegistry:
    """Registry maintaining available data source connectors."""

    _registry: Dict[str, Type[BaseConnector]] = {}

    @classmethod
    def register(cls, provider: str, connector_cls: Type[BaseConnector]) -> None:
        """Register a connector class for a given provider key."""
        cls._registry[provider.lower()] = connector_cls
        logger.info(f"Registered connector for provider: {provider.lower()}")

    @classmethod
    def get(cls, provider: str) -> Optional[Type[BaseConnector]]:
        """Retrieve a registered connector class by provider key."""
        return cls._registry.get(provider.lower())

    @classmethod
    def list_providers(cls) -> list[str]:
        """List all registered provider keys."""
        return list(cls._registry.keys())

    @classmethod
    def get_provider_metadata(cls, provider: str) -> Optional[Dict[str, object]]:
        """Return capability metadata for a registered connector."""
        connector_cls = cls.get(provider)
        if not connector_cls:
            return None
        return {
            "provider": provider.lower(),
            "display_name": getattr(connector_cls, "display_name", "") or provider.upper(),
            "supported_auth_types": list(getattr(connector_cls, "supported_auth_types", ("oauth",))),
            "requires_endpoint": bool(getattr(connector_cls, "requires_endpoint", False)),
        }

    @classmethod
    def list_provider_metadata(cls) -> list[Dict[str, object]]:
        """List capability metadata for all registered providers."""
        return [
            meta
            for provider in cls._registry
            if (meta := cls.get_provider_metadata(provider)) is not None
        ]
