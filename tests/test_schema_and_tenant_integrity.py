from __future__ import annotations

import copy
import uuid

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from app.checksum import schema_contract_checksum
from app.models import AuditEvent, ContentType, Entry, Revision, SiteRef
from app.seed import DEFAULT_PAYLOAD, SchemaVersionConflictError, UI_SCHEMA, seed
from app.security import load_site_settings_schema
from tests.conftest import TEST_DB_URL
from tests.db_guard import require_destructive_reset_confirmation


def _truncate(db_session):
    require_destructive_reset_confirmation(raw_url=TEST_DB_URL, explicit_confirm=True)
    db_session.execute(
        text(
            "TRUNCATE media_upload_sessions, media_variants, media_versions, media_assets, "
            "delivery_attempts, observed_deployments, outbox_events, release_items, releases, "
            "audit_events, revisions, entries, content_types, site_refs "
            "RESTART IDENTITY CASCADE"
        )
    )
    db_session.commit()


def test_identical_seed_is_idempotent_without_schema_rewrite(db_session):
    _truncate(db_session)
    first = seed(db_session)
    db_session.commit()

    ct = db_session.get(ContentType, uuid.UUID(first["content_type_id"]))
    assert ct is not None
    before_schema = copy.deepcopy(ct.json_schema)
    before_ui = copy.deepcopy(ct.ui_schema)
    before_checksum = schema_contract_checksum(before_schema, before_ui)

    head = db_session.get(Revision, uuid.UUID(first["revision_id"]))
    assert head is not None
    before_payload = copy.deepcopy(head.payload)

    second = seed(db_session)
    db_session.commit()
    db_session.refresh(ct)
    db_session.refresh(head)

    assert second["revision_id"] == first["revision_id"]
    assert ct.json_schema == before_schema
    assert ct.ui_schema == before_ui
    assert schema_contract_checksum(ct.json_schema, ct.ui_schema) == before_checksum
    assert head.payload == before_payload
    count = db_session.scalar(
        select(func.count())
        .select_from(Revision)
        .where(Revision.entry_id == head.entry_id)
    )
    assert count == 1


def test_changed_schema_for_existing_version_fails(db_session):
    _truncate(db_session)
    first = seed(db_session)
    db_session.commit()

    ct = db_session.get(ContentType, uuid.UUID(first["content_type_id"]))
    assert ct is not None
    mutated = copy.deepcopy(ct.json_schema)
    mutated["properties"]["brand_name"]["maxLength"] = 999
    ct.json_schema = mutated
    db_session.commit()

    head_id = first["revision_id"]
    with pytest.raises(SchemaVersionConflictError, match="schema_version=2"):
        seed(db_session)
    db_session.rollback()

    head = db_session.get(Revision, uuid.UUID(head_id))
    assert head is not None
    assert head.payload == DEFAULT_PAYLOAD


