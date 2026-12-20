"""ads performance metrics and gemini cro enhancements

Revision ID: 007_ads_and_gemini_cro
Revises: 006_posthog_hardening
Create Date: 2026-12-08 14:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '007_ads_and_gemini_cro'
down_revision: Union[str, None] = '006_posthog_hardening'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'ad_performance_metrics',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('store_id', sa.Uuid(), nullable=False),
        sa.Column('connection_id', sa.Uuid(), nullable=True),
        sa.Column('provider', sa.String(length=50), nullable=False),
        sa.Column('ad_account_id', sa.String(length=255), nullable=False),
        sa.Column('campaign_id', sa.String(length=255), nullable=False),
        sa.Column('campaign_name', sa.String(length=500), nullable=False),
        sa.Column('campaign_status', sa.String(length=50), nullable=True),
        sa.Column('ad_set_id', sa.String(length=255), server_default='', nullable=False),
        sa.Column('ad_set_name', sa.String(length=500), nullable=True),
        sa.Column('ad_id', sa.String(length=255), server_default='', nullable=False),
        sa.Column('report_date', sa.Date(), nullable=False),
        sa.Column('impressions', sa.Integer(), nullable=True),
        sa.Column('reach', sa.Integer(), nullable=True),
        sa.Column('clicks', sa.Integer(), nullable=True),
        sa.Column('link_clicks', sa.Integer(), nullable=True),
        sa.Column('spend', sa.Numeric(precision=12, scale=2), server_default='0.00', nullable=False),
        sa.Column('currency', sa.String(length=10), server_default='USD', nullable=False),
        sa.Column('ctr', sa.Numeric(precision=10, scale=4), nullable=True),
        sa.Column('cpc', sa.Numeric(precision=12, scale=4), nullable=True),
        sa.Column('frequency', sa.Numeric(precision=10, scale=4), nullable=True),
        sa.Column('attributed_conversions', sa.Numeric(precision=12, scale=4), nullable=True),
        sa.Column('attributed_conversion_value', sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column('conversion_actions_json', sa.JSON(), nullable=True),
        sa.Column('attribution_window', sa.String(length=100), nullable=True),
        sa.Column('account_timezone', sa.String(length=100), nullable=True),
        sa.Column('device_category', sa.String(length=50), nullable=True),
        sa.Column('network_type', sa.String(length=50), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(['connection_id'], ['data_source_connections.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['store_id'], ['connected_stores.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint(
            'store_id',
            'provider',
            'ad_account_id',
            'campaign_id',
            'ad_set_id',
            'ad_id',
            'report_date',
            name='uq_ad_perf_identity',
        ),
    )
    op.create_index(op.f('ix_ad_performance_metrics_store_id'), 'ad_performance_metrics', ['store_id'], unique=False)
    op.create_index(op.f('ix_ad_performance_metrics_connection_id'), 'ad_performance_metrics', ['connection_id'], unique=False)
    op.create_index(op.f('ix_ad_performance_metrics_provider'), 'ad_performance_metrics', ['provider'], unique=False)
    op.create_index(op.f('ix_ad_performance_metrics_report_date'), 'ad_performance_metrics', ['report_date'], unique=False)
    op.create_index('ix_ad_perf_store_prov_date', 'ad_performance_metrics', ['store_id', 'provider', 'report_date'], unique=False)

    with op.batch_alter_table('merchants') as batch_op:
        batch_op.add_column(sa.Column('ai_data_consent', sa.Boolean(), server_default='0', nullable=False))
        batch_op.add_column(sa.Column('ai_consent_updated_at', sa.DateTime(timezone=True), nullable=True))

    with op.batch_alter_table('ai_diagnoses') as batch_op:
        batch_op.add_column(sa.Column('evidence_hash', sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column('model_name', sa.String(length=100), nullable=True))
        batch_op.add_column(sa.Column('prompt_version', sa.String(length=50), nullable=True))
        batch_op.create_index('ix_ai_diagnoses_evidence_hash', ['evidence_hash'], unique=False)

    with op.batch_alter_table('recommendations') as batch_op:
        batch_op.add_column(sa.Column('cro_category', sa.String(length=50), nullable=True))
        batch_op.add_column(sa.Column('evidence_hash', sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column('model_name', sa.String(length=100), nullable=True))
        batch_op.add_column(sa.Column('prompt_version', sa.String(length=50), nullable=True))
        batch_op.add_column(sa.Column('experiment_spec', sa.JSON(), nullable=True))
        batch_op.add_column(sa.Column('evidence_refs', sa.JSON(), nullable=True))
        batch_op.create_index('ix_recommendations_evidence_hash', ['evidence_hash'], unique=False)


def downgrade() -> None:
    with op.batch_alter_table('recommendations') as batch_op:
        batch_op.drop_index('ix_recommendations_evidence_hash')
        batch_op.drop_column('evidence_refs')
        batch_op.drop_column('experiment_spec')
        batch_op.drop_column('prompt_version')
        batch_op.drop_column('model_name')
        batch_op.drop_column('evidence_hash')
        batch_op.drop_column('cro_category')

    with op.batch_alter_table('ai_diagnoses') as batch_op:
        batch_op.drop_index('ix_ai_diagnoses_evidence_hash')
        batch_op.drop_column('prompt_version')
        batch_op.drop_column('model_name')
        batch_op.drop_column('evidence_hash')

    with op.batch_alter_table('merchants') as batch_op:
        batch_op.drop_column('ai_consent_updated_at')
        batch_op.drop_column('ai_data_consent')

    op.drop_index('ix_ad_perf_store_prov_date', table_name='ad_performance_metrics')
    op.drop_index(op.f('ix_ad_performance_metrics_report_date'), table_name='ad_performance_metrics')
    op.drop_index(op.f('ix_ad_performance_metrics_provider'), table_name='ad_performance_metrics')
    op.drop_index(op.f('ix_ad_performance_metrics_connection_id'), table_name='ad_performance_metrics')
    op.drop_index(op.f('ix_ad_performance_metrics_store_id'), table_name='ad_performance_metrics')
    op.drop_table('ad_performance_metrics')
