"""Allow optional sales policy on both catalog projections."""
from alembic import op
import sqlalchemy as sa

revision = "0019_product_sales"
down_revision = "0018_catalog_control"

SALES = '''{"type": "object", "additionalProperties": false, "properties": {"backorder": {"type": "boolean"}, "leadTime": {"type": "string", "maxLength": 80}, "showQuantity": {"type": "boolean"}}}'''
SCOPE = """
    FROM site_refs AS s
    WHERE s.id = t.site_id AND s.org_id = t.org_id AND s.org_id = 'wcb'
      AND s.site_key IN ('worldcashbox', 'evobox')
      AND t.key = 'product' AND t.schema_version = 1
"""


def upgrade():
    op.get_bind().execute(sa.text("""
        UPDATE content_types AS t
        SET json_schema = jsonb_set(t.json_schema, '{properties,sales}', CAST(:schema AS jsonb))
    """ + SCOPE), {"schema": SALES})


def downgrade():
    op.execute("UPDATE content_types AS t SET json_schema = t.json_schema #- '{properties,sales}' " + SCOPE)
