"""Idempotent schema and baseline seed for worldcashbox content.

Registered schema versions are immutable: a changed manifest requires a new
schema_version and migration, not an in-place overwrite.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select

from app.checksum import payload_checksum, schema_contract_checksum
from app.config import get_settings
from app.db import SessionLocal
from app.models import ContentType, Entry, Revision, SiteRef
from app.security import (
    load_article_schema,
    load_catalog_taxonomy_schema,
    load_page_home_schema,
    load_product_schema,
    load_promotion_schema,
    load_site_settings_schema,
)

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

PAGE_HOME_UI_SCHEMA = {
    "route": "/",
    "renderer_contract": "worldcashbox@1",
    "order": [
        "hero.eyebrow", "hero.title_line_1", "hero.title_line_2", "hero.lead",
        "hero.supporting_line", "hero.primary_cta_label", "hero.secondary_cta_label",
        "hero.benefits.equipment_selection.text",
        "hero.benefits.one_stop_solution.text",
        "hero.benefits.turnkey_integration.text",
    ],
    "widgets": {
        "hero.eyebrow": "text", "hero.title_line_1": "text",
        "hero.title_line_2": "text", "hero.lead": "textarea",
        "hero.supporting_line": "textarea", "hero.primary_cta_label": "text",
        "hero.secondary_cta_label": "text",
        "hero.benefits.equipment_selection.text": "text",
        "hero.benefits.one_stop_solution.text": "text",
        "hero.benefits.turnkey_integration.text": "text",
    },
    "read_only": {
        "hero.primary_cta_action": "openAssistant(true)",
        "hero.secondary_cta_target": "/catalog",
        "hero.media": "fixed-in-renderer",
        "hero.benefits_order": "locked",
    },
}

PAGE_HOME_V2_UI_SCHEMA = {
    **PAGE_HOME_UI_SCHEMA,
    "renderer_contract": "worldcashbox@2",
    "order": [*PAGE_HOME_UI_SCHEMA["order"], "hero.media.left", "hero.media.right"],
    "widgets": {
        **PAGE_HOME_UI_SCHEMA["widgets"],
        "hero.media.left": "media",
        "hero.media.right": "media",
    },
    "read_only": {
        "hero.primary_cta_action": "openAssistant(true)",
        "hero.secondary_cta_target": "/catalog",
        "hero.benefits_order": "locked",
    },
}

PROMOTION_UI_SCHEMA = {
    "renderer_contract": "worldcashbox@2",
    "order": [
        "id", "title", "description", "date", "validUntil", "badge", "image",
        "productName", "order", "media",
    ],
    "widgets": {
        "id": "integer", "title": "text", "description": "textarea",
        "date": "datetime", "validUntil": "datetime", "badge": "text",
        "image": "text", "productName": "text", "order": "integer",
        "media": "media",
    },
    "read_only": {"id": True},
}

CATALOG_TAXONOMY_UI_SCHEMA = {
    "renderer_contract": "worldcashbox-catalog@1",
    "order": ["categories"],
    "widgets": {"categories": "taxonomy_editor"},
}

PRODUCT_UI_SCHEMA = {
    "renderer_contract": "worldcashbox-catalog@1",
    "order": [
        "id", "name", "category", "subcategory", "price", "description",
        "features", "specifications", "gallery", "sbisId", "stock", "inStock",
    ],
    "widgets": {
        "id": "text", "name": "text", "category": "text", "subcategory": "text",
        "price": "number", "description": "textarea", "features": "string_list",
        "specifications": "key_value", "gallery": "media_gallery",
        "sbisId": "text", "stock": "number", "inStock": "boolean",
    },
    "read_only": {"id": True},
}

ARTICLE_UI_SCHEMA = {
    "renderer_contract": "worldcashbox-blog@1",
    "order": [
        "slug", "title", "description", "publishedAt", "updatedAt",
        "keywords", "coverImage", "sections", "faq",
    ],
    "widgets": {
        "slug": "text",
        "title": "text",
        "description": "textarea",
        "publishedAt": "date",
        "updatedAt": "date",
        "keywords": "string_list",
        "coverImage": "text",
        "sections": "article_sections",
        "faq": "faq_list",
    },
    "read_only": {"slug": True},
}

PAGE_HOME_DEFAULT_PAYLOAD = {
    "hero": {
        "eyebrow": "Инновационные решения для бизнеса",
        "title_line_1": "Кассовое оборудование",
        "title_line_2": "и POS-системы",
        "lead": "Продажа и настройка во Владивостоке — от подбора до интеграции под ключ",
        "supporting_line": "Индивидуальный подход • Полная интеграция • Техническая поддержка",
        "primary_cta_label": "Получить консультацию",
        "secondary_cta_label": "Смотреть каталог",
        "benefits": [
            {"key": "equipment_selection", "text": "Индивидуальный подбор оборудования"},
            {"key": "one_stop_solution", "text": "Решаем все в режиме одного окна"},
            {"key": "turnkey_integration", "text": "Настройка и интеграция под ключ"},
        ],
    }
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

        content_type, entry, head, expected_checksum = _seed_content(
            db, site, key="site_settings", schema_version=1, entry_key=SEED_ENTRY_KEY,
            schema=load_site_settings_schema(), ui_schema=UI_SCHEMA,
            default_payload=DEFAULT_PAYLOAD,
        )
        _, home_entry, home_head, home_checksum = _seed_content(
            db, site, key="page.home", schema_version=1, entry_key="route:/",
            schema=load_page_home_schema(1), ui_schema=PAGE_HOME_UI_SCHEMA,
            default_payload=PAGE_HOME_DEFAULT_PAYLOAD,
        )
        home_v2_type, home_v2_checksum = _register_content_type(
            db, site, key="page.home", schema_version=2,
            schema=load_page_home_schema(2), ui_schema=PAGE_HOME_V2_UI_SCHEMA,
        )
        home_v2_entry = db.scalars(select(Entry).where(
            Entry.org_id == SEED_ORG_ID, Entry.site_id == site.id,
            Entry.content_type_id == home_v2_type.id, Entry.entry_key == "route:/",
            Entry.archived_at.is_(None),
        )).first()
        if home_v2_entry is None:
            home_v2_entry = Entry(
                id=uuid.uuid4(), org_id=SEED_ORG_ID, site_id=site.id,
                content_type_id=home_v2_type.id, entry_key="route:/",
            )
            db.add(home_v2_entry)
            db.flush()
        promotion_type, promotion_checksum = _register_content_type(
            db, site, key="promotion", schema_version=1,
            schema=load_promotion_schema(), ui_schema=PROMOTION_UI_SCHEMA,
        )
        taxonomy_type, taxonomy_checksum = _register_content_type(
            db, site, key="catalog.taxonomy", schema_version=1,
            schema=load_catalog_taxonomy_schema(), ui_schema=CATALOG_TAXONOMY_UI_SCHEMA,
        )
        taxonomy_entry = db.scalars(select(Entry).where(
            Entry.org_id == SEED_ORG_ID, Entry.site_id == site.id,
            Entry.content_type_id == taxonomy_type.id, Entry.entry_key == "catalog:taxonomy",
            Entry.archived_at.is_(None),
        )).first()
        if taxonomy_entry is None:
            taxonomy_entry = Entry(
                id=uuid.uuid4(), org_id=SEED_ORG_ID, site_id=site.id,
                content_type_id=taxonomy_type.id, entry_key="catalog:taxonomy",
            )
            db.add(taxonomy_entry)
            db.flush()
        product_type, product_checksum = _register_content_type(
            db, site, key="product", schema_version=1,
            schema=load_product_schema(), ui_schema=PRODUCT_UI_SCHEMA,
        )
        article_type, article_checksum = _register_content_type(
            db, site, key="article", schema_version=1,
            schema=load_article_schema(), ui_schema=ARTICLE_UI_SCHEMA,
        )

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
            "page_home_entry_id": str(home_entry.id),
            "page_home_revision_id": str(home_head.id),
            "page_home_schema_checksum": home_checksum,
            "page_home_v2_content_type_id": str(home_v2_type.id),
            "page_home_v2_entry_id": str(home_v2_entry.id),
            "page_home_v2_schema_checksum": home_v2_checksum,
            "promotion_content_type_id": str(promotion_type.id),
            "promotion_schema_checksum": promotion_checksum,
            "catalog_taxonomy_content_type_id": str(taxonomy_type.id),
            "catalog_taxonomy_entry_id": str(taxonomy_entry.id),
            "catalog_taxonomy_schema_checksum": taxonomy_checksum,
            "product_content_type_id": str(product_type.id),
            "product_schema_checksum": product_checksum,
            "article_content_type_id": str(article_type.id),
            "article_schema_checksum": article_checksum,
        }
    finally:
        if own_session:
            db.close()


def _seed_content(db, site, *, key, schema_version, entry_key, schema, ui_schema, default_payload):
    content_type, expected_checksum = _register_content_type(
        db, site, key=key, schema_version=schema_version,
        schema=schema, ui_schema=ui_schema,
    )
    entry = db.scalars(select(Entry).where(
        Entry.org_id == SEED_ORG_ID, Entry.site_id == site.id,
        Entry.content_type_id == content_type.id, Entry.entry_key == entry_key,
        Entry.archived_at.is_(None),
    )).first()
    if entry is None:
        entry = Entry(id=uuid.uuid4(), org_id=SEED_ORG_ID, site_id=site.id,
            content_type_id=content_type.id, entry_key=entry_key)
        db.add(entry)
        db.flush()
    head = db.scalars(select(Revision).where(
        Revision.org_id == SEED_ORG_ID, Revision.entry_id == entry.id
    ).order_by(Revision.number.desc()).limit(1)).first()
    if head is None:
        head = Revision(id=uuid.uuid4(), org_id=SEED_ORG_ID, entry_id=entry.id,
            number=1, payload=default_payload, payload_checksum=payload_checksum(default_payload),
            base_revision_id=None, created_by=SEED_ACTOR)
        db.add(head)
        db.flush()
    return content_type, entry, head, expected_checksum


def _register_content_type(db, site, *, key, schema_version, schema, ui_schema):
    expected_checksum = schema_contract_checksum(schema, ui_schema)
    content_type = db.scalars(select(ContentType).where(
        ContentType.org_id == SEED_ORG_ID, ContentType.site_id == site.id,
        ContentType.key == key, ContentType.schema_version == schema_version,
    )).first()
    if content_type is None:
        content_type = ContentType(
            id=uuid.uuid4(), org_id=SEED_ORG_ID, site_id=site.id,
            key=key, schema_version=schema_version, json_schema=schema,
            ui_schema=ui_schema, active=True,
        )
        db.add(content_type)
        db.flush()
    else:
        stored_checksum = schema_contract_checksum(
            content_type.json_schema, content_type.ui_schema
        )
        if stored_checksum != expected_checksum:
            raise SchemaVersionConflictError(
                f"Registered {key}@{schema_version} schema/ui_schema differs from manifest. "
                "Do not overwrite an existing schema_version; introduce a new schema_version "
                "(schema_version=2 for a v1 contract). "
                f"stored={stored_checksum} expected={expected_checksum}"
            )
    return content_type, expected_checksum


def main() -> None:
    get_settings()
    result = seed()
    print("Seed complete:")
    for key, value in result.items():
        print(f"  {key}={value}")


if __name__ == "__main__":
    main()
