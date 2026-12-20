"""Make Shopify inventory snapshots idempotent by variant, location, and day."""

from alembic import op
import sqlalchemy as sa


revision = "010_unique_inventory_snapshots"
down_revision = "009_nullable_ad_spend"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "UPDATE inventory_snapshots SET location_id = '' WHERE location_id IS NULL"
    )
    op.execute(
        """
        DELETE FROM inventory_snapshots
        WHERE id IN (
            SELECT id FROM (
                SELECT id,
                       ROW_NUMBER() OVER (
                           PARTITION BY variant_id, location_id, snapshot_date
                           ORDER BY
                               CASE WHEN synced_at IS NULL THEN 1 ELSE 0 END,
                               synced_at DESC,
                               id DESC
                       ) AS duplicate_rank
                FROM inventory_snapshots
            ) ranked
            WHERE duplicate_rank > 1
        )
        """
    )
    with op.batch_alter_table("inventory_snapshots") as batch_op:
        batch_op.alter_column(
            "location_id",
            existing_type=sa.String(length=100),
            nullable=False,
        )
        batch_op.create_unique_constraint(
            "uq_inventory_snapshot_identity",
            ["variant_id", "location_id", "snapshot_date"],
        )


def downgrade() -> None:
    with op.batch_alter_table("inventory_snapshots") as batch_op:
        batch_op.drop_constraint(
            "uq_inventory_snapshot_identity",
            type_="unique",
        )
        batch_op.alter_column(
            "location_id",
            existing_type=sa.String(length=100),
            nullable=True,
        )
