"""Persist the most recent CRO recommendation evaluation result."""

from alembic import op
import sqlalchemy as sa


revision = "012_recommendation_evaluation_status"
down_revision = "011_nullable_experiment_relative_change"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("connected_stores") as batch_op:
        batch_op.add_column(sa.Column("last_evaluation_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(
            sa.Column(
                "last_evaluation_status",
                sa.String(length=40),
                nullable=True,
                comment="recommendations_available|no_recommendations|no_leaks|insufficient_data",
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("connected_stores") as batch_op:
        batch_op.drop_column("last_evaluation_status")
        batch_op.drop_column("last_evaluation_at")
