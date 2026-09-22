"""Add blog release stream isolation.

Revision ID: 0011_blog_release_stream
Revises: 0010_catalog_release_stream
Create Date: 2026-09-22
"""

from typing import Sequence, Union

from alembic import op

revision: str = "0011_blog_release_stream"
down_revision: Union[str, None] = "0010_catalog_release_stream"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_constraint("ck_releases_stream", "releases", type_="check")
    op.create_check_constraint(
        "ck_releases_stream",
        "releases",
        "stream IN ('content', 'catalog', 'blog')",
    )

    op.drop_constraint(
        "ck_observed_deployments_stream", "observed_deployments", type_="check"
    )
    op.create_check_constraint(
        "ck_observed_deployments_stream",
        "observed_deployments",
        "stream IN ('content', 'catalog', 'blog')",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_observed_deployments_stream", "observed_deployments", type_="check"
    )
    op.create_check_constraint(
        "ck_observed_deployments_stream",
        "observed_deployments",
        "stream IN ('content', 'catalog')",
    )

    op.drop_constraint("ck_releases_stream", "releases", type_="check")
    op.create_check_constraint(
        "ck_releases_stream",
        "releases",
        "stream IN ('content', 'catalog')",
    )
