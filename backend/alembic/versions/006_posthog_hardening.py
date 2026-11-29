"""posthog hardening and external analytics uniqueness

Revision ID: 006_posthog_hardening
Revises: 005_multi_provider_analytics
Create Date: 2026-11-27 15:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '006_posthog_hardening'
down_revision: Union[str, None] = '005_multi_provider_analytics'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('external_analytics_metrics') as batch_op:
        batch_op.add_column(sa.Column('connection_id', sa.Uuid(), nullable=True))
        batch_op.add_column(
            sa.Column('provider_property_id', sa.String(length=255), server_default='', nullable=False)
        )
        batch_op.add_column(sa.Column('product_id', sa.Uuid(), nullable=True))
        batch_op.add_column(
            sa.Column('mapping_level', sa.String(length=30), server_default='store_only', nullable=False)
        )
        batch_op.alter_column(
            'dimension_value',
            existing_type=sa.String(length=255),
            nullable=False,
            server_default='',
        )
        batch_op.create_foreign_key(
            'fk_ext_analytics_connection',
            'data_source_connections',
            ['connection_id'],
            ['id'],
            ondelete='SET NULL',
        )
        batch_op.create_foreign_key(
            'fk_ext_analytics_product',
            'products',
            ['product_id'],
            ['id'],
            ondelete='SET NULL',
        )
        batch_op.create_unique_constraint(
            'uq_ext_analytics_identity',
            [
                'store_id',
                'provider',
                'provider_property_id',
                'report_date',
                'dimension_type',
                'dimension_value',
            ],
        )


def downgrade() -> None:
    with op.batch_alter_table('external_analytics_metrics') as batch_op:
        batch_op.drop_constraint('uq_ext_analytics_identity', type_='unique')
        batch_op.drop_constraint('fk_ext_analytics_product', type_='foreignkey')
        batch_op.drop_constraint('fk_ext_analytics_connection', type_='foreignkey')
        batch_op.alter_column(
            'dimension_value',
            existing_type=sa.String(length=255),
            nullable=True,
            server_default=None,
        )
        batch_op.drop_column('mapping_level')
        batch_op.drop_column('product_id')
        batch_op.drop_column('provider_property_id')
        batch_op.drop_column('connection_id')
