"""Authentication API routes and JWT security dependencies."""

from __future__ import annotations

import time
import uuid
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.account import consume_token, issue_token
from app.config import get_settings
from app.database import get_db
from app.mailer import email_enabled, queue_email
from app.models.merchant import Merchant
from app.models.store import ConnectedStore
from app.schemas.auth import (
    AuthOptions,
    ForgotPasswordRequest,
    MerchantLogin,
    MerchantRegister,
    MerchantResponse,
    ResetPasswordRequest,
    TokenResponse,
    VerifyEmailRequest,
)
from app.utils.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)

router = APIRouter(prefix="/auth", tags=["Authentication"])

security_bearer = HTTPBearer(auto_error=False)
settings = get_settings()


# Failed sign-ins per email. In memory: each API process counts separately.
MAX_FAILED_LOGINS = 5
LOGIN_WINDOW_SECONDS = 15 * 60
_failed_logins: dict[str, list[float]] = {}

# Password-reset requests per email, so the form cannot be used to flood an inbox.
MAX_RESET_REQUESTS = 3
_reset_requests: dict[str, list[float]] = {}


def _send_verification_email(db: Session, merchant: Merchant) -> None:
    token = issue_token(db, merchant, "email_verify")
    queue_email(
        merchant.email,
        "Confirm your FunnelLeak AI email",
        "Welcome to FunnelLeak AI.\n\nConfirm your email address:\n"
        f"{settings.FRONTEND_URL}/verify-email?token={token}\n\n"
        "The link works for 24 hours. If you did not create this account, ignore this email.",
    )


def get_current_merchant(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(security_bearer)],
    db: Session = Depends(get_db),
) -> Merchant:
    """Dependency that authenticates the merchant from Bearer JWT."""
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing authorization header",
            headers={"WWW-Authenticate": "Bearer"},
        )
    token = credentials.credentials
    try:
        payload = decode_access_token(token)
        merchant_id_str: str | None = payload.get("sub")
        if merchant_id_str is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Token payload missing subject identifier",
                headers={"WWW-Authenticate": "Bearer"},
            )
        merchant_id = uuid.UUID(merchant_id_str)
    except (ValueError, KeyError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    merchant = db.execute(
        select(Merchant).where(Merchant.id == merchant_id)
    ).scalar_one_or_none()

    if merchant is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Merchant not found",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return merchant


def get_current_store(
    merchant: Annotated[Merchant, Depends(get_current_merchant)],
    db: Session = Depends(get_db),
) -> ConnectedStore:
    """Dependency ensuring store isolation: returns the active store for the current merchant.

    Orders real OAuth-connected stores ahead of registration placeholders so connecting
    a live Shopify store never triggers MultipleResultsFound or selects an empty placeholder.
    """
    store = db.execute(
        select(ConnectedStore)
        .where(
            ConnectedStore.merchant_id == merchant.id,
            ConnectedStore.is_active == True,
        )
        .order_by(
            ConnectedStore.access_token_encrypted.is_not(None).desc(),
            ConnectedStore.installed_at.desc(),
        )
    ).scalars().first()

    if store is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No active connected store found for this merchant",
        )
    return store


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
def register(payload: MerchantRegister, db: Session = Depends(get_db)) -> TokenResponse:
    """Register a new merchant and create a default store placeholder."""
    normalized_email = payload.email.strip().lower()
    existing = db.execute(
        select(Merchant).where(func.lower(Merchant.email) == normalized_email)
    ).scalar_one_or_none()

    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="An account with this email already exists",
        )

    merchant = Merchant(
        email=normalized_email,
        password_hash=hash_password(payload.password),
        name=payload.name or normalized_email.split("@")[0],
        is_demo=False,
    )
    db.add(merchant)
    db.flush()

    # Placeholder until Shopify is connected, so analytics can be linked first.
    # ".invalid" is reserved, so it can never collide with a real shop.
    store_domain = f"unconnected-{merchant.id.hex}.invalid"
    store = ConnectedStore(
        merchant_id=merchant.id,
        platform="shopify",
        shop_domain=store_domain,
        is_active=True,
    )
    db.add(store)
    db.commit()
    db.refresh(merchant)

    if email_enabled():
        _send_verification_email(db, merchant)

    token = create_access_token({"sub": str(merchant.id), "email": merchant.email})
    return TokenResponse(
        access_token=token,
        token_type="bearer",
        merchant=MerchantResponse.model_validate(merchant),
    )


@router.get("/options", response_model=AuthOptions)
def auth_options() -> AuthOptions:
    """Public: which optional sign-in features this server offers."""
    return AuthOptions(demo_mode=settings.DEMO_MODE, email_enabled=email_enabled())


