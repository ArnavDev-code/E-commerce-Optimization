"""Connect, sync and disconnect the key-based store apps."""

from __future__ import annotations

from typing import Annotated, Any, Dict

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.auth import get_current_store
from app.database import get_db
from app.integrations.base import SyncResult
from app.integrations.connectors.store_apps.connectors import STORE_APPS, StoreAppConnector
from app.integrations.connectors.store_apps.suggestions import build_suggestions
from app.models.store import ConnectedStore

router = APIRouter(prefix="/integrations/apps", tags=["Store Apps"])


class ConnectRequest(BaseModel):
    api_key: str = Field(min_length=4, max_length=2000)


def _connector(
    provider: str,
    store: Annotated[ConnectedStore, Depends(get_current_store)],
    db: Session = Depends(get_db),
) -> StoreAppConnector:
    if provider not in STORE_APPS:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unknown app.")
    return STORE_APPS[provider](db, store.id)


def _respond(connector: StoreAppConnector, result: SyncResult) -> Dict[str, Any]:
    if not result.success:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=result.error_message)
    return connector.get_sync_status()


@router.get("")
def list_store_apps(
    store: Annotated[ConnectedStore, Depends(get_current_store)],
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    return {"apps": [cls(db, store.id).get_sync_status() for cls in STORE_APPS.values()]}


@router.get("/suggestions")
def list_app_suggestions(
    store: Annotated[ConnectedStore, Depends(get_current_store)],
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    return {"suggestions": build_suggestions(db, store.id)}


@router.post("/{provider}/connect")
def connect_store_app(
    payload: ConnectRequest, connector: Annotated[StoreAppConnector, Depends(_connector)]
) -> Dict[str, Any]:
    return _respond(connector, connector.connect(payload.api_key.strip()))


@router.post("/{provider}/sync")
def sync_store_app(connector: Annotated[StoreAppConnector, Depends(_connector)]) -> Dict[str, Any]:
    return _respond(connector, connector.incremental_sync())


@router.post("/{provider}/disconnect")
def disconnect_store_app(connector: Annotated[StoreAppConnector, Depends(_connector)]) -> Dict[str, Any]:
    connector.disconnect()
    return connector.get_sync_status()
