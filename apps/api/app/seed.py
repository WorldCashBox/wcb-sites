from __future__ import annotations

"""Idempotent seed for worldcashbox + site_settings@1.

Registered schema versions are immutable: a changed manifest requires a new
schema_version and migration, not an in-place overwrite.
"""

import uuid

from sqlalchemy import select

from app.checksum import payload_checksum, schema_contract_checksum
from app.config import get_settings
from app.db import SessionLocal
from app.models import ContentType, Entry, Revision, SiteRef
from app.security import load_site_settings_schema

SEED_ORG_ID = "wcb"
SEED_SITE_KEY = "worldcashbox"
SEED_ENTRY_KEY = "site:global"
SEED_ACTOR = "seed"

DEFAULT_PAYLOAD = {
    "brand_name": "WorldCashbox",
    "phone": {
        "e164": "+74232799759",
        "display": "+7 (423) 2-799-759",
    },
    "email": "vl@worldcashbox.ru",
    "address": {
        "region": "Приморский край",
        "locality": "Владивосток",
        "street": "ул. Толстого 32а",
        "office": "офис 308",
    },
    "footer": {
        "contact_copy": "WorldCashbox · Владивосток · ул. Толстого 32а, офис 308",
    },
}

UI_SCHEMA = {
    "order": [
        "brand_name",
        "phone.e164",
        "phone.display",
        "email",
        "address.region",
        "address.locality",
        "address.street",
        "address.office",
        "footer.contact_copy",
    ],
    "widgets": {
        "brand_name": "text",
        "phone.e164": "tel",
        "phone.display": "text",
        "email": "email",
        "address.region": "text",
        "address.locality": "text",
        "address.street": "text",
        "address.office": "text",
        "footer.contact_copy": "textarea",
    },
}


class SchemaVersionConflictError(RuntimeError):
    """Raised when an existing schema version no longer matches the manifest."""


def seed(session=None) -> dict[str, str]:
    own_session = session is None
    db = session or SessionLocal()
    try:
        site = db.scalars(
            select(SiteRef).where(
                SiteRef.org_id == SEED_ORG_ID, SiteRef.site_key == SEED_SITE_KEY
            )
        ).first()
        if site is None:
            site = SiteRef(
                id=uuid.uuid4(),
                org_id=SEED_ORG_ID,
                site_key=SEED_SITE_KEY,
                name="worldcashbox.ru",
                origins={
                    "production": "https://worldcashbox.ru",
                    "preview": "https://worldcashbox.ru",
                },
                active=True,
            )
            db.add(site)
            db.flush()

        schema = load_site_settings_schema()
        expected_checksum = schema_contract_checksum(schema, UI_SCHEMA)
        content_type = db.scalars(
            select(ContentType).where(
                ContentType.org_id == SEED_ORG_ID,
                ContentType.site_id == site.id,
                ContentType.key == "site_settings",
                ContentType.schema_version == 1,
            )
        ).first()
        if content_type is None:
            content_type = ContentType(
                id=uuid.uuid4(),
                org_id=SEED_ORG_ID,
                site_id=site.id,
                key="site_settings",
                schema_version=1,
                json_schema=schema,
                ui_schema=UI_SCHEMA,
                active=True,
            )
            db.add(content_type)
            db.flush()
        else:
            stored_checksum = schema_contract_checksum(
                content_type.json_schema, content_type.ui_schema
            )
            if stored_checksum != expected_checksum:
                raise SchemaVersionConflictError(
                    "Registered site_settings@1 schema/ui_schema differs from manifest. "
                    "Do not overwrite an existing schema_version; introduce schema_version=2 "
                    f"via migration. stored={stored_checksum} expected={expected_checksum}"
                )

        entry = db.scalars(
            select(Entry).where(
                Entry.org_id == SEED_ORG_ID,
                Entry.site_id == site.id,
                Entry.content_type_id == content_type.id,
                Entry.entry_key == SEED_ENTRY_KEY,
                Entry.archived_at.is_(None),
            )
        ).first()
        if entry is None:
            entry = Entry(
                id=uuid.uuid4(),
                org_id=SEED_ORG_ID,
                site_id=site.id,
                content_type_id=content_type.id,
                entry_key=SEED_ENTRY_KEY,
            )
            db.add(entry)
            db.flush()

        head = db.scalars(
            select(Revision)
            .where(Revision.org_id == SEED_ORG_ID, Revision.entry_id == entry.id)
            .order_by(Revision.number.desc())
            .limit(1)
        ).first()
        if head is None:
            checksum = payload_checksum(DEFAULT_PAYLOAD)
            head = Revision(
                id=uuid.uuid4(),
                org_id=SEED_ORG_ID,
                entry_id=entry.id,
                number=1,
                payload=DEFAULT_PAYLOAD,
                payload_checksum=checksum,
                base_revision_id=None,
                created_by=SEED_ACTOR,
            )
            db.add(head)
            db.flush()

        if own_session:
            db.commit()

        return {
            "org_id": SEED_ORG_ID,
            "site_id": str(site.id),
            "content_type_id": str(content_type.id),
            "entry_id": str(entry.id),
            "revision_id": str(head.id),
            "revision_number": str(head.number),
            "schema_checksum": expected_checksum,
        }
    finally:
        if own_session:
            db.close()


def main() -> None:
    get_settings()
    result = seed()
    print("Seed complete:")
    for key, value in result.items():
        print(f"  {key}={value}")


if __name__ == "__main__":
    main()
