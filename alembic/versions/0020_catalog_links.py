"""At most one active placement of a source per site."""
from alembic import op

revision = "0020_catalog_links"
down_revision = "0019_product_sales"


def upgrade():
    op.execute("""
        CREATE UNIQUE INDEX uq_entries_active_catalog_source
        ON entries (org_id, (catalog_control->>'source'), site_id)
        WHERE archived_at IS NULL AND catalog_control->>'source' IS NOT NULL
    """)


def downgrade():
    op.drop_index("uq_entries_active_catalog_source", table_name="entries")
