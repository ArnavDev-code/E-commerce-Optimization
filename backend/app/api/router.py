"""Central API router registry."""

import logging

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.auth import router as auth_router
from app.api.account import router as account_router
from app.api.analytics import router as analytics_router
from app.api.products import router as products_router
from app.api.leaks import router as leaks_router
from app.api.recommendations import router as recommendations_router
from app.api.experiments import router as experiments_router
from app.api.shopify import router as shopify_router
from app.api.ga4 import router as ga4_router
from app.api.posthog import router as posthog_router
from app.api.mixpanel import router as mixpanel_router
from app.api.google_ads import router as google_ads_router
from app.api.meta_ads import router as meta_ads_router
from app.api.pixel import router as pixel_router
from app.api.store_apps import router as store_apps_router
from app.config import get_settings
from app.database import get_db

logger = logging.getLogger(__name__)
settings = get_settings()

api_router = APIRouter(prefix="/api")

# Active Routers
api_router.include_router(auth_router)
api_router.include_router(account_router)
api_router.include_router(analytics_router)
api_router.include_router(products_router)
api_router.include_router(leaks_router)
api_router.include_router(recommendations_router)
api_router.include_router(experiments_router)
api_router.include_router(shopify_router)
api_router.include_router(ga4_router)
api_router.include_router(posthog_router)
api_router.include_router(mixpanel_router)
api_router.include_router(google_ads_router)
api_router.include_router(meta_ads_router)
api_router.include_router(pixel_router)
api_router.include_router(store_apps_router)


@api_router.get("/health", tags=["System"])
def health_check(db: Session = Depends(get_db)) -> dict[str, str | bool]:
    """Report service health only when the configured database is reachable."""
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError:
        logger.error("Database health check failed")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"status": "unhealthy", "database": "unavailable"},
        )

    return {
        "status": "healthy",
        "database": "connected",
        "demo_mode": settings.DEMO_MODE,
        "version": "0.1.0",
    }
