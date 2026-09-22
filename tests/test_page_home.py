from __future__ import annotations

import copy
import uuid

from sqlalchemy import func, select

from app.models import AuditEvent, ContentType, Revision
from app.seed import PAGE_HOME_DEFAULT_PAYLOAD
from tests.conftest import auth_header, make_token


HOME_ENTRY = "/api/v1/sites/worldcashbox/entries/home"
HOME_REVISIONS = f"{HOME_ENTRY}/revisions"


def _home(client):
    response = client.get(HOME_ENTRY, headers=auth_header(make_token()))
    assert response.status_code == 200
    return response.json()


def test_page_home_seed_is_fixed_and_idempotent(db_session):
    from app.seed import seed

    first = seed(db_session)
    db_session.commit()
    second = seed(db_session)
    db_session.commit()

    assert first["page_home_entry_id"] == second["page_home_entry_id"]
    assert first["page_home_revision_id"] == second["page_home_revision_id"]
    assert db_session.get(Revision, uuid.UUID(first["page_home_revision_id"])).payload == PAGE_HOME_DEFAULT_PAYLOAD
    content_type = db_session.scalar(
        select(ContentType).where(ContentType.id == uuid.UUID(first["content_type_id"]))
    )
    home_type = db_session.scalar(
        select(ContentType).where(
            ContentType.key == "page.home", ContentType.schema_version == 1
        )
    )
    assert content_type is not None and home_type is not None
    assert home_type.json_schema["x-wcb-renderer-contract"] == "worldcashbox@1"
    assert home_type.ui_schema["renderer_contract"] == "worldcashbox@1"


def test_page_home_requires_sites_sso_and_is_tenant_scoped(client, db_session):
    assert client.get(HOME_ENTRY).status_code == 401
    assert client.get(HOME_ENTRY, headers=auth_header(make_token(modules=["site"]))).status_code == 403
    assert client.get(HOME_ENTRY, headers=auth_header(make_token(org_id="other-org"))).status_code == 404

    before = db_session.scalar(select(func.count()).select_from(Revision))
    response = client.post(HOME_REVISIONS, headers=auth_header(make_token(org_id="other-org")), json={
        "base_revision_id": uuid.uuid4().hex, "payload": PAGE_HOME_DEFAULT_PAYLOAD,
    })
    assert response.status_code == 404
    assert db_session.scalar(select(func.count()).select_from(Revision)) == before


def test_page_home_schema_rejects_unknown_and_locked_benefit_shape_and_keys(client):
    entry = _home(client)
    payload = copy.deepcopy(PAGE_HOME_DEFAULT_PAYLOAD)
    payload["hero"]["benefits"] = payload["hero"]["benefits"][:2]
    response = client.post(HOME_REVISIONS, headers=auth_header(make_token(role="manager")), json={
        "base_revision_id": entry["current_revision"]["id"], "payload": payload,
    })
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "schema_validation_failed"

    payload = copy.deepcopy(PAGE_HOME_DEFAULT_PAYLOAD)
    payload["hero"]["benefits"][0]["key"] = "renamed"
    response = client.post(HOME_REVISIONS, headers=auth_header(make_token(role="manager")), json={
        "base_revision_id": entry["current_revision"]["id"], "payload": payload,
    })
    assert response.status_code == 422

    payload = copy.deepcopy(PAGE_HOME_DEFAULT_PAYLOAD)
    payload["hero"]["benefits"][0], payload["hero"]["benefits"][1] = (
        payload["hero"]["benefits"][1], payload["hero"]["benefits"][0]
    )
    response = client.post(HOME_REVISIONS, headers=auth_header(make_token(role="manager")), json={
        "base_revision_id": entry["current_revision"]["id"], "payload": payload,
    })
    assert response.status_code == 422

    payload = copy.deepcopy(PAGE_HOME_DEFAULT_PAYLOAD)
    payload["hero"]["primary_cta_target"] = "https://attacker.example"
    response = client.post(HOME_REVISIONS, headers=auth_header(make_token(role="manager")), json={
        "base_revision_id": entry["current_revision"]["id"], "payload": payload,
    })
    assert response.status_code == 422


def test_page_home_revision_is_immutable_audited_and_conflicts(client, db_session):
    entry = _home(client)
    old = entry["current_revision"]
    payload = copy.deepcopy(PAGE_HOME_DEFAULT_PAYLOAD)
    payload["hero"]["title_line_1"] = "Новая первая строка"
    headers = auth_header(make_token(sub="editor-a", role="manager"))
    created = client.post(HOME_REVISIONS, headers=headers, json={
        "base_revision_id": old["id"], "payload": payload,
    })
    assert created.status_code == 200
    assert created.json()["number"] == old["number"] + 1

    db_session.expire_all()
    previous = db_session.get(Revision, uuid.UUID(old["id"]))
    assert previous is not None
    assert previous.payload == PAGE_HOME_DEFAULT_PAYLOAD
    audit = db_session.scalar(select(AuditEvent).where(AuditEvent.entity_id == created.json()["id"]))
    assert audit is not None and audit.action == "revision.create" and audit.actor_sub == "editor-a"

    before_revisions = db_session.scalar(select(func.count()).select_from(Revision))
    before_audit = db_session.scalar(select(func.count()).select_from(AuditEvent))
    conflict = client.post(HOME_REVISIONS, headers=auth_header(make_token(sub="editor-b", role="manager")), json={
        "base_revision_id": old["id"], "payload": PAGE_HOME_DEFAULT_PAYLOAD,
    })
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "revision_conflict"
    assert db_session.scalar(select(func.count()).select_from(Revision)) == before_revisions
    assert db_session.scalar(select(func.count()).select_from(AuditEvent)) == before_audit

    # A conflicted editor can fetch the newer immutable server base without a write.
    latest = _home(client)
    assert latest["current_revision"]["id"] == created.json()["id"]
    assert latest["current_revision"]["payload"] == payload
    assert db_session.scalar(select(func.count()).select_from(Revision)) == before_revisions
