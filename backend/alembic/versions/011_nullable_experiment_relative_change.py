"""Allow experiment results with an undefined relative change."""

from alembic import op
import sqlalchemy as sa


revision = "011_nullable_experiment_relative_change"
down_revision = "010_unique_inventory_snapshots"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("experiment_results") as batch_op:
        batch_op.alter_column(
            "relative_change_pct",
            existing_type=sa.Numeric(precision=8, scale=4),
            nullable=True,
        )


def downgrade() -> None:
    undefined_count = op.get_bind().execute(
        sa.text(
            "SELECT count(*) FROM experiment_results "
            "WHERE relative_change_pct IS NULL"
        )
    ).scalar_one()
    if undefined_count:
        raise RuntimeError(
            "Cannot restore non-null relative changes while zero-baseline results exist."
        )
    with op.batch_alter_table("experiment_results") as batch_op:
        batch_op.alter_column(
            "relative_change_pct",
            existing_type=sa.Numeric(precision=8, scale=4),
            nullable=False,
        )
