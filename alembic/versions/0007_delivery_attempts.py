"""Delivery attempts and outbox lease expiry.

Revision ID: 0007_delivery_attempts
Revises: 0006_release_outbox
Create Date: 2026-09-20
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0007_delivery_attempts"
down_revision: Union[str, None] = "0006_release_outbox"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "outbox_events",
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_outbox_events_lease_expires",
        "outbox_events",
        ["status", "lease_expires_at"],
    )

    op.create_table(
        "delivery_attempts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("org_id", sa.String(length=128), nullable=False),
        sa.Column("release_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("outbox_event_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("request_id", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("error_code", sa.String(length=128), nullable=True),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("attempt >= 1", name="ck_delivery_attempts_attempt_positive"),
        sa.CheckConstraint(
            "status IN ('delivering', 'succeeded', 'failed', 'unknown')",
            name="ck_delivery_attempts_status",
        ),
        sa.UniqueConstraint(
            "outbox_event_id",
            "attempt",
            name="uq_delivery_attempts_event_attempt",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "release_id"],
            ["releases.org_id", "releases.id"],
            name="fk_delivery_attempts_release_org",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["outbox_event_id"],
            ["outbox_events.id"],
            name="fk_delivery_attempts_outbox",
            ondelete="CASCADE",
        ),
    )
    op.create_index("ix_delivery_attempts_org_id", "delivery_attempts", ["org_id"])
    op.create_index(
        "ix_delivery_attempts_release",
        "delivery_attempts",
        ["org_id", "release_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_delivery_attempts_release", table_name="delivery_attempts")
    op.drop_index("ix_delivery_attempts_org_id", table_name="delivery_attempts")
    op.drop_table("delivery_attempts")
    op.drop_index("ix_outbox_events_lease_expires", table_name="outbox_events")
    op.drop_column("outbox_events", "lease_expires_at")
