"""Periodically refresh every connected source. Enabled by AUTO_SYNC_HOURS > 0.

Runs inside the API process, so run a single API instance when it is on.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Callable, Dict, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.integrations import ConnectorRegistry
from app.integrations.connectors.store_apps.connectors import STORE_APPS
from app.models.connection import DataSourceConnection
from app.models.store import ConnectedStore
from app.shopify.sync import ShopifySynchronizer

logger = logging.getLogger(__name__)
CHECK_EVERY_SECONDS = 15 * 60

# Last attempt per source, so a failing one is not retried on every check.
_attempted: Dict[uuid.UUID, datetime] = {}


def _is_due(key: uuid.UUID, last_success: Optional[datetime], cutoff: datetime) -> bool:
    for moment in (last_success, _attempted.get(key)):
        if moment is not None:
            if moment.tzinfo is None:
                moment = moment.replace(tzinfo=timezone.utc)
            if moment > cutoff:
                return False
    return True


def run_due_syncs(session_factory: Callable[[], Session], hours: float) -> int:
    """Sync each source older than ``hours``, one at a time. Returns how many ran."""
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=hours)
    with session_factory() as db:
        stores = [
            store.id for store in db.execute(select(ConnectedStore).where(
                ConnectedStore.is_active.is_(True),
                ConnectedStore.access_token_encrypted.is_not(None),
            )).scalars()
            if store.sync_status != "syncing" and _is_due(store.id, store.last_sync_at, cutoff)
        ]
        connections = [
            conn.id for conn in db.execute(select(DataSourceConnection).where(
                DataSourceConnection.connection_status == "connected")).scalars()
            if _is_due(conn.id, conn.last_sync_at, cutoff)
        ]

    ran = 0
    # Shopify first: other sources match their rows against its products.
    for key, is_store in [(k, True) for k in stores] + [(k, False) for k in connections]:
        _attempted[key] = now
        try:
            with session_factory() as db:
                if is_store:
                    ShopifySynchronizer(db, db.get(ConnectedStore, key)).sync_all()
                else:
                    conn = db.get(DataSourceConnection, key)
                    connector = STORE_APPS.get(conn.provider) or ConnectorRegistry.get(conn.provider)
                    # Ad and analytics sources need a chosen account or property first.
                    if connector is None or (
                            conn.provider not in STORE_APPS and not conn.provider_property_id):
                        continue
                    result = connector(db, conn.store_id, conn).incremental_sync()
                    if not result.success:
                        logger.warning("Automatic %s sync failed: %s", conn.provider, result.error_message)
            ran += 1
        except Exception:
            logger.exception("Automatic sync failed for %s %s", "store" if is_store else "connection", key)
    return ran


async def auto_sync_loop(session_factory: Callable[[], Session], hours: float) -> None:
    while True:
        try:
            await asyncio.to_thread(run_due_syncs, session_factory, hours)
        except Exception:
            logger.exception("Automatic sync check failed")
        await asyncio.sleep(CHECK_EVERY_SECONDS)
