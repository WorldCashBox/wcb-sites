"""Add catalog release stream isolation.

Revision ID: 0010_catalog_release_stream
Revises: 0009_media_foundation
Create Date: 2026-09-22
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0010_catalog_release_stream"
down_revision: Union[str, None] = "0009_media_foundation"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Drop observed FK first — it depends on uq_releases_org_site_env_id.
    op.drop_constraint(
        "fk_observed_deployments_release_org_site_env",
        "observed_deployments",
        type_="foreignkey",
    )

    op.add_column(
        "releases",
        sa.Column(
            "stream",
            sa.String(length=32),
            nullable=False,
            server_default="content",
        ),
    )
    op.create_check_constraint(
        "ck_releases_stream",
        "releases",
        "stream IN ('content', 'catalog')",
    )
    op.drop_constraint("fk_releases_rollback_of", "releases", type_="foreignkey")
    op.drop_constraint("uq_releases_org_site_env_id", "releases", type_="unique")
    op.drop_constraint("uq_releases_org_site_env_number", "releases", type_="unique")
    op.drop_index("ix_releases_org_site_env_created", table_name="releases")
    op.create_unique_constraint(
        "uq_releases_org_site_env_stream_id",
        "releases",
        ["org_id", "site_id", "environment", "stream", "id"],
    )
    op.create_unique_constraint(
        "uq_releases_org_site_env_stream_number",
        "releases",
        ["org_id", "site_id", "environment", "stream", "number"],
    )
    op.create_index(
        "ix_releases_org_site_env_stream_created",
        "releases",
        ["org_id", "site_id", "environment", "stream", "created_at"],
    )
    op.create_foreign_key(
        "fk_releases_rollback_of",
        "releases",
        "releases",
        ["org_id", "site_id", "environment", "stream", "rollback_of_id"],
        ["org_id", "site_id", "environment", "stream", "id"],
        ondelete="RESTRICT",
    )

    op.drop_constraint("pk_observed_deployments", "observed_deployments", type_="primary")
    op.add_column(
        "observed_deployments",
        sa.Column(
            "stream",
            sa.String(length=32),
            nullable=False,
            server_default="content",
        ),
    )
    op.create_primary_key(
        "pk_observed_deployments",
        "observed_deployments",
        ["org_id", "site_id", "environment", "stream"],
    )
    op.create_check_constraint(
        "ck_observed_deployments_stream",
        "observed_deployments",
        "stream IN ('content', 'catalog')",
    )
    op.create_foreign_key(
        "fk_observed_deployments_release_org_site_env_stream",
        "observed_deployments",
        "releases",
        ["org_id", "site_id", "environment", "stream", "release_id"],
        ["org_id", "site_id", "environment", "stream", "id"],
        ondelete="RESTRICT",
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_observed_deployments_release_org_site_env_stream",
        "observed_deployments",
        type_="foreignkey",
    )
    op.drop_constraint(
        "ck_observed_deployments_stream",
        "observed_deployments",
        type_="check",
    )
    op.drop_constraint("pk_observed_deployments", "observed_deployments", type_="primary")
    op.drop_column("observed_deployments", "stream")
    op.create_primary_key(
        "pk_observed_deployments",
        "observed_deployments",
        ["org_id", "site_id", "environment"],
    )

    op.drop_constraint("fk_releases_rollback_of", "releases", type_="foreignkey")
    op.drop_index("ix_releases_org_site_env_stream_created", table_name="releases")
    op.drop_constraint(
        "uq_releases_org_site_env_stream_number", "releases", type_="unique"
    )
    op.drop_constraint(
        "uq_releases_org_site_env_stream_id", "releases", type_="unique"
    )
    op.drop_constraint("ck_releases_stream", "releases", type_="check")
    op.drop_column("releases", "stream")
    op.create_unique_constraint(
        "uq_releases_org_site_env_id",
        "releases",
        ["org_id", "site_id", "environment", "id"],
    )
    op.create_unique_constraint(
        "uq_releases_org_site_env_number",
        "releases",
        ["org_id", "site_id", "environment", "number"],
    )
    op.create_index(
        "ix_releases_org_site_env_created",
        "releases",
        ["org_id", "site_id", "environment", "created_at"],
    )
    op.create_foreign_key(
        "fk_releases_rollback_of",
        "releases",
        "releases",
        ["org_id", "site_id", "environment", "rollback_of_id"],
        ["org_id", "site_id", "environment", "id"],
        ondelete="RESTRICT",
    )
    # Recreate observed FK after release unique key exists again.
    op.create_foreign_key(
        "fk_observed_deployments_release_org_site_env",
        "observed_deployments",
        "releases",
        ["org_id", "site_id", "environment", "release_id"],
        ["org_id", "site_id", "environment", "id"],
        ondelete="RESTRICT",
    )
