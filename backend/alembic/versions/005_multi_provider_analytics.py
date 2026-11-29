"""multi provider analytics

Revision ID: 005_multi_provider_analytics
Revises: 004_data_source_connections
Create Date: 2026-11-27 11:05:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '005_multi_provider_analytics'
down_revision: Union[str, None] = '004_data_source_connections'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'data_source_connections',
        sa.Column('provider_endpoint', sa.String(length=500), nullable=True),
    )
    op.add_column(
        'data_source_connections',
        sa.Column('config_json', sa.JSON(), nullable=True),
    )

    op.create_table(
        'external_analytics_metrics',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('store_id', sa.Uuid(), nullable=False),
        sa.Column('provider', sa.String(length=50), nullable=False),
        sa.Column('report_date', sa.Date(), nullable=False),
        sa.Column('dimension_type', sa.String(length=50), nullable=False),
        sa.Column('dimension_value', sa.String(length=255), nullable=True),
        sa.Column('sessions', sa.Integer(), nullable=True),
        sa.Column('users', sa.Integer(), nullable=True),
        sa.Column('page_views', sa.Integer(), nullable=True),
        sa.Column('product_views', sa.Integer(), nullable=True),
        sa.Column('add_to_carts', sa.Integer(), nullable=True),
        sa.Column('checkouts', sa.Integer(), nullable=True),
        sa.Column('purchases', sa.Integer(), nullable=True),
        sa.Column('raw_event_counts', sa.JSON(), nullable=True),
        sa.ForeignKeyConstraint(['store_id'], ['connected_stores.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(
        op.f('ix_external_analytics_metrics_store_id'),
        'external_analytics_metrics',
        ['store_id'],
        unique=False,
    )
    op.create_index(
        op.f('ix_external_analytics_metrics_provider'),
        'external_analytics_metrics',
        ['provider'],
        unique=False,
    )
    op.create_index(
        op.f('ix_external_analytics_metrics_report_date'),
        'external_analytics_metrics',
        ['report_date'],
        unique=False,
    )
    op.create_index(
        'ix_ext_analytics_store_prov_dim_date',
        'external_analytics_metrics',
        ['store_id', 'provider', 'dimension_type', 'report_date'],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index('ix_ext_analytics_store_prov_dim_date', table_name='external_analytics_metrics')
    op.drop_index(op.f('ix_external_analytics_metrics_report_date'), table_name='external_analytics_metrics')
    op.drop_index(op.f('ix_external_analytics_metrics_provider'), table_name='external_analytics_metrics')
    op.drop_index(op.f('ix_external_analytics_metrics_store_id'), table_name='external_analytics_metrics')
    op.drop_table('external_analytics_metrics')
    op.drop_column('data_source_connections', 'config_json')
    op.drop_column('data_source_connections', 'provider_endpoint')
