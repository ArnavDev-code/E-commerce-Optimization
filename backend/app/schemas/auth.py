"""Authentication Pydantic schemas."""

from __future__ import annotations

import uuid
from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field


class MerchantRegister(BaseModel):
    """Payload for merchant registration."""

    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    password: str = Field(min_length=8, max_length=128)
    name: str | None = Field(default=None, max_length=255)


class MerchantLogin(BaseModel):
    """Payload for merchant login."""

    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    password: str


class MerchantResponse(BaseModel):
    """Safe merchant profile data."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    name: str | None
    is_demo: bool
    email_verified_at: datetime | None = None
    created_at: datetime


class TokenResponse(BaseModel):
    """JWT Bearer token response with merchant context."""

    access_token: str
    token_type: str = "bearer"
    merchant: MerchantResponse


class ForgotPasswordRequest(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class ResetPasswordRequest(BaseModel):
    token: str = Field(min_length=10, max_length=200)
    password: str = Field(min_length=8, max_length=128)


class VerifyEmailRequest(BaseModel):
    token: str = Field(min_length=10, max_length=200)


class AuthOptions(BaseModel):
    """What the sign-in screen needs to know about this server."""

    demo_mode: bool
    email_enabled: bool
