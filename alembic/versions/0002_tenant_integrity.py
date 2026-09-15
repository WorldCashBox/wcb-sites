"""Add composite tenant integrity foreign keys.

Revision ID: 0002_tenant_integrity
Revises: 0001_slice01
Create Date: 2026-09-15
"""

from typing import Sequence, Union

from alembic import op

revision: str = "0002_tenant_integrity"
down_revision: Union[str, None] = "0001_slice01"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_unique_constraint("uq_site_refs_org_id", "site_refs", ["org_id", "id"])
    op.create_unique_constraint(
        "uq_content_types_org_id", "content_types", ["org_id", "id"]
    )
    op.create_unique_constraint("uq_entries_org_id", "entries", ["org_id", "id"])

    op.drop_constraint("content_types_site_id_fkey", "content_types", type_="foreignkey")
    op.create_foreign_key(
        "fk_content_types_site_org",
        "content_types",
        "site_refs",
        ["org_id", "site_id"],
        ["org_id", "id"],
        ondelete="CASCADE",
    )

    op.drop_constraint("entries_site_id_fkey", "entries", type_="foreignkey")
    op.drop_constraint("entries_content_type_id_fkey", "entries", type_="foreignkey")
    op.create_foreign_key(
        "fk_entries_site_org",
        "entries",
        "site_refs",
        ["org_id", "site_id"],
        ["org_id", "id"],
        ondelete="CASCADE",
    )
    op.create_foreign_key(
        "fk_entries_content_type_org",
        "entries",
        "content_types",
        ["org_id", "content_type_id"],
        ["org_id", "id"],
        ondelete="CASCADE",
    )

    op.drop_constraint("revisions_entry_id_fkey", "revisions", type_="foreignkey")
    op.create_foreign_key(
        "fk_revisions_entry_org",
        "revisions",
        "entries",
        ["org_id", "entry_id"],
        ["org_id", "id"],
        ondelete="CASCADE",
    )

    op.drop_constraint("audit_events_site_id_fkey", "audit_events", type_="foreignkey")
    op.create_foreign_key(
        "fk_audit_events_site_org",
        "audit_events",
        "site_refs",
        ["org_id", "site_id"],
        ["org_id", "id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint("fk_audit_events_site_org", "audit_events", type_="foreignkey")
    op.create_foreign_key(
        "audit_events_site_id_fkey",
        "audit_events",
        "site_refs",
        ["site_id"],
        ["id"],
        ondelete="SET NULL",
    )

    op.drop_constraint("fk_revisions_entry_org", "revisions", type_="foreignkey")
    op.create_foreign_key(
        "revisions_entry_id_fkey",
        "revisions",
        "entries",
        ["entry_id"],
        ["id"],
        ondelete="CASCADE",
    )

    op.drop_constraint("fk_entries_content_type_org", "entries", type_="foreignkey")
    op.drop_constraint("fk_entries_site_org", "entries", type_="foreignkey")
    op.create_foreign_key(
        "entries_content_type_id_fkey",
        "entries",
        "content_types",
        ["content_type_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_foreign_key(
        "entries_site_id_fkey",
        "entries",
        "site_refs",
        ["site_id"],
        ["id"],
        ondelete="CASCADE",
    )

    op.drop_constraint("fk_content_types_site_org", "content_types", type_="foreignkey")
    op.create_foreign_key(
        "content_types_site_id_fkey",
        "content_types",
        "site_refs",
        ["site_id"],
        ["id"],
        ondelete="CASCADE",
    )

    op.drop_constraint("uq_entries_org_id", "entries", type_="unique")
    op.drop_constraint("uq_content_types_org_id", "content_types", type_="unique")
    op.drop_constraint("uq_site_refs_org_id", "site_refs", type_="unique")
