"""Track whether a catalog product is included in public releases.

Revision ID: 0012_product_website_visibility
Revises: 0011_blog_release_stream
Create Date: 2026-10-23
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0012_product_website_visibility"
down_revision: Union[str, None] = "0011_blog_release_stream"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "entries",
        sa.Column(
            "website_visible",
            sa.Boolean(),
            nullable=False,
            server_default=sa.true(),
        ),
    )


def downgrade() -> None:
    op.drop_column("entries", "website_visible")
