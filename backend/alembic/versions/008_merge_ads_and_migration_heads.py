"""Merge advertising/CRO migration with the existing Shopify/PostHog merge.

Revision ID: 008_merge_ads_and_heads
Revises: 007_ads_and_gemini_cro, 007_merge_shopify_posthog
Create Date: 2026-12-08 14:30:00.000000

"""
from typing import Sequence, Union


revision: str = "008_merge_ads_and_heads"
down_revision: Union[str, Sequence[str], None] = (
    "007_ads_and_gemini_cro",
    "007_merge_shopify_posthog",
)
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
