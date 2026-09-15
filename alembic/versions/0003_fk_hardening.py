"""Fix base_revision tenant FK and audit ON DELETE semantics.

Revision ID: 0003_fk_hardening
Revises: 0002_tenant_integrity
Create Date: 2026-09-15

- base_revision_id must reference a revision of the same org_id and entry_id
- audit composite FK cannot use ON DELETE SET NULL while org_id is NOT NULL
"""

from typing import Sequence, Union

from alembic import op

revision: str = "0003_fk_hardening"
down_revision: Union[str, None] = "0002_tenant_integrity"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_unique_constraint(
        "uq_revisions_org_entry_id",
        "revisions",
        ["org_id", "entry_id", "id"],
    )

    op.drop_constraint(
        "revisions_base_revision_id_fkey",
        "revisions",
        type_="foreignkey",
    )
    op.create_foreign_key(
        "fk_revisions_base_org_entry",
        "revisions",
        "revisions",
        ["org_id", "entry_id", "base_revision_id"],
        ["org_id", "entry_id", "id"],
        ondelete="RESTRICT",
    )

    op.drop_constraint("fk_audit_events_site_org", "audit_events", type_="foreignkey")
    op.create_foreign_key(
        "fk_audit_events_site_org",
        "audit_events",
        "site_refs",
        ["org_id", "site_id"],
        ["org_id", "id"],
        ondelete="RESTRICT",
    )


def downgrade() -> None:
    op.drop_constraint("fk_audit_events_site_org", "audit_events", type_="foreignkey")
    op.create_foreign_key(
        "fk_audit_events_site_org",
        "audit_events",
        "site_refs",
        ["org_id", "site_id"],
        ["org_id", "id"],
        ondelete="SET NULL",
    )

    op.drop_constraint("fk_revisions_base_org_entry", "revisions", type_="foreignkey")
    op.create_foreign_key(
        "revisions_base_revision_id_fkey",
        "revisions",
        "revisions",
        ["base_revision_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.drop_constraint("uq_revisions_org_entry_id", "revisions", type_="unique")
