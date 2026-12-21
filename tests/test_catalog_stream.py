"""Slice 07 catalog stream isolation and product API smoke tests."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import jwt

from app.models import RELEASE_STREAM_CATALOG, RELEASE_STREAM_CONTENT
from app.security import load_catalog_taxonomy_schema, load_product_schema, validate_payload
from tests.conftest import JWT_ISSUER, JWT_SECRET, auth_header, make_token


def _taxonomy(client, headers, payload, *, base_revision_id=None, product_changes=None):
    return client.post(
        "/api/v1/sites/worldcashbox/catalog/taxonomy/revisions",
        headers=headers,
        json={
            "base_revision_id": base_revision_id,
            "payload": payload,
            "product_changes": product_changes or [],
        },
    )


def _product(client, headers, product_id, category, subcategory=None):
    payload = {
        "id": product_id,
        "name": product_id,
        "category": category,
        "description": "description",
        "features": [],
        "gallery": [],
    }
    if subcategory:
        payload["subcategory"] = subcategory
    return client.post(
        "/api/v1/sites/worldcashbox/products",
        headers=headers,
        json={"base_revision_id": None, "payload": payload},
    )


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


def test_taxonomy_summary_contains_only_fields_needed_for_category_changes(client):
    headers = auth_header(make_token(role="admin"))
    created = _product(client, headers, "summary-sku", "equipment", "pos")
    assert created.status_code == 200, created.text
    response = client.get('/api/v1/sites/worldcashbox/products/taxonomy-summary', headers=headers)
    assert response.status_code == 200, response.text
    product = next(item for item in response.json() if item['entry_key'] == 'product:summary-sku')
    assert product['current_revision']['id'] == created.json()['id']
    assert product['current_revision']['payload'] == {
        'id': 'summary-sku', 'name': 'summary-sku', 'category': 'equipment', 'subcategory': 'pos'
    }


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


def test_taxonomy_delete_reassigns_products_before_release(client):
    headers = auth_header(make_token(role="admin"))
    initial = {
        "categories": [
            {
                "id": "obsolete",
                "name": "Устаревшая",
                "icon": "x",
                "order": 0,
                "subcategories": [
                    {"id": "old_pos", "name": "Кассы", "order": 0},
                    {"id": "old_software", "name": "ПО", "order": 1},
                ],
            },
            {
                "id": "current",
                "name": "Актуальная",
                "icon": "x",
                "order": 1,
                "subcategories": [
                    {"id": "pos", "name": "Кассы", "order": 0},
                    {"id": "software", "name": "ПО", "order": 1},
                ],
            },
        ]
    }
    tax = _taxonomy(client, headers, initial)
    assert tax.status_code == 200, tax.text
    first = _product(client, headers, "sku-reassign-1", "obsolete", "old_pos")
    second = _product(client, headers, "sku-reassign-2", "obsolete", "old_software")
    assert first.status_code == second.status_code == 200

    updated = {
        "categories": [initial["categories"][1]],
    }
    changes = [
        {
            "product_id": "sku-reassign-1",
            "expected_revision_id": first.json()["id"],
            "action": "reassign",
            "category": "current",
            "subcategory": "pos",
        },
        {
            "product_id": "sku-reassign-2",
            "expected_revision_id": second.json()["id"],
            "action": "reassign",
            "category": "current",
            "subcategory": "software",
        },
    ]
    saved = _taxonomy(
        client,
        headers,
        updated,
        base_revision_id=tax.json()["id"],
        product_changes=changes,
    )
    assert saved.status_code == 200, saved.text

    products = client.get(
        "/api/v1/sites/worldcashbox/products", headers=headers
    ).json()
    by_id = {item["current_revision"]["payload"]["id"]: item for item in products}
    assert by_id["sku-reassign-1"]["current_revision"]["payload"]["category"] == "current"
    assert by_id["sku-reassign-1"]["current_revision"]["payload"]["subcategory"] == "pos"
    assert by_id["sku-reassign-2"]["current_revision"]["payload"]["subcategory"] == "software"

    release = client.post(
        "/api/v1/sites/worldcashbox/catalog/releases",
        headers=headers,
        json={"expected_observed_release_id": None},
    )
    assert release.status_code == 200, release.text


def test_taxonomy_delete_can_archive_affected_products(client):
    admin = auth_header(make_token(role="admin"))
    taxonomy = {
        "categories": [
            {
                "id": "obsolete",
                "name": "Устаревшая",
                "icon": "x",
                "order": 0,
                "subcategories": [],
            },
            {
                "id": "current",
                "name": "Актуальная",
                "icon": "x",
                "order": 1,
                "subcategories": [],
            },
        ]
    }
    tax = _taxonomy(client, admin, taxonomy)
    assert tax.status_code == 200, tax.text
    obsolete = _product(client, admin, "sku-archive", "obsolete")
    current = _product(client, admin, "sku-keep", "current")
    assert obsolete.status_code == current.status_code == 200

    manager = auth_header(make_token(role="manager"))
    saved = _taxonomy(
        client,
        manager,
        {"categories": [taxonomy["categories"][1]]},
        base_revision_id=tax.json()["id"],
        product_changes=[
            {
                "product_id": "sku-archive",
                "expected_revision_id": obsolete.json()["id"],
                "action": "archive",
            }
        ],
    )
    assert saved.status_code == 200, saved.text

    products = client.get(
        "/api/v1/sites/worldcashbox/products", headers=admin
    ).json()
    assert [item["current_revision"]["payload"]["id"] for item in products] == [
        "sku-keep"
    ]
    release = client.post(
        "/api/v1/sites/worldcashbox/catalog/releases",
        headers=admin,
        json={"expected_observed_release_id": None},
    )
    assert release.status_code == 200, release.text


def test_taxonomy_migration_requires_action_for_every_affected_product(client):
    headers = auth_header(make_token(role="admin"))
    initial = {
        "categories": [
            {
                "id": "obsolete",
                "name": "Устаревшая",
                "icon": "x",
                "order": 0,
                "subcategories": [],
            },
            {
                "id": "current",
                "name": "Актуальная",
                "icon": "x",
                "order": 1,
                "subcategories": [],
            },
        ]
    }
    tax = _taxonomy(client, headers, initial)
    assert tax.status_code == 200, tax.text
    first = _product(client, headers, "sku-partial-1", "obsolete")
    second = _product(client, headers, "sku-partial-2", "obsolete")
    assert first.status_code == second.status_code == 200

    updated_payload = {**first.json()["payload"], "name": "Updated after load"}
    concurrent_update = client.post(
        "/api/v1/sites/worldcashbox/products/sku-partial-1/revisions",
        headers=headers,
        json={
            "base_revision_id": first.json()["id"],
            "payload": updated_payload,
        },
    )
    assert concurrent_update.status_code == 200, concurrent_update.text

    conflict = _taxonomy(
        client,
        headers,
        {"categories": [initial["categories"][1]]},
        base_revision_id=tax.json()["id"],
        product_changes=[
            {
                "product_id": "sku-partial-1",
                "expected_revision_id": first.json()["id"],
                "action": "reassign",
                "category": "current",
            }
        ],
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "revision_conflict"

    failed = _taxonomy(
        client,
        headers,
        {"categories": [initial["categories"][1]]},
        base_revision_id=tax.json()["id"],
        product_changes=[
            {
                "product_id": "sku-partial-1",
                "expected_revision_id": concurrent_update.json()["id"],
                "action": "reassign",
                "category": "current",
            }
        ],
    )
    assert failed.status_code == 422
    assert failed.json()["error"]["code"] == "catalog_taxonomy_mismatch"
    assert failed.json()["error"]["details"]["count"] == 1
    assert failed.json()["error"]["details"]["products"][0]["product_id"] == "sku-partial-2"

    current_taxonomy = client.get(
        "/api/v1/sites/worldcashbox/catalog/taxonomy", headers=headers
    ).json()
    assert current_taxonomy["current_revision"]["id"] == tax.json()["id"]
    current_products = client.get(
        "/api/v1/sites/worldcashbox/products", headers=headers
    ).json()
    by_id = {item["current_revision"]["payload"]["id"]: item for item in current_products}
    assert by_id["sku-partial-1"]["current_revision"]["payload"]["category"] == "obsolete"
    assert by_id["sku-partial-1"]["current_revision"]["id"] == concurrent_update.json()["id"]
    assert by_id["sku-partial-1"]["current_revision"]["payload"]["name"] == "Updated after load"


def test_sbis_sync_payload_shape_unit():
    """Ensure sync request model loads."""
    from app.schemas import SbisSyncRequest

    req = SbisSyncRequest(items=[{"id": "sku-1", "price": 10}])
    assert req.items[0]["id"] == "sku-1"


def test_office_directory_is_scoped_and_includes_hidden_products(client):
    assert _product(client, auth_header(make_token()), "office-directory-sku", "equipment").status_code == 200
    url = "/api/v1/sites/worldcashbox/catalog/office-directory"
    now = datetime.now(timezone.utc)
    claims = {
        "iss": JWT_ISSUER, "aud": "wcb-sites-catalog-directory", "sub": "office-product-directory",
        "org_id": "wcb", "site_key": "worldcashbox", "type": "catalog-directory",
        "iat": now, "exp": now + timedelta(minutes=1),
    }

    def machine(**overrides):
        token = jwt.encode({**claims, **overrides}, JWT_SECRET, algorithm="HS256")
        return {"Authorization": f"Bearer {token}"}

    assert client.get(url).status_code == 401
    assert client.get(url, headers=auth_header(make_token())).status_code == 401
    assert client.get(url, headers=machine(org_id="other")).status_code == 403
    assert client.get(url, headers=machine(site_key="elsewhere")).status_code == 403
    assert client.get(url, headers=machine(exp=now - timedelta(seconds=1))).status_code == 401
    response = client.get(url, headers=machine())
    assert response.status_code == 200, response.text
    rows = response.json()
    row = next(item for item in rows if item["entry_key"] == "product:office-directory-sku")
    assert row["current_revision"]["payload"] == {"name": "office-directory-sku"}
    assert row["image_url"] is None
    assert client.get("/api/v1/sites", headers=machine()).status_code == 401


def test_office_editor_token_is_limited_to_catalog_operations(client):
    path = "/api/v1/sites/worldcashbox"
    headers = auth_header(make_token(role="manager", modules=["products"], token_type="catalog-editor"))
    assert client.get(path + "/products", headers=headers).status_code == 200
    assert client.get(path + "/catalog/taxonomy", headers=headers).status_code == 200
    assert _product(client, headers, "office-test", "onlainkassy").status_code == 200

    for suffix in ("/products/visibility", "/catalog/releases", "/media/uploads"):
        assert client.post(path + suffix, headers=headers, json={}).status_code == 401
    assert client.get("/api/v1/sites/other/products", headers=headers).status_code == 401

    reader = auth_header(make_token(role="viewer", modules=["products"], token_type="catalog-editor"))
    assert client.get(path + "/products", headers=reader).status_code == 200
    assert _product(client, reader, "office-test-2", "onlainkassy").status_code == 403
    foreign = auth_header(make_token(org_id="other", modules=["products"], token_type="catalog-editor"))
    assert client.get(path + "/products", headers=foreign).status_code == 403


def test_manual_product_order(client):
    headers = auth_header(make_token(role="admin"))
    base = "/api/v1/sites/worldcashbox"
    tax = {"categories": [{"id": "pos", "name": "POS", "icon": "x",
                           "order": 0, "subcategories": []}]}
    assert _taxonomy(client, headers, tax).status_code == 200
    for key in ("a", "b", "c"):
        assert _product(client, headers, key, "pos").status_code == 200
    products = base + "/products"
    rows = client.get(products, headers=headers).json()
    items = [{"product_id": row["current_revision"]["payload"]["id"],
              "expected_revision_id": row["current_revision"]["id"],
              "expected_website_visible": False, "website_visible": True}
             for row in rows[:2]]
    assert client.post(products + "/visibility", headers=headers,
                       json={"items": items}).status_code == 200
    a, b, hidden = [row["id"] for row in rows]

    def reorder(ids):
        return client.post(products + "/order", headers=headers,
                           json={"expected_ids": [a, b], "ordered_ids": ids})

    assert reorder([a, a]).status_code == 422
    assert reorder([a, hidden]).status_code == 422
    assert reorder([b, a]).status_code == 200
    assert reorder([a, b]).status_code == 409
    assert [row["id"] for row in client.get(products, headers=headers).json()] == [b, a, hidden]
    current = client.get(base + "/catalog/taxonomy", headers=headers).json()["current_revision"]
    tax["showcase"] = {"home": ["a"], "categories": {"pos": ["b"]}}
    saved = _taxonomy(client, headers, tax, base_revision_id=current["id"])
    assert saved.status_code == 200, saved.text
    assert saved.json()["payload"] == tax
    assert _taxonomy(client, headers, tax, base_revision_id=current["id"]).status_code == 409
    tax["showcase"]["home"] = ["a", "a"]
    assert _taxonomy(client, headers, tax, base_revision_id=saved.json()["id"]).status_code == 422
    summary = client.get(products + "/taxonomy-summary", headers=headers).json()
    assert [row["id"] for row in summary] == [b, a, hidden]
    for visible in (False, True):
        change = {**items[1], "expected_website_visible": not visible, "website_visible": visible}
        assert client.post(products + "/visibility", headers=headers,
                           json={"items": [change]}).status_code == 200
    release = client.post(base + "/catalog/releases", headers=headers,
                          json={"expected_observed_release_id": None})
    assert release.status_code == 200, release.text
    assert [item["entry_key"] for item in release.json()["items"]] == [
        "catalog:taxonomy", "product:b", "product:a",
    ]
