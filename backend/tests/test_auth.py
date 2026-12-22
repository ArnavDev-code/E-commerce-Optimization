"""Tests for authentication and merchant accounts."""

from typing import cast

import pytest
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.auth import (
    get_current_merchant,
    get_me,
    login,
    login_demo,
    register,
)
from app.api.router import health_check
from app.schemas.auth import MerchantLogin, MerchantRegister


def test_health_check_reports_database_connectivity(db: Session) -> None:
    """Health is reported only after the configured database answers a query."""
    response = health_check(db=db)
    assert response["status"] == "healthy"
    assert response["database"] == "connected"
    assert "demo_mode" in response
    assert response["version"] == "0.1.0"


def test_health_check_returns_service_unavailable_when_database_fails(
) -> None:
    """Do not report healthy when the database query fails."""

    class UnavailableDatabase:
        def execute(self, _statement: object) -> None:
            raise SQLAlchemyError("database unavailable")

    with pytest.raises(HTTPException) as exc_info:
        health_check(db=cast(Session, UnavailableDatabase()))

    assert exc_info.value.status_code == 503
    assert exc_info.value.detail == {
        "status": "unhealthy",
        "database": "unavailable",
    }


def test_merchant_register_and_login(db: Session) -> None:
    """Test standard merchant registration followed by login."""
    # 1. Register new merchant
    reg_payload = MerchantRegister(
        email="sarah@fashionbrand.com",
        password="strongPassword123!",
        name="Sarah Designer",
    )
    reg_res = register(reg_payload, db=db)
    assert reg_res.access_token is not None
    assert reg_res.merchant.email == "sarah@fashionbrand.com"
    assert reg_res.merchant.is_demo is False

    # 2. Reject duplicate email
    with pytest.raises(HTTPException) as exc_info:
        register(reg_payload, db=db)
    assert exc_info.value.status_code == 400
    assert "already exists" in exc_info.value.detail

    # 3. Successful login
    login_payload = MerchantLogin(
        email="sarah@fashionbrand.com",
        password="strongPassword123!",
    )
    login_res = login(login_payload, db=db)
    assert login_res.access_token is not None
    assert login_res.token_type == "bearer"
    token = login_res.access_token

    # 4. Failed login (wrong password)
    with pytest.raises(HTTPException) as exc_info_bad:
        login(MerchantLogin(email="sarah@fashionbrand.com", password="wrongPassword"), db=db)
    assert exc_info_bad.value.status_code == 401

    # 5. Resolve merchant from Bearer credentials
    creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)
    resolved_merchant = get_current_merchant(creds, db=db)
    assert resolved_merchant.email == "sarah@fashionbrand.com"

    profile = get_me(current_merchant=resolved_merchant)
    assert profile.email == "sarah@fashionbrand.com"


def test_demo_login_flow(db: Session) -> None:
    """Test demo login automatically provisions demo merchant."""
    demo_res = login_demo(db=db)
    assert demo_res.access_token is not None
    assert demo_res.merchant.email == "demo@funnelleak.ai"
    assert demo_res.merchant.is_demo is True
