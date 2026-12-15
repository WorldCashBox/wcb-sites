"""One chatbot profile per registered site."""
from alembic import op

revision = "0015_chatbots"
down_revision = "0014_assistant_turns"


def upgrade():
    op.execute("""
        CREATE TABLE site_chatbots (
            org_id varchar(128) NOT NULL,
            site_id uuid NOT NULL,
            name varchar(80) NOT NULL,
            welcome varchar(1000) NOT NULL,
            history_enabled boolean NOT NULL,
            version integer NOT NULL,
            PRIMARY KEY(org_id, site_id),
            FOREIGN KEY(org_id, site_id) REFERENCES site_refs(org_id, id)
        )
    """)


def downgrade():
    op.drop_table("site_chatbots")
