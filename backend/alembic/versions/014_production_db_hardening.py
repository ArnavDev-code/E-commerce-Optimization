"""Production database hardening: missing indexes, composite indexes, partial unique guards, and Text/JSONB types."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "014_production_db_hardening"
down_revision = "013_account_tokens_email_verify"
branch_labels = None
depends_on = None


_SINGLE_COLUMN_INDEXES: list[tuple[str, str, str]] = [
    # Missing from 001_initial_schema.py & later migrations
    ("ix_product_variants_shopify_variant_id", "product_variants", "shopify_variant_id"),
    ("ix_product_variants_inventory_item_id", "product_variants", "inventory_item_id"),
    ("ix_orders_shopify_order_id", "orders", "shopify_order_id"),
    ("ix_order_items_product_id", "order_items", "product_id"),
    ("ix_order_items_variant_id", "order_items", "variant_id"),
    ("ix_order_items_shopify_line_item_id", "order_items", "shopify_line_item_id"),
    ("ix_storefront_events_session_id", "storefront_events", "session_id"),
    ("ix_storefront_events_shopify_product_id", "storefront_events", "shopify_product_id"),
    ("ix_storefront_events_event_timestamp", "storefront_events", "event_timestamp"),
    ("ix_ga4_metrics_store_id", "ga4_metrics", "store_id"),
    ("ix_ga4_metrics_report_date", "ga4_metrics", "report_date"),
    ("ix_funnel_metrics_store_id", "funnel_metrics", "store_id"),
    ("ix_funnel_metrics_product_id", "funnel_metrics", "product_id"),
    ("ix_funnel_metrics_period_start", "funnel_metrics", "period_start"),
    ("ix_funnel_metrics_period_end", "funnel_metrics", "period_end"),
    ("ix_inventory_snapshots_location_id", "inventory_snapshots", "location_id"),
    ("ix_external_analytics_metrics_connection_id", "external_analytics_metrics", "connection_id"),
    ("ix_external_analytics_metrics_product_id", "external_analytics_metrics", "product_id"),
    ("ix_detected_leaks_product_id", "detected_leaks", "product_id"),
    ("ix_recommendations_leak_id", "recommendations", "leak_id"),
    ("ix_recommendations_product_id", "recommendations", "product_id"),
    ("ix_experiments_recommendation_id", "experiments", "recommendation_id"),
    ("ix_experiments_product_id", "experiments", "product_id"),
    # New retention / query indexes
    ("ix_webhook_deliveries_received_at", "webhook_deliveries", "received_at"),
    ("ix_account_tokens_expires_at", "account_tokens", "expires_at"),
]

_COMPOSITE_INDEXES: list[tuple[str, str, list[str]]] = [
    ("ix_products_store_status", "products", ["store_id", "status"]),
    ("ix_orders_store_order_date", "orders", ["store_id", "order_date"]),
    ("ix_orders_store_test_date", "orders", ["store_id", "is_test", "order_date"]),
    ("ix_detected_leaks_store_status_detected", "detected_leaks", ["store_id", "status", "detected_at"]),
    ("ix_recommendations_store_status_created", "recommendations", ["store_id", "status", "created_at"]),
    ("ix_experiments_store_status_created", "experiments", ["store_id", "status", "created_at"]),
    ("ix_sync_logs_store_type_started", "sync_logs", ["store_id", "sync_type", "started_at"]),
    ("ix_webhook_deliveries_store_received", "webhook_deliveries", ["store_id", "received_at"]),
]


def _deduplicate_before_unique_indexes() -> None:
    """Remove any historical duplicate Shopify external IDs before enforcing uniqueness."""
    op.execute(
        sa.text(
            """
            DELETE FROM products
            WHERE id IN (
                SELECT id FROM (
                    SELECT id, ROW_NUMBER() OVER (
                        PARTITION BY store_id, shopify_product_id
                        ORDER BY created_at ASC, id ASC
                    ) AS rn
                    FROM products
                    WHERE shopify_product_id IS NOT NULL
                ) t WHERE t.rn > 1
            )
            """
        )
    )
    op.execute(
        sa.text(
            """
            DELETE FROM product_variants
            WHERE id IN (
                SELECT id FROM (
                    SELECT id, ROW_NUMBER() OVER (
                        PARTITION BY product_id, shopify_variant_id
                        ORDER BY synced_at DESC NULLS LAST, id ASC
                    ) AS rn
                    FROM product_variants
                    WHERE shopify_variant_id IS NOT NULL
                ) t WHERE t.rn > 1
            )
            """
        )
    )
    op.execute(
        sa.text(
            """
            DELETE FROM orders
            WHERE id IN (
                SELECT id FROM (
                    SELECT id, ROW_NUMBER() OVER (
                        PARTITION BY store_id, shopify_order_id
                        ORDER BY order_date DESC, id ASC
                    ) AS rn
                    FROM orders
                    WHERE shopify_order_id IS NOT NULL
                ) t WHERE t.rn > 1
            )
            """
        )
    )
    op.execute(
        sa.text(
            """
            DELETE FROM order_items
            WHERE id IN (
                SELECT id FROM (
                    SELECT id, ROW_NUMBER() OVER (
                        PARTITION BY order_id, shopify_line_item_id
                        ORDER BY id ASC
                    ) AS rn
                    FROM order_items
                    WHERE shopify_line_item_id IS NOT NULL
                ) t WHERE t.rn > 1
            )
            """
        )
    )


def upgrade() -> None:
    bind = op.get_bind()
    is_postgres = bind.dialect.name == "postgresql"

    # 1. Widen URL columns from String(1000) to Text (and use JSONB on Postgres)
    with op.batch_alter_table("products") as batch_op:
        batch_op.alter_column(
            "image_url",
            existing_type=sa.String(length=1000),
            type_=sa.Text(),
            existing_nullable=True,
        )

    with op.batch_alter_table("storefront_events") as batch_op:
        batch_op.alter_column(
            "page_url",
            existing_type=sa.String(length=1000),
            type_=sa.Text(),
            existing_nullable=True,
        )
        if is_postgres:
            batch_op.alter_column(
                "event_data",
                existing_type=sa.JSON(),
                type_=postgresql.JSONB(astext_type=sa.Text()),
                existing_nullable=True,
                postgresql_using="event_data::jsonb",
            )

    # 2. Create missing single-column and composite indexes
    for idx_name, table_name, col_name in _SINGLE_COLUMN_INDEXES:
        op.create_index(idx_name, table_name, [col_name], if_not_exists=True)

    for idx_name, table_name, cols in _COMPOSITE_INDEXES:
        op.create_index(idx_name, table_name, cols, if_not_exists=True)

    # 3. Enforce per-store/per-parent uniqueness on external Shopify IDs
    _deduplicate_before_unique_indexes()

    op.create_index(
        "uq_products_store_shopify_id",
        "products",
        ["store_id", "shopify_product_id"],
        unique=True,
        if_not_exists=True,
        postgresql_where=sa.text("shopify_product_id IS NOT NULL"),
        sqlite_where=sa.text("shopify_product_id IS NOT NULL"),
    )
    op.create_index(
        "uq_product_variants_product_shopify_id",
        "product_variants",
        ["product_id", "shopify_variant_id"],
        unique=True,
        if_not_exists=True,
        postgresql_where=sa.text("shopify_variant_id IS NOT NULL"),
        sqlite_where=sa.text("shopify_variant_id IS NOT NULL"),
    )
    op.create_index(
        "uq_orders_store_shopify_id",
        "orders",
        ["store_id", "shopify_order_id"],
        unique=True,
        if_not_exists=True,
        postgresql_where=sa.text("shopify_order_id IS NOT NULL"),
        sqlite_where=sa.text("shopify_order_id IS NOT NULL"),
    )
    op.create_index(
        "uq_order_items_order_shopify_line_id",
        "order_items",
        ["order_id", "shopify_line_item_id"],
        unique=True,
        if_not_exists=True,
        postgresql_where=sa.text("shopify_line_item_id IS NOT NULL"),
        sqlite_where=sa.text("shopify_line_item_id IS NOT NULL"),
    )


def downgrade() -> None:
    bind = op.get_bind()
    is_postgres = bind.dialect.name == "postgresql"

    op.drop_index("uq_order_items_order_shopify_line_id", table_name="order_items", if_exists=True)
    op.drop_index("uq_orders_store_shopify_id", table_name="orders", if_exists=True)
    op.drop_index("uq_product_variants_product_shopify_id", table_name="product_variants", if_exists=True)
    op.drop_index("uq_products_store_shopify_id", table_name="products", if_exists=True)

    for idx_name, table_name, _ in reversed(_COMPOSITE_INDEXES):
        op.drop_index(idx_name, table_name=table_name, if_exists=True)

    for idx_name, table_name, _ in reversed(_SINGLE_COLUMN_INDEXES):
        op.drop_index(idx_name, table_name=table_name, if_exists=True)

    with op.batch_alter_table("storefront_events") as batch_op:
        if is_postgres:
            batch_op.alter_column(
                "event_data",
                existing_type=postgresql.JSONB(astext_type=sa.Text()),
                type_=sa.JSON(),
                existing_nullable=True,
                postgresql_using="event_data::json",
            )
        batch_op.alter_column(
            "page_url",
            existing_type=sa.Text(),
            type_=sa.String(length=1000),
            existing_nullable=True,
        )

    with op.batch_alter_table("products") as batch_op:
        batch_op.alter_column(
            "image_url",
            existing_type=sa.Text(),
            type_=sa.String(length=1000),
            existing_nullable=True,
        )

