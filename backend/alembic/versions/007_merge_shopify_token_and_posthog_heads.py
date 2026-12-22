"""Merge Shopify token and PostHog migration branches.

Revision ID: 007_merge_shopify_posthog
Revises: 005_shopify_expiring_tokens, 006_posthog_hardening
Create Date: 2026-12-03 00:00:00.000000

"""
from typing import Sequence, Union


revision: str = "007_merge_shopify_posthog"
down_revision: Union[str, Sequence[str], None] = (
    "005_shopify_expiring_tokens",
    "006_posthog_hardening",
)
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
