import pytest
from sqlalchemy import event

from app.services.sites import ServiceError, SitesService, sbis_owned_changes
from tests.conftest import auth_header, make_token


def test_linked_product_keeps_sbis_fields_but_allows_site_content():
    original = {"sbisId": "123", "name": "Товар", "price": 10, "stock": 4, "description": "old"}
    assert sbis_owned_changes(original, {**original, "description": "new"}) == []
    assert sbis_owned_changes(original, {**original, "name": "new", "price": 20}) == []
    assert sbis_owned_changes(original, {**original, "sbisId": None}) == ["sbisId"]
    assert sbis_owned_changes(original, {**original, "stock": 0}) == []


def test_manual_product_remains_editable():
    original = {"name": "Товар", "price": 10}
    assert sbis_owned_changes(original, {"name": "Другое", "price": 20}) == []


def test_product_revision_enforces_sbis_ownership(client):
    headers = auth_header(make_token(role="admin"))
    payload = {"id": "linked", "name": "Товар", "category": "equipment", "description": "old", "features": [], "gallery": [], "price": 10, "sbisId": "123"}
    base = "/api/v1/sites/worldcashbox/products"
    created = client.post(base, headers=headers, json={"base_revision_id": None, "payload": payload})
    assert created.status_code == 200, created.text
    revision_id = created.json()["id"]
    url = f"{base}/linked/revisions"
    denied = client.post(url, headers=headers, json={"base_revision_id": revision_id, "payload": {**payload, "sbisId": "456"}})
    assert denied.status_code == 422, denied.text
    assert denied.json()["error"]["code"] == "sbis_owned_fields"
    allowed = client.post(url, headers=headers, json={"base_revision_id": revision_id, "payload": {**payload, "description": "new", "name": "CMS", "price": 20}})
    assert allowed.status_code == 200, allowed.text


def test_bulk_import_rejects_stale_product_snapshot(client, db_session):
    headers = auth_header(make_token(role="admin"))
    payload = {"id": "race", "name": "Товар", "category": "equipment", "description": "old", "features": [], "gallery": [], "price": 10, "sbisId": "123"}
    base = "/api/v1/sites/worldcashbox/products"
    created = client.post(base, headers=headers, json={"base_revision_id": None, "payload": payload})
    assert created.status_code == 200, created.text
    revision_id = created.json()["id"]
    edited = client.post(f"{base}/race/revisions", headers=headers, json={"base_revision_id": revision_id, "payload": {**payload, "description": "new", "name": "CMS", "price": 20}})
    assert edited.status_code == 200, edited.text
    with pytest.raises(ServiceError) as error:
        SitesService(db_session).bulk_upsert_products(org_id="wcb", site_key="worldcashbox", actor_sub="sbis", items=[{**payload, "price": 20, "_expected_revision_id": revision_id}], request_id="test")
    assert error.value.code == "revision_conflict"
    current = client.get(f"{base}/race", headers=headers)
    assert current.json()["current_revision"]["payload"]["description"] == "new"


def test_product_list_loads_heads_in_one_query(client, db_session):
    headers = auth_header(make_token(role="admin"))
    base = "/api/v1/sites/worldcashbox/products"
    for product_id in ("first", "second", "third"):
        payload = {"id": product_id, "name": product_id, "category": "equipment", "description": "d", "features": [], "gallery": []}
        response = client.post(base, headers=headers, json={"base_revision_id": None, "payload": payload})
        assert response.status_code == 200, response.text
    statements = []
    engine = db_session.get_bind()
    def record(_conn, _cursor, statement, _parameters, _context, _executemany):
        if "revisions" in statement.lower() and statement.lstrip().lower().startswith("select"):
            statements.append(statement)
    event.listen(engine, "before_cursor_execute", record)
    try:
        response = client.get(base, headers=headers)
    finally:
        event.remove(engine, "before_cursor_execute", record)
    assert response.status_code == 200, response.text
    assert {item["current_revision"]["payload"]["id"] for item in response.json()} >= {"first", "second", "third"}
    assert len(statements) == 1
