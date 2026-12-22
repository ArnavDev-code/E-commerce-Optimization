"""Preserve unavailable ad spend metrics."""

from alembic import op
import sqlalchemy as sa


revision = "009_nullable_ad_spend"
down_revision = "008_merge_ads_and_heads"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("ad_performance_metrics") as batch_op:
        batch_op.alter_column(
            "spend",
            existing_type=sa.Numeric(precision=12, scale=2),
            server_default=None,
            nullable=True,
        )


def downgrade() -> None:
    op.execute(
        "UPDATE ad_performance_metrics SET spend = 0.00 WHERE spend IS NULL"
    )
    with op.batch_alter_table("ad_performance_metrics") as batch_op:
        batch_op.alter_column(
            "spend",
            existing_type=sa.Numeric(precision=12, scale=2),
            server_default="0.00",
            nullable=False,
        )