def test_cross_tenant_content_type_fk_rejected(db_session, seeded_db):
    other_site = SiteRef(
        id=uuid.uuid4(),
        org_id="other-org",
        site_key="other",
        name="Other",
        origins={},
        active=True,
    )
    db_session.add(other_site)
    db_session.flush()

    bad = ContentType(
        id=uuid.uuid4(),
        org_id="wcb",
        site_id=other_site.id,
        key="site_settings",
        schema_version=9,
        json_schema=load_site_settings_schema(),
        ui_schema=UI_SCHEMA,
        active=True,
    )
    db_session.add(bad)
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_cross_tenant_entry_fk_rejected(db_session, seeded_db):
    site = db_session.get(SiteRef, uuid.UUID(seeded_db["site_id"]))
    assert site is not None

    foreign_type = ContentType(
        id=uuid.uuid4(),
        org_id="other-org",
        site_id=site.id,
        key="x",
        schema_version=1,
        json_schema={},
        ui_schema={},
        active=True,
    )
    db_session.add(foreign_type)
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()

    other_site = SiteRef(
        id=uuid.uuid4(),
        org_id="other-org",
        site_key="other2",
        name="Other2",
        origins={},
        active=True,
    )
    db_session.add(other_site)
    db_session.flush()
    other_type = ContentType(
        id=uuid.uuid4(),
        org_id="other-org",
        site_id=other_site.id,
        key="site_settings",
        schema_version=1,
        json_schema=load_site_settings_schema(),
        ui_schema=UI_SCHEMA,
        active=True,
    )
    db_session.add(other_type)
    db_session.flush()

    bad_entry = Entry(
        id=uuid.uuid4(),
        org_id="wcb",
        site_id=other_site.id,
        content_type_id=other_type.id,
        entry_key="site:global",
    )
    db_session.add(bad_entry)
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_cross_tenant_revision_fk_rejected(db_session, seeded_db):
    entry = db_session.get(Entry, uuid.UUID(seeded_db["entry_id"]))
    assert entry is not None
    bad = Revision(
        id=uuid.uuid4(),
        org_id="other-org",
        entry_id=entry.id,
        number=99,
        payload=DEFAULT_PAYLOAD,
        payload_checksum="sha256:x",
        base_revision_id=None,
        created_by="x",
    )
    db_session.add(bad)
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_cross_tenant_audit_fk_rejected(db_session, seeded_db):
    site = db_session.get(SiteRef, uuid.UUID(seeded_db["site_id"]))
    assert site is not None
    bad = AuditEvent(
        id=uuid.uuid4(),
        org_id="other-org",
        site_id=site.id,
        actor_sub="x",
        action="x",
        entity_type="x",
        entity_id="x",
        result="success",
        request_id="r",
        metadata_json={},
    )
    db_session.add(bad)
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_cross_tenant_base_revision_fk_rejected(db_session, seeded_db):
    from app.checksum import payload_checksum

    wcb_entry = db_session.get(Entry, uuid.UUID(seeded_db["entry_id"]))
    wcb_head = db_session.get(Revision, uuid.UUID(seeded_db["revision_id"]))
    assert wcb_entry is not None and wcb_head is not None

    other_site = SiteRef(
        id=uuid.uuid4(),
        org_id="other-org",
        site_key="other-base",
        name="Other Base",
        origins={},
        active=True,
    )
    db_session.add(other_site)
    db_session.flush()
    other_type = ContentType(
        id=uuid.uuid4(),
        org_id="other-org",
        site_id=other_site.id,
        key="site_settings",
        schema_version=1,
        json_schema=load_site_settings_schema(),
        ui_schema=UI_SCHEMA,
        active=True,
    )
    db_session.add(other_type)
    db_session.flush()
    other_entry = Entry(
        id=uuid.uuid4(),
        org_id="other-org",
        site_id=other_site.id,
        content_type_id=other_type.id,
        entry_key="site:global",
    )
    db_session.add(other_entry)
    db_session.flush()
    other_rev = Revision(
        id=uuid.uuid4(),
        org_id="other-org",
        entry_id=other_entry.id,
        number=1,
        payload=DEFAULT_PAYLOAD,
        payload_checksum=payload_checksum(DEFAULT_PAYLOAD),
        base_revision_id=None,
        created_by="seed",
    )
    db_session.add(other_rev)
    db_session.flush()

    # Same org_id as child but base points at another tenant's revision id.
    bad = Revision(
        id=uuid.uuid4(),
        org_id="other-org",
        entry_id=other_entry.id,
        number=2,
        payload=DEFAULT_PAYLOAD,
        payload_checksum=payload_checksum(DEFAULT_PAYLOAD),
        base_revision_id=wcb_head.id,
        created_by="attacker",
    )
    db_session.add(bad)
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_audit_site_delete_is_restricted_not_set_null(db_session, seeded_db):
    from app.services.sites import SitesService

    site = db_session.get(SiteRef, uuid.UUID(seeded_db["site_id"]))
    assert site is not None
    service = SitesService(db_session)
    payload = dict(DEFAULT_PAYLOAD)
    payload["brand_name"] = "Audit Restrict"
    service.create_site_settings_revision(
        org_id="wcb",
        site_key="worldcashbox",
        actor_sub="user-1",
        base_revision_id=uuid.UUID(seeded_db["revision_id"]),
        payload=payload,
        request_id="audit-restrict",
    )
    db_session.expire_all()
    site = db_session.get(SiteRef, uuid.UUID(seeded_db["site_id"]))
    assert site is not None
    db_session.delete(site)
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_cors_wildcard_fails_fast():
    from app import config as config_module

    config_module.get_settings.cache_clear()
    with pytest.raises(RuntimeError, match="CORS_ORIGINS"):
        config_module.Settings(
            cors_origins="*",
            office_jwt_secret="x",
            office_jwt_issuer="http://localhost",
        ).validate_runtime_safety()
    config_module.get_settings.cache_clear()


@pytest.mark.parametrize(
    "office_url",
    [
        "http://office.example.com",
        "https://localhost",
        "https://user:password@office.example.com",
        "https://office.example.com/base",
        "https://office.example.com?tenant=wcb",
        "https://office.example.com:bad",
    ],
)
def test_production_office_url_fails_closed(office_url):
    from app import config as config_module

    with pytest.raises(RuntimeError, match="OFFICE_URL"):
        config_module.Settings(
            app_env="production",
            office_url=office_url,
        ).validate_runtime_safety()


def test_production_office_url_accepts_https_origin():
    from app import config as config_module

    config_module.Settings(
        app_env="production",
        office_url="https://office.worldcashbox.ru/",
    ).validate_runtime_safety()
