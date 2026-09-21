"""Add superseded outbox status and single-active-generation guard.

Revision ID: 0008_outbox_superseded
Revises: 0007_delivery_attempts
Create Date: 2026-09-20
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0008_outbox_superseded"
down_revision: Union[str, None] = "0007_delivery_attempts"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_constraint("ck_outbox_events_status", "outbox_events", type_="check")
    op.create_check_constraint(
        "ck_outbox_events_status",
        "outbox_events",
        "status IN ('pending', 'claimed', 'completed', 'failed', 'superseded')",
    )
    op.create_index(
        "uq_outbox_events_active_org_aggregate_topic",
        "outbox_events",
        ["org_id", "aggregate_id", "topic"],
        unique=True,
        postgresql_where=sa.text("status IN ('pending', 'claimed')"),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_outbox_events_active_org_aggregate_topic",
        table_name="outbox_events",
    )
    op.execute(
        "UPDATE outbox_events SET status = 'failed' "
        "WHERE status = 'superseded'"
    )
    op.drop_constraint("ck_outbox_events_status", "outbox_events", type_="check")
    op.create_check_constraint(
        "ck_outbox_events_status",
        "outbox_events",
        "status IN ('pending', 'claimed', 'completed', 'failed')",
    )
