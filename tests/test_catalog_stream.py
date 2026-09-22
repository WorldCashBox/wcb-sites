"""Slice 07 catalog stream isolation and product API smoke tests."""

from __future__ import annotations

from app.models import RELEASE_STREAM_CATALOG, RELEASE_STREAM_CONTENT
from app.security import load_catalog_taxonomy_schema, load_product_schema, validate_payload
from tests.conftest import auth_header, make_token


def test_catalog_taxonomy_schema_accepts_minimal_tree():
    schema = load_catalog_taxonomy_schema()
    payload = {
        "categories": [
            {
                "id": "equipment",
                "name": "Оборудование",
                "icon": "x",
                "order": 0,
                "subcategories": [{"id": "pos", "name": "POS", "order": 0}],
            }
        ]
    }
    assert validate_payload(schema, payload) == []


def test_product_schema_allows_empty_gallery():
    schema = load_product_schema()
    payload = {
        "id": "sku-1",
        "name": "Касса",
        "category": "equipment",
        "description": "desc",
        "features": ["a"],
        "gallery": [],
    }
    assert validate_payload(schema, payload) == []


def test_product_schema_rejects_bad_id():
    schema = load_product_schema()
    payload = {
        "id": "bad id",
        "name": "Касса",
        "category": "equipment",
        "description": "desc",
        "features": ["a"],
        "gallery": [],
    }
    assert validate_payload(schema, payload)


def test_stream_constants():
    assert RELEASE_STREAM_CONTENT == "content"
    assert RELEASE_STREAM_CATALOG == "catalog"


def test_catalog_release_stream_isolation(client):
    """Catalog desired pin must not overwrite content deployment state."""
    headers = auth_header(make_token(role="admin"))
    site_key = "worldcashbox"
    tax = {
        "categories": [
            {
                "id": "equipment",
                "name": "Оборудование",
                "icon": "x",
                "order": 0,
                "subcategories": [{"id": "pos", "name": "POS", "order": 0}],
            }
        ]
    }
    r = client.post(
        f"/api/v1/sites/{site_key}/catalog/taxonomy/revisions",
        headers=headers,
        json={"base_revision_id": None, "payload": tax},
    )
    assert r.status_code == 200, r.text

    product = {
        "id": "sku-iso-1",
        "name": "Test",
        "category": "equipment",
        "subcategory": "pos",
        "description": "d",
        "features": ["f"],
        "gallery": [],
    }
    r = client.post(
        f"/api/v1/sites/{site_key}/products",
        headers=headers,
        json={"base_revision_id": None, "payload": product},
    )
    assert r.status_code == 200, r.text

    content_dep = client.get(f"/api/v1/sites/{site_key}/deployment", headers=headers)
    assert content_dep.status_code == 200
    content_before = content_dep.json()

    cat = client.post(
        f"/api/v1/sites/{site_key}/catalog/releases",
        headers=headers,
        json={"expected_observed_release_id": None},
    )
    assert cat.status_code == 200, cat.text
    body = cat.json()
    assert body["stream"] == "catalog"
    assert body["items"][0]["content_type"] == "catalog.taxonomy"

    content_after = client.get(
        f"/api/v1/sites/{site_key}/deployment", headers=headers
    ).json()
    assert content_after == content_before

    catalog_dep = client.get(
        f"/api/v1/sites/{site_key}/catalog/deployment", headers=headers
    )
    assert catalog_dep.status_code == 200
    assert catalog_dep.json()["desired"]["id"] == body["id"]


def test_sbis_sync_payload_shape_unit():
    """Ensure sync request model loads."""
    from app.schemas import SbisSyncRequest

    req = SbisSyncRequest(items=[{"id": "sku-1", "price": 10}])
    assert req.items[0]["id"] == "sku-1"
