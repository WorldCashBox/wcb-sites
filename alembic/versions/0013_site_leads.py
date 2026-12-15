"""Site leads, isolated by the Office registry projection."""
from alembic import op

revision = "0013_site_leads"
down_revision = "0012_product_website_visibility"


def upgrade():
    op.execute("""
        CREATE TABLE site_leads (
            id uuid PRIMARY KEY,
            org_id varchar(128) NOT NULL,
            site_id uuid NOT NULL,
            external_id uuid NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            status text NOT NULL DEFAULT 'new' CHECK(status IN ('new','working','done','spam')),
            payload jsonb NOT NULL,
            FOREIGN KEY (org_id,site_id) REFERENCES site_refs(org_id,id),
            UNIQUE(org_id,site_id,external_id)
        )
    """)
    op.execute("CREATE INDEX ix_leads_recent ON site_leads(org_id,site_id,created_at DESC,id DESC)")


def downgrade():
    op.drop_table("site_leads")
