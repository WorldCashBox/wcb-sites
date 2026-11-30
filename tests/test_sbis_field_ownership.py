from app.services.sites import sbis_owned_changes
from tests.conftest import auth_header, make_token


def test_linked_product_keeps_sbis_fields_but_allows_site_content():
    original = {"sbisId": "123", "name": "Товар", "price": 10, "stock": 4, "description": "old"}
    assert sbis_owned_changes(original, {**original, "description": "new"}) == []
    assert sbis_owned_changes(original, {**original, "name": "new", "price": 20}) == ["name", "price"]
    assert sbis_owned_changes(original, {**original, "sbisId": None}) == ["sbisId"]
    assert sbis_owned_changes(original, {**original, "stock": 0}) == ["stock"]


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
    denied = client.post(url, headers=headers, json={"base_revision_id": revision_id, "payload": {**payload, "price": 20}})
    assert denied.status_code == 422, denied.text
    assert denied.json()["error"]["code"] == "sbis_owned_fields"
    allowed = client.post(url, headers=headers, json={"base_revision_id": revision_id, "payload": {**payload, "description": "new"}})
    assert allowed.status_code == 200, allowed.text
