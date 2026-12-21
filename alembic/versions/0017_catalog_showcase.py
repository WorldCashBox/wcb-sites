"""Allow showcase selections in existing catalog schemas."""
import sqlalchemy as sa
from alembic import op

revision = "0017_catalog_showcase"
down_revision = "0016_product_position"

SHOWCASE = """{
  "type": "object",
  "additionalProperties": false,
  "required": [
    "home",
    "categories"
  ],
  "properties": {
    "home": {
      "type": "array",
      "uniqueItems": true,
      "maxItems": 8,
      "items": {
        "type": "string",
        "minLength": 1,
        "maxLength": 128,
        "pattern": "^[A-Za-z0-9._:-]+$"
      }
    },
    "categories": {
      "type": "object",
      "maxProperties": 50,
      "propertyNames": {
        "pattern": "^[a-z0-9_]{1,64}$"
      },
      "additionalProperties": {
        "type": "array",
        "uniqueItems": true,
        "maxItems": 30,
        "items": {
          "type": "string",
          "minLength": 1,
          "maxLength": 128,
          "pattern": "^[A-Za-z0-9._:-]+$"
        }
      }
    }
  }
}"""

SCOPE = """
    FROM site_refs AS s
    WHERE s.id = t.site_id AND s.org_id = t.org_id AND s.site_key = 'worldcashbox'
      AND t.key = 'catalog.taxonomy' AND t.schema_version = 1
"""


def upgrade():
    op.get_bind().execute(sa.text("""
        UPDATE content_types AS t
        SET json_schema = jsonb_set(t.json_schema, '{properties,showcase}', CAST(:schema AS jsonb))
    """ + SCOPE), {"schema": SHOWCASE})


def downgrade():
    op.execute("UPDATE content_types AS t SET json_schema = t.json_schema #- '{properties,showcase}' " + SCOPE)
