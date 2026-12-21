"""Private catalog metadata, never included in public snapshots."""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0018_catalog_control"
down_revision = "0017_catalog_showcase"


def upgrade():
    op.add_column("content_types", sa.Column("import_mode", sa.String(12), nullable=False, server_default="stock"))
    op.add_column("entries", sa.Column("catalog_control", JSONB(), nullable=False, server_default="{}"))


def downgrade():
    op.drop_column("content_types", "import_mode")
    op.drop_column("entries", "catalog_control")
