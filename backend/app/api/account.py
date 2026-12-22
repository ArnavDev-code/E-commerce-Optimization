"""Account settings: profile, password, data export and account deletion."""

from __future__ import annotations

import json
from typing import Dict

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.account import delete_merchant, export_merchant_data
from app.api.auth import get_current_merchant
from app.database import get_db
from app.models.merchant import Merchant
from app.schemas.auth import MerchantResponse
from app.utils.security import hash_password, verify_password

router = APIRouter(prefix="/account", tags=["Account"])


class ProfileUpdate(BaseModel):
    name: str = Field(min_length=1, max_length=255)


class PasswordChange(BaseModel):
    current_password: str
    new_password: str = Field(min_length=8, max_length=128)


class AccountDelete(BaseModel):
    password: str
    confirm_email: str


def _real_account(merchant: Merchant) -> Merchant:
    if merchant.is_demo:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="The demo account is shared and cannot be changed.",
        )
    return merchant


@router.patch("/profile", response_model=MerchantResponse)
def update_profile(
    payload: ProfileUpdate,
    merchant: Merchant = Depends(get_current_merchant),
    db: Session = Depends(get_db),
) -> MerchantResponse:
    _real_account(merchant).name = payload.name.strip()
    db.commit()
    db.refresh(merchant)
    return MerchantResponse.model_validate(merchant)


@router.post("/change-password")
def change_password(
    payload: PasswordChange,
    merchant: Merchant = Depends(get_current_merchant),
    db: Session = Depends(get_db),
) -> Dict[str, str]:
    _real_account(merchant)
    if not verify_password(payload.current_password, merchant.password_hash):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Current password is incorrect.")
    if payload.current_password == payload.new_password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Choose a password different from the current one.",
        )
    merchant.password_hash = hash_password(payload.new_password)
    db.commit()
    return {"message": "Password updated."}


@router.get("/export")
def export_data(
    merchant: Merchant = Depends(get_current_merchant),
    db: Session = Depends(get_db),
) -> Response:
    """Download a JSON copy of the account and what has been imported for its stores."""
    body = json.dumps(export_merchant_data(db, merchant), indent=2)
    return Response(
        content=body,
        media_type="application/json",
        headers={"Content-Disposition": 'attachment; filename="funnelleak-export.json"'},
    )


@router.post("/delete")
def delete_account(
    payload: AccountDelete,
    merchant: Merchant = Depends(get_current_merchant),
    db: Session = Depends(get_db),
) -> Dict[str, str]:
    """Permanently erase the account and all of its stores' data."""
    _real_account(merchant)
    if payload.confirm_email.strip().lower() != merchant.email.lower():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Type your account email to confirm.")
    if not verify_password(payload.password, merchant.password_hash):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Password is incorrect.")
    delete_merchant(db, merchant)
    return {"message": "Your account and data have been deleted."}