@router.post("/forgot-password")
def forgot_password(payload: ForgotPasswordRequest, db: Session = Depends(get_db)) -> dict[str, str]:
    """Email a reset link. The answer is the same whether or not the address has an account."""
    generic = {"message": "If an account exists for that email, a reset link is on its way."}
    if not email_enabled():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Password reset email is not set up on this server.",
        )
    key = payload.email.lower()
    cutoff = time.monotonic() - LOGIN_WINDOW_SECONDS
    recent = [moment for moment in _reset_requests.get(key, []) if moment > cutoff]
    if len(recent) >= MAX_RESET_REQUESTS:
        return generic
    _reset_requests[key] = recent + [time.monotonic()]

    merchant = db.execute(
        select(Merchant).where(func.lower(Merchant.email) == key)
    ).scalar_one_or_none()
    if merchant and not merchant.is_demo:
        token = issue_token(db, merchant, "password_reset")
        queue_email(
            merchant.email,
            "Reset your FunnelLeak AI password",
            "Someone asked to reset the password for your FunnelLeak AI account.\n\n"
            f"{settings.FRONTEND_URL}/reset-password?token={token}\n\n"
            "The link works for 1 hour and only once. If this was not you, ignore this email; "
            "your password has not changed.",
        )
    return generic


@router.post("/reset-password")
def reset_password(payload: ResetPasswordRequest, db: Session = Depends(get_db)) -> dict[str, str]:
    merchant = consume_token(db, payload.token, "password_reset")
    if merchant is None or merchant.is_demo:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This reset link is invalid or has expired. Request a new one.",
        )
    merchant.password_hash = hash_password(payload.password)
    db.commit()
    _failed_logins.pop(merchant.email.lower(), None)
    return {"message": "Password updated. You can sign in now."}


@router.post("/verify-email")
def verify_email(payload: VerifyEmailRequest, db: Session = Depends(get_db)) -> dict[str, str]:
    merchant = consume_token(db, payload.token, "email_verify")
    if merchant is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This confirmation link is invalid or has expired.",
        )
    if merchant.email_verified_at is None:
        merchant.email_verified_at = datetime.now(timezone.utc)
    db.commit()
    return {"message": "Email confirmed."}


@router.post("/resend-verification")
def resend_verification(
    merchant: Merchant = Depends(get_current_merchant),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    if merchant.email_verified_at is not None:
        return {"message": "Your email is already confirmed."}
    if not email_enabled():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Email is not set up on this server.",
        )
    _send_verification_email(db, merchant)
    return {"message": "Confirmation email sent."}


@router.post("/login", response_model=TokenResponse)
def login(payload: MerchantLogin, db: Session = Depends(get_db)) -> TokenResponse:
    """Authenticate merchant with email and password."""
    key = payload.email.strip().lower()
    cutoff = time.monotonic() - LOGIN_WINDOW_SECONDS
    failures = [moment for moment in _failed_logins.get(key, []) if moment > cutoff]
    if len(failures) >= MAX_FAILED_LOGINS:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed sign-ins. Try again in 15 minutes.",
        )

    merchant = db.execute(
        select(Merchant).where(func.lower(Merchant.email) == key)
    ).scalar_one_or_none()

    if not merchant or not verify_password(payload.password, merchant.password_hash):
        _failed_logins[key] = failures + [time.monotonic()]
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    _failed_logins.pop(key, None)
    token = create_access_token({"sub": str(merchant.id), "email": merchant.email})
    return TokenResponse(
        access_token=token,
        token_type="bearer",
        merchant=MerchantResponse.model_validate(merchant),
    )


@router.post("/demo", response_model=TokenResponse)
def login_demo(db: Session = Depends(get_db)) -> TokenResponse:
    """Authenticate or auto-provision the demo merchant account.
    
    Allows prospective merchants to explore all features with realistic seeded data.
    """
    if not settings.DEMO_MODE:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Demo mode is disabled on this server instance",
        )

    demo_email = "demo@funnelleak.ai"
    merchant = db.execute(
        select(Merchant).where(Merchant.email == demo_email)
    ).scalar_one_or_none()

    if not merchant:
        # Create demo merchant if not yet seeded
        merchant = Merchant(
            email=demo_email,
            password_hash=hash_password("demo123"),
            name="Demo Fashion & Skincare Store",
            is_demo=True,
        )
        db.add(merchant)
        db.flush()

        store = ConnectedStore(
            merchant_id=merchant.id,
            platform="shopify",
            shop_domain="demo-store.myshopify.com",
            is_active=True,
        )
        db.add(store)
        db.commit()
        db.refresh(merchant)

    token = create_access_token({"sub": str(merchant.id), "email": merchant.email})
    return TokenResponse(
        access_token=token,
        token_type="bearer",
        merchant=MerchantResponse.model_validate(merchant),
    )


@router.get("/me", response_model=MerchantResponse)
def get_me(current_merchant: Merchant = Depends(get_current_merchant)) -> MerchantResponse:
    """Get the currently authenticated merchant profile."""
    return MerchantResponse.model_validate(current_merchant)
