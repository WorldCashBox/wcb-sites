from __future__ import annotations

from datetime import timedelta

from tests.conftest import VALID_PAYLOAD, auth_header, make_token


def test_live_always_ok(client):
    response = client.get("/health/live")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_ready_ok_when_configured(client):
    response = client.get("/health/ready")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ready"
    assert body["checks"]["database"] is True
    assert body["checks"]["auth_config"] is True


def test_ready_false_without_auth_config(prepared_database, monkeypatch):
    from app import config as config_module
    from app.main import create_app

    monkeypatch.setenv("OFFICE_JWT_SECRET", "")
    config_module.get_settings.cache_clear()
    app = create_app()
    from fastapi.testclient import TestClient

    with TestClient(app) as client:
        response = client.get("/health/ready")
        assert response.status_code == 503
        assert response.json()["checks"]["auth_config"] is False

    monkeypatch.setenv("OFFICE_JWT_SECRET", "test-sites-secret")
    config_module.get_settings.cache_clear()


def test_expired_jwt_denied(client):
    token = make_token(exp_delta=timedelta(minutes=-5))
    response = client.get("/api/v1/sites", headers=auth_header(token))
    assert response.status_code == 401


def test_wrong_signature_denied(client):
    token = make_token(secret="wrong-secret")
    response = client.get("/api/v1/sites", headers=auth_header(token))
    assert response.status_code == 401


def test_wrong_issuer_denied(client):
    token = make_token(issuer="https://evil.example")
    response = client.get("/api/v1/sites", headers=auth_header(token))
    assert response.status_code == 401


def test_wrong_audience_denied(client):
    token = make_token(aud=["office"])
    response = client.get("/api/v1/sites", headers=auth_header(token))
    assert response.status_code == 401


def test_wrong_token_type_denied(client):
    token = make_token(token_type="refresh")
    response = client.get("/api/v1/sites", headers=auth_header(token))
    assert response.status_code == 401


def test_empty_sub_denied(client):
    token = make_token(sub="   ")
    response = client.get("/api/v1/sites", headers=auth_header(token))
    assert response.status_code == 401


def test_empty_org_id_denied(client):
    token = make_token(org_id="")
    response = client.get("/api/v1/sites", headers=auth_header(token))
    assert response.status_code == 401


def test_missing_modules_denied(client):
    token = make_token(include_modules=False)
    response = client.get("/api/v1/sites", headers=auth_header(token))
    assert response.status_code == 403


def test_empty_modules_denied(client):
    token = make_token(modules=[])
    response = client.get("/api/v1/sites", headers=auth_header(token))
    assert response.status_code == 403


def test_missing_sites_module_denied(client):
    token = make_token(modules=["site", "content"])
    response = client.get("/api/v1/sites", headers=auth_header(token))
    assert response.status_code == 403


def test_list_sites_ok(client):
    token = make_token()
    response = client.get("/api/v1/sites", headers=auth_header(token))
    assert response.status_code == 200
    body = response.json()
    assert len(body) == 1
    assert body[0]["site_key"] == "worldcashbox"


def test_tenant_isolation_read_and_write(client, seeded_db, db_session):
    import uuid

    from app.models import AuditEvent, Revision
    from sqlalchemy import func, select

    foreign_token = make_token(org_id="other-org", sub="user-b")
    headers = auth_header(foreign_token)

    # Tenant B cannot list tenant A sites.
    response = client.get("/api/v1/sites", headers=headers)
    assert response.status_code == 200
    assert response.json() == []

    # Even with known UUID paths scoped by site_key, org mismatch yields not found.
    response = client.get(
        "/api/v1/sites/worldcashbox/entries/site-settings", headers=headers
    )
    assert response.status_code == 404

    before_revisions = db_session.scalar(select(func.count()).select_from(Revision))
    before_audit = db_session.scalar(select(func.count()).select_from(AuditEvent))

    response = client.post(
        "/api/v1/sites/worldcashbox/entries/site-settings/revisions",
        headers=headers,
        json={
            "base_revision_id": seeded_db["revision_id"],
            "payload": VALID_PAYLOAD,
        },
    )
    assert response.status_code == 404

    after_revisions = db_session.scalar(select(func.count()).select_from(Revision))
    after_audit = db_session.scalar(select(func.count()).select_from(AuditEvent))
    assert after_revisions == before_revisions
    assert after_audit == before_audit

    # Lookup only by UUID is not exposed; repository helpers still require org_id.
    from app.repositories import EntryRepository, SiteRepository

    site_repo = SiteRepository(db_session)
    assert site_repo.get_by_id("other-org", uuid.UUID(seeded_db["site_id"])) is None
    entry_repo = EntryRepository(db_session)
    assert entry_repo.get_by_id("other-org", uuid.UUID(seeded_db["entry_id"])) is None
