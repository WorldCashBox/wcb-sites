"""Store server-generated assistant turns, separately from operator messages."""
from alembic import op

revision = "0014_assistant_turns"
down_revision = "0013_site_leads"


def upgrade():
    op.execute("""
        CREATE TABLE assistant_turns (
            org_id varchar(128) NOT NULL,
            site_id uuid NOT NULL,
            external_id uuid NOT NULL,
            conversation_id uuid NOT NULL,
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            message text NOT NULL,
            answer text NOT NULL,
            FOREIGN KEY (org_id,site_id) REFERENCES site_refs(org_id,id),
            PRIMARY KEY(org_id,site_id,external_id)
        )
    """)
    op.execute("CREATE INDEX ix_chat_history ON assistant_turns(org_id,site_id,conversation_id,created_at)")


def downgrade():
    op.drop_table("assistant_turns")
