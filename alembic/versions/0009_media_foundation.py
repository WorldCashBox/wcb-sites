"""Tenant-scoped media storage foundation.

Revision ID: 0009_media_foundation
Revises: 0008_outbox_superseded
Create Date: 2026-09-21
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0009_media_foundation"
down_revision: Union[str, None] = "0008_outbox_superseded"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _uuid() -> sa.Column:
    return sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False)


def upgrade() -> None:
    op.create_table(
        "media_assets",
        _uuid(),
        sa.Column("org_id", sa.String(128), nullable=False),
        sa.Column("site_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("created_by", sa.String(128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("org_id", "id", name="uq_media_assets_org_id"),
        sa.UniqueConstraint("org_id", "site_id", "id", name="uq_media_assets_org_site_id"),
        sa.ForeignKeyConstraint(
            ["org_id", "site_id"], ["site_refs.org_id", "site_refs.id"],
            name="fk_media_assets_site_org", ondelete="RESTRICT",
        ),
    )
    op.create_index("ix_media_assets_org_site_created", "media_assets", ["org_id", "site_id", "created_at"])

    op.create_table(
        "media_versions",
        _uuid(),
        sa.Column("org_id", sa.String(128), nullable=False),
        sa.Column("site_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("asset_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("byte_size", sa.BigInteger(), nullable=False),
        sa.Column("media_type", sa.String(128), nullable=False),
        sa.Column("width", sa.Integer(), nullable=False),
        sa.Column("height", sa.Integer(), nullable=False),
        sa.Column("original_key", sa.String(1024), nullable=False),
        sa.Column("created_by", sa.String(128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("byte_size > 0", name="ck_media_versions_size_positive"),
        sa.CheckConstraint("width > 0 AND height > 0", name="ck_media_versions_dimensions_positive"),
        sa.UniqueConstraint("org_id", "site_id", "asset_id", "sha256", name="uq_media_versions_asset_sha"),
        sa.UniqueConstraint("org_id", "site_id", "id", name="uq_media_versions_org_site_id"),
        sa.ForeignKeyConstraint(
            ["org_id", "site_id", "asset_id"],
            ["media_assets.org_id", "media_assets.site_id", "media_assets.id"],
            name="fk_media_versions_asset_org_site", ondelete="RESTRICT",
        ),
    )

    op.create_table(
        "media_variants",
        _uuid(),
        sa.Column("org_id", sa.String(128), nullable=False),
        sa.Column("site_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("version_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("byte_size", sa.BigInteger(), nullable=False),
        sa.Column("media_type", sa.String(128), nullable=False),
        sa.Column("width", sa.Integer(), nullable=False),
        sa.Column("height", sa.Integer(), nullable=False),
        sa.Column("object_key", sa.String(1024), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("byte_size > 0", name="ck_media_variants_size_positive"),
        sa.CheckConstraint("width > 0 AND height > 0", name="ck_media_variants_dimensions_positive"),
        sa.UniqueConstraint("org_id", "site_id", "version_id", "name", name="uq_media_variants_version_name"),
        sa.UniqueConstraint("org_id", "site_id", "object_key", name="uq_media_variants_object_key"),
        sa.ForeignKeyConstraint(
            ["org_id", "site_id", "version_id"],
            ["media_versions.org_id", "media_versions.site_id", "media_versions.id"],
            name="fk_media_variants_version_org_site", ondelete="RESTRICT",
        ),
    )

    op.create_table(
        "media_upload_sessions",
        _uuid(),
        sa.Column("org_id", sa.String(128), nullable=False),
        sa.Column("site_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("asset_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("declared_media_type", sa.String(128), nullable=False),
        sa.Column("declared_byte_size", sa.BigInteger(), nullable=False),
        sa.Column("declared_sha256", sa.String(64), nullable=False),
        sa.Column("object_key", sa.String(1024), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("version_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("failure_code", sa.String(128), nullable=True),
        sa.Column("created_by", sa.String(128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("declared_byte_size > 0", name="ck_media_upload_sessions_size_positive"),
        sa.CheckConstraint("status IN ('pending', 'completed', 'failed')", name="ck_media_upload_sessions_status"),
        sa.CheckConstraint(
            "(status = 'completed' AND version_id IS NOT NULL AND completed_at IS NOT NULL AND failure_code IS NULL) OR "
            "(status = 'failed' AND version_id IS NULL AND failure_code IS NOT NULL) OR "
            "(status = 'pending' AND version_id IS NULL AND completed_at IS NULL AND failure_code IS NULL)",
            name="ck_media_upload_sessions_state",
        ),
        sa.UniqueConstraint(
            "org_id", "site_id", "asset_id", "declared_sha256",
            name="uq_media_upload_sessions_asset_sha",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "site_id", "asset_id"],
            ["media_assets.org_id", "media_assets.site_id", "media_assets.id"],
            name="fk_media_upload_sessions_asset_org_site", ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "site_id", "version_id"],
            ["media_versions.org_id", "media_versions.site_id", "media_versions.id"],
            name="fk_media_upload_sessions_version_org_site", ondelete="RESTRICT",
        ),
    )
    op.create_index(
        "ix_media_upload_sessions_expiry",
        "media_upload_sessions", ["status", "expires_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_media_upload_sessions_expiry", table_name="media_upload_sessions")
    op.drop_table("media_upload_sessions")
    op.drop_table("media_variants")
    op.drop_table("media_versions")
    op.drop_index("ix_media_assets_org_site_created", table_name="media_assets")
    op.drop_table("media_assets")
