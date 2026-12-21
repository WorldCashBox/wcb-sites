"""Store manual catalog order independently of product revisions."""
import sqlalchemy as sa
from alembic import op

revision = "0016_product_position"
down_revision = "0015_chatbots"


def upgrade():
    op.add_column("entries", sa.Column("website_position", sa.Integer(), nullable=True))


def downgrade():
    op.drop_column("entries", "website_position")
