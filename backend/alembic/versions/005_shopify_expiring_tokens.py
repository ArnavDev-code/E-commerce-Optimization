"""Shopify expiring offline access tokens

Revision ID: 005_shopify_expiring_tokens
Revises: 004_data_source_connections
Create Date: 2026-12-03 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "005_shopify_expiring_tokens"
down_revision: Union[str, None] = "004_data_source_connections"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "connected_stores",
        sa.Column("refresh_token_encrypted", sa.Text(), nullable=True),
    )
    op.add_column(
        "connected_stores",
        sa.Column("access_token_expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "connected_stores",
        sa.Column("refresh_token_expires_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("connected_stores", "refresh_token_expires_at")
    op.drop_column("connected_stores", "access_token_expires_at")
    op.drop_column("connected_stores", "refresh_token_encrypted")
