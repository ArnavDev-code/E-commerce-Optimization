"""Account lifecycle: emailed tokens, data export, and erasure of stores and merchants."""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from app.database import Base
from app.models.account_token import AccountToken
from app.models.connection import DataSourceConnection
from app.models.experiment import Experiment
from app.models.leak import DetectedLeak, Recommendation
from app.models.merchant import Merchant
from app.models.order import Order
from app.models.product import Product
from app.models.store import ConnectedStore

TOKEN_LIFETIMES = {
    "password_reset": timedelta(hours=1),
    "email_verify": timedelta(hours=24),
}


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _aware(moment: datetime) -> datetime:
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def issue_token(db: Session, merchant: Merchant, purpose: str) -> str:
    """Create a single-use token (returned once, stored only as a hash). Older ones of the
    same purpose stop working."""
    now = datetime.now(timezone.utc)
    for old in db.execute(
        select(AccountToken).where(
            AccountToken.merchant_id == merchant.id,
            AccountToken.purpose == purpose,
            AccountToken.used_at.is_(None),
        )
    ).scalars():
        old.used_at = now
    token = secrets.token_urlsafe(32)
    db.add(
        AccountToken(
            merchant_id=merchant.id,
            purpose=purpose,
            token_hash=_hash(token),
            expires_at=now + TOKEN_LIFETIMES[purpose],
        )
    )
    db.commit()
    return token


def consume_token(db: Session, token: str, purpose: str) -> Optional[Merchant]:
    """Return the merchant a valid, unused, unexpired token belongs to and burn the token."""
    record = db.execute(
        select(AccountToken).where(
            AccountToken.token_hash == _hash(token or ""),
            AccountToken.purpose == purpose,
        )
    ).scalar_one_or_none()
    now = datetime.now(timezone.utc)
    if record is None or record.used_at is not None or _aware(record.expires_at) < now:
        return None
    record.used_at = now
    merchant = db.get(Merchant, record.merchant_id)
    db.flush()
    return merchant


def erase_store_data(db: Session, store: ConnectedStore) -> None:
    """Delete a store and everything imported for it (orders, products, events, analytics,
    ad data, connections, leaks, recommendations, experiments, logs)."""
    # Work out, parents first, which rows of each table belong to this store: tables with a
    # store_id directly, and children (order items, variants, ...) through their parent.
    belongs: Dict[Any, Any] = {}
    for table in Base.metadata.sorted_tables:
        if table.name == "connected_stores":
            continue
        if "store_id" in table.columns:
            belongs[table] = table.c.store_id == store.id
            continue
        # A child can have several parents (an order line points at its order and,
        # optionally, a product and variant). Match through any of them: following only
        # one would miss rows where that link is empty.
        conditions = [
            table.c[fk.parent.name].in_(select(fk.column).where(belongs[fk.column.table]))
            for fk in table.foreign_keys
            if fk.column.table in belongs
        ]
        if conditions:
            belongs[table] = or_(*conditions)
    for table in reversed(Base.metadata.sorted_tables):
        if table in belongs:
            db.execute(delete(table).where(belongs[table]))
    db.expire_all()
    db.delete(db.get(ConnectedStore, store.id))
    db.flush()


def delete_merchant(db: Session, merchant: Merchant) -> None:
    """Erase a merchant account with all of its stores and data."""
    for store in db.execute(
        select(ConnectedStore).where(ConnectedStore.merchant_id == merchant.id)
    ).scalars().all():
        erase_store_data(db, store)
    db.execute(delete(AccountToken).where(AccountToken.merchant_id == merchant.id))
    db.expire_all()
    db.delete(db.get(Merchant, merchant.id))
    db.commit()


def export_merchant_data(db: Session, merchant: Merchant) -> Dict[str, Any]:
    """A portable copy of what we hold for a merchant. Credentials are never included."""

    def _iso(value: Optional[datetime]) -> Optional[str]:
        return value.isoformat() if value else None

    stores = db.execute(
        select(ConnectedStore).where(ConnectedStore.merchant_id == merchant.id)
    ).scalars().all()

    out_stores = []
    for store in stores:
        def _count(model: Any) -> int:
            return int(db.execute(
                select(func.count()).select_from(model).where(model.store_id == store.id)
            ).scalar() or 0)

        out_stores.append({
            "shop_domain": store.shop_domain,
            "is_active": store.is_active,
            "data_source": store.data_source,
            "scopes": store.scopes,
            "installed_at": _iso(store.installed_at),
            "last_sync_at": _iso(store.last_sync_at),
            "connections": [
                {
                    "provider": c.provider,
                    "status": c.connection_status,
                    "account": c.provider_property_name,
                    "last_sync_at": _iso(c.last_sync_at),
                }
                for c in db.execute(
                    select(DataSourceConnection).where(DataSourceConnection.store_id == store.id)
                ).scalars()
            ],
            "record_counts": {
                "products": _count(Product),
                "orders": _count(Order),
                "detected_leaks": _count(DetectedLeak),
                "recommendations": _count(Recommendation),
                "experiments": _count(Experiment),
            },
            "recommendations": [
                {
                    "title": r.title,
                    "priority": r.priority,
                    "status": r.status,
                    "detected_problem": r.detected_problem,
                    "suggested_action": r.suggested_action,
                    "created_at": _iso(r.created_at),
                }
                for r in db.execute(
                    select(Recommendation).where(Recommendation.store_id == store.id)
                ).scalars()
            ],
        })

    return {
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "account": {
            "id": str(merchant.id),
            "email": merchant.email,
            "name": merchant.name,
            "email_verified": merchant.email_verified_at is not None,
            "ai_data_consent": merchant.ai_data_consent,
            "created_at": _iso(merchant.created_at),
        },
        "stores": out_stores,
        "note": "Access tokens, API keys and passwords are never included in exports.",
    }


def new_store_placeholder(db: Session, merchant: Merchant) -> ConnectedStore:
    """The unconnected store every new merchant starts with."""
    store = ConnectedStore(
        merchant_id=merchant.id,
        platform="shopify",
        shop_domain=f"unconnected-{merchant.id.hex}-{uuid.uuid4().hex[:6]}.invalid",
        is_active=True,
    )
    db.add(store)
    return store
