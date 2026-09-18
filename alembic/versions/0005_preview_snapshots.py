"""Immutable draft preview snapshots.

Revision ID: 0005_preview_snapshots
Revises: 0004_office_registry_binding
Create Date: 2026-09-16
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0005_preview_snapshots"
down_revision: Union[str, None] = "0004_office_registry_binding"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "preview_snapshots",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("org_id", sa.String(128), nullable=False),
        sa.Column("site_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("entry_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("revision_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("snapshot", postgresql.JSONB(), nullable=False),
        sa.Column("snapshot_checksum", sa.String(71), nullable=False),
        sa.Column("created_by", sa.String(128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["org_id", "site_id"], ["site_refs.org_id", "site_refs.id"],
            name="fk_preview_snapshots_site_org", ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "entry_id", "revision_id"],
            ["revisions.org_id", "revisions.entry_id", "revisions.id"],
            name="fk_preview_snapshots_revision_org_entry", ondelete="RESTRICT",
        ),
    )
    op.create_index(
        "ix_preview_snapshots_org_site_created", "preview_snapshots",
        ["org_id", "site_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_preview_snapshots_org_site_created", table_name="preview_snapshots")
    op.drop_table("preview_snapshots")
