from __future__ import annotations

import copy
from unittest.mock import patch

from sqlalchemy import func, select

from app.models import AuditEvent, Revision
from app.seed import seed
from tests.conftest import VALID_PAYLOAD, auth_header, make_token


def _current_entry(client):
    token = make_token()
    response = client.get(
        "/api/v1/sites/worldcashbox/entries/site-settings",
        headers=auth_header(token),
    )
    assert response.status_code == 200
    return response.json()


def test_schema_rejects_missing_unknown_invalid(client):
    entry = _current_entry(client)
    base_id = entry["current_revision"]["id"]
    token = make_token()
    headers = auth_header(token)

    missing = copy.deepcopy(VALID_PAYLOAD)
    del missing["email"]
    response = client.post(
        "/api/v1/sites/worldcashbox/entries/site-settings/revisions",
        headers=headers,
        json={"base_revision_id": base_id, "payload": missing},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "schema_validation_failed"

    unknown = copy.deepcopy(VALID_PAYLOAD)
    unknown["extra_field"] = "nope"
    response = client.post(
        "/api/v1/sites/worldcashbox/entries/site-settings/revisions",
        headers=headers,
        json={"base_revision_id": base_id, "payload": unknown},
    )
    assert response.status_code == 422

    invalid = copy.deepcopy(VALID_PAYLOAD)
    invalid["phone"]["e164"] = "not-a-phone"
    response = client.post(
        "/api/v1/sites/worldcashbox/entries/site-settings/revisions",
        headers=headers,
        json={"base_revision_id": base_id, "payload": invalid},
    )
    assert response.status_code == 422


def test_new_revision_does_not_mutate_previous(client, db_session, seeded_db):
    entry = _current_entry(client)
    previous = entry["current_revision"]
    previous_payload = copy.deepcopy(previous["payload"])
    token = make_token()

    payload = copy.deepcopy(VALID_PAYLOAD)
    payload["brand_name"] = "WorldCashbox Updated"
    response = client.post(
        "/api/v1/sites/worldcashbox/entries/site-settings/revisions",
        headers=auth_header(token),
        json={"base_revision_id": previous["id"], "payload": payload},
    )
    assert response.status_code == 200
    created = response.json()
    assert created["number"] == previous["number"] + 1
    assert created["id"] != previous["id"]

    db_session.expire_all()
    old = db_session.get(Revision, previous["id"])
    assert old is not None
    assert old.payload == previous_payload
    assert old.payload_checksum == previous["payload_checksum"]


def test_stale_base_revision_returns_409_without_writes(client, db_session):
    entry = _current_entry(client)
    first_id = entry["current_revision"]["id"]
    token = make_token()
    headers = auth_header(token)

    payload = copy.deepcopy(VALID_PAYLOAD)
    payload["brand_name"] = "First Writer"
    first = client.post(
        "/api/v1/sites/worldcashbox/entries/site-settings/revisions",
        headers=headers,
        json={"base_revision_id": first_id, "payload": payload},
    )
    assert first.status_code == 200

    before_revisions = db_session.scalar(select(func.count()).select_from(Revision))
    before_audit = db_session.scalar(select(func.count()).select_from(AuditEvent))

    stale_payload = copy.deepcopy(VALID_PAYLOAD)
    stale_payload["brand_name"] = "Stale Writer"
    conflict = client.post(
        "/api/v1/sites/worldcashbox/entries/site-settings/revisions",
        headers=headers,
        json={"base_revision_id": first_id, "payload": stale_payload},
    )
    assert conflict.status_code == 409
    body = conflict.json()["error"]
    assert body["code"] == "revision_conflict"
    assert body["request_id"]
    assert body["details"]["expected"] == first_id
    assert body["details"]["actual"] == first.json()["id"]

    after_revisions = db_session.scalar(select(func.count()).select_from(Revision))
    after_audit = db_session.scalar(select(func.count()).select_from(AuditEvent))
    assert after_revisions == before_revisions
    assert after_audit == before_audit


def test_revision_and_audit_are_atomic(client, db_session):
    entry = _current_entry(client)
    base_id = entry["current_revision"]["id"]
    token = make_token()

    before_revisions = db_session.scalar(select(func.count()).select_from(Revision))
    before_audit = db_session.scalar(select(func.count()).select_from(AuditEvent))

    payload = copy.deepcopy(VALID_PAYLOAD)
    payload["brand_name"] = "Atomic OK"
    ok = client.post(
        "/api/v1/sites/worldcashbox/entries/site-settings/revisions",
        headers=auth_header(token),
        json={"base_revision_id": base_id, "payload": payload},
    )
    assert ok.status_code == 200
    db_session.expire_all()
    assert db_session.scalar(select(func.count()).select_from(Revision)) == before_revisions + 1
    assert db_session.scalar(select(func.count()).select_from(AuditEvent)) == before_audit + 1

    entry = _current_entry(client)
    base_id = entry["current_revision"]["id"]
    before_revisions = db_session.scalar(select(func.count()).select_from(Revision))
    before_audit = db_session.scalar(select(func.count()).select_from(AuditEvent))

    from app.main import create_app
    from fastapi.testclient import TestClient

    fail_app = create_app()
    with TestClient(fail_app, raise_server_exceptions=False) as fail_client:
        with patch(
            "app.services.sites.AuditRepository.create",
            side_effect=RuntimeError("audit boom"),
        ):
            fail_payload = copy.deepcopy(VALID_PAYLOAD)
            fail_payload["brand_name"] = "Atomic Fail"
            response = fail_client.post(
                "/api/v1/sites/worldcashbox/entries/site-settings/revisions",
                headers=auth_header(token),
                json={"base_revision_id": base_id, "payload": fail_payload},
            )
            assert response.status_code == 500

    db_session.expire_all()
    assert db_session.scalar(select(func.count()).select_from(Revision)) == before_revisions
    assert db_session.scalar(select(func.count()).select_from(AuditEvent)) == before_audit


def test_seed_is_idempotent(db_session):
    from sqlalchemy import text

    from app.models import ContentType, Entry, Revision, SiteRef
    from tests.conftest import TEST_DB_URL
    from tests.db_guard import require_destructive_reset_confirmation

    require_destructive_reset_confirmation(raw_url=TEST_DB_URL, explicit_confirm=True)
    db_session.execute(
        text(
            "TRUNCATE media_upload_sessions, media_variants, media_versions, media_assets, "
            "audit_events, revisions, entries, content_types, site_refs "
            "RESTART IDENTITY CASCADE"
        )
    )
    db_session.commit()

    first = seed(db_session)
    db_session.commit()
    second = seed(db_session)
    db_session.commit()

    assert first["site_id"] == second["site_id"]
    assert first["entry_id"] == second["entry_id"]
    assert first["revision_id"] == second["revision_id"]

    assert db_session.scalar(select(func.count()).select_from(SiteRef)) == 1
    assert db_session.scalar(select(func.count()).select_from(ContentType)) == 6
    assert db_session.scalar(select(func.count()).select_from(Entry)) == 4
    assert db_session.scalar(select(func.count()).select_from(Revision)) == 2


def test_content_types_and_audit_endpoints(client):
    token = make_token()
    headers = auth_header(token)

    types = client.get(
        "/api/v1/sites/worldcashbox/content-types", headers=headers
    )
    assert types.status_code == 200
    assert {(item["key"], item["schema_version"]) for item in types.json()} == {
        ("page.home", 1),
        ("page.home", 2),
        ("promotion", 1),
        ("site_settings", 1),
        ("catalog.taxonomy", 1),
        ("product", 1),
    }

    entry = _current_entry(client)
    payload = copy.deepcopy(VALID_PAYLOAD)
    payload["footer"]["contact_copy"] = "Updated footer"
    created = client.post(
        "/api/v1/sites/worldcashbox/entries/site-settings/revisions",
        headers=headers,
        json={
            "base_revision_id": entry["current_revision"]["id"],
            "payload": payload,
        },
    )
    assert created.status_code == 200

    audit = client.get("/api/v1/sites/worldcashbox/audit", headers=headers)
    assert audit.status_code == 200
    events = audit.json()
    assert len(events) >= 1
    assert events[0]["action"] == "revision.create"
    assert "token" not in str(events[0]).lower()
    assert "payload" not in events[0]["metadata"]
