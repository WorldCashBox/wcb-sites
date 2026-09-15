"""Bind local site refs to the Office platform registry.

Revision ID: 0004_office_registry_binding
Revises: 0003_fk_hardening
Create Date: 2026-09-15
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004_office_registry_binding"
down_revision: Union[str, None] = "0003_fk_hardening"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "site_refs",
        sa.Column("registry_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        "site_refs", sa.Column("registry_version", sa.Integer(), nullable=True)
    )
    op.add_column(
        "site_refs",
        sa.Column("registry_synced_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_unique_constraint(
        "uq_site_refs_org_registry_id", "site_refs", ["org_id", "registry_id"]
    )
    op.create_check_constraint(
        "ck_site_refs_registry_binding",
        "site_refs",
        "(registry_id IS NULL AND registry_version IS NULL AND "
        "registry_synced_at IS NULL) OR "
        "(registry_id IS NOT NULL AND registry_version >= 1 AND "
        "registry_synced_at IS NOT NULL)",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_site_refs_registry_binding", "site_refs", type_="check"
    )
    op.drop_constraint(
        "uq_site_refs_org_registry_id", "site_refs", type_="unique"
    )
    op.drop_column("site_refs", "registry_synced_at")
    op.drop_column("site_refs", "registry_version")
    op.drop_column("site_refs", "registry_id")
