"""Durable release, outbox and observed deployment tables.

Revision ID: 0006_release_outbox
Revises: 0005_preview_snapshots
Create Date: 2026-09-20
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006_release_outbox"
down_revision: Union[str, None] = "0005_preview_snapshots"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

RELEASE_STATUSES = ("queued", "delivering", "succeeded", "failed", "unknown")
OUTBOX_STATUSES = ("pending", "claimed", "completed", "failed")


def upgrade() -> None:
    op.create_unique_constraint(
        "uq_entries_org_site_id",
        "entries",
        ["org_id", "site_id", "id"],
    )

    op.create_table(
        "releases",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("org_id", sa.String(length=128), nullable=False),
        sa.Column("site_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("environment", sa.String(length=64), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("manifest_checksum", sa.String(length=71), nullable=False),
        sa.Column("rollback_of_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_by", sa.String(length=128), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('queued', 'delivering', 'succeeded', 'failed', 'unknown')",
            name="ck_releases_status",
        ),
        sa.CheckConstraint("number >= 1", name="ck_releases_number_positive"),
        sa.UniqueConstraint("org_id", "id", name="uq_releases_org_id"),
        sa.UniqueConstraint(
            "org_id",
            "site_id",
            "id",
            name="uq_releases_org_site_id",
        ),
        sa.UniqueConstraint(
            "org_id",
            "site_id",
            "environment",
            "id",
            name="uq_releases_org_site_env_id",
        ),
        sa.UniqueConstraint(
            "org_id",
            "site_id",
            "environment",
            "number",
            name="uq_releases_org_site_env_number",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "site_id"],
            ["site_refs.org_id", "site_refs.id"],
            name="fk_releases_site_org",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "site_id", "environment", "rollback_of_id"],
            [
                "releases.org_id",
                "releases.site_id",
                "releases.environment",
                "releases.id",
            ],
            name="fk_releases_rollback_of",
            ondelete="RESTRICT",
        ),
    )
    op.create_index("ix_releases_org_id", "releases", ["org_id"])
    op.create_index(
        "ix_releases_org_site_env_created",
        "releases",
        ["org_id", "site_id", "environment", "created_at"],
    )

    op.create_table(
        "release_items",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("org_id", sa.String(length=128), nullable=False),
        sa.Column("site_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("release_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("entry_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("revision_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.UniqueConstraint(
            "org_id",
            "release_id",
            "entry_id",
            name="uq_release_items_org_release_entry",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "site_id", "release_id"],
            ["releases.org_id", "releases.site_id", "releases.id"],
            name="fk_release_items_release_org_site",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "site_id", "entry_id"],
            ["entries.org_id", "entries.site_id", "entries.id"],
            name="fk_release_items_entry_org_site",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "entry_id", "revision_id"],
            ["revisions.org_id", "revisions.entry_id", "revisions.id"],
            name="fk_release_items_revision_org_entry",
            ondelete="RESTRICT",
        ),
    )
    op.create_index("ix_release_items_org_id", "release_items", ["org_id"])

    op.create_table(
        "outbox_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("org_id", sa.String(length=128), nullable=False),
        sa.Column("topic", sa.String(length=128), nullable=False),
        sa.Column("aggregate_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("delivery_key", sa.String(length=255), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "available_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('pending', 'claimed', 'completed', 'failed')",
            name="ck_outbox_events_status",
        ),
        sa.CheckConstraint("attempts >= 0", name="ck_outbox_events_attempts_nonneg"),
        sa.UniqueConstraint("delivery_key", name="uq_outbox_events_delivery_key"),
        sa.ForeignKeyConstraint(
            ["org_id", "aggregate_id"],
            ["releases.org_id", "releases.id"],
            name="fk_outbox_events_release_org",
            ondelete="CASCADE",
        ),
    )
    op.create_index("ix_outbox_events_org_id", "outbox_events", ["org_id"])
    op.create_index(
        "ix_outbox_events_available",
        "outbox_events",
        ["status", "available_at"],
    )

    op.create_table(
        "observed_deployments",
        sa.Column("org_id", sa.String(length=128), nullable=False),
        sa.Column("site_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("environment", sa.String(length=64), nullable=False),
        sa.Column("release_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("manifest_checksum", sa.String(length=71), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint(
            "org_id",
            "site_id",
            "environment",
            name="pk_observed_deployments",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "site_id"],
            ["site_refs.org_id", "site_refs.id"],
            name="fk_observed_deployments_site_org",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "site_id", "environment", "release_id"],
            [
                "releases.org_id",
                "releases.site_id",
                "releases.environment",
                "releases.id",
            ],
            name="fk_observed_deployments_release_org_site_env",
            ondelete="RESTRICT",
        ),
    )


def downgrade() -> None:
    op.drop_table("observed_deployments")
    op.drop_index("ix_outbox_events_available", table_name="outbox_events")
    op.drop_index("ix_outbox_events_org_id", table_name="outbox_events")
    op.drop_table("outbox_events")
    op.drop_index("ix_release_items_org_id", table_name="release_items")
    op.drop_table("release_items")
    op.drop_index("ix_releases_org_site_env_created", table_name="releases")
    op.drop_index("ix_releases_org_id", table_name="releases")
    op.drop_table("releases")
    op.drop_constraint("uq_entries_org_site_id", "entries", type_="unique")
