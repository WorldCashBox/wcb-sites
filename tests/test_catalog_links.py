from app.models import ContentType, SiteRef
from app.services.sites import SitesService
from tests.conftest import auth_header, make_token
from tests.test_catalog_control import ITEM, W, control, create, send


def catalog(db, org, key, *, active=True):
    _, schema, _ = SitesService(db).list_products("wcb", "worldcashbox")
    site = SiteRef(org_id=org, site_key=key, name=key, active=active)
    db.add(site)
    db.flush()
    db.add(ContentType(org_id=org, site_id=site.id, key="product",
                       schema_version=1, json_schema=schema.json_schema))
    db.commit()
    return "/api/v1/sites/" + key


def card(client, h, site, key):
    return client.get(site + "/products/" + key, headers=h).json()


def link(client, h, site, target, source):
    path = site + "/catalog/control"
    state = client.get(path, headers=h).json()["items"][target["id"]]
    return client.post(path + "/" + target["id"], headers=h, json={
        "action": "link", "revision": state["revision"], "version": state["version"],
        "source": source["id"], "source_revision": source["current_revision"]["id"],
    })


def test_client_catalog_many_sites(client, db_session):
    h = auth_header(make_token(org_id="client", role="manager"))
    a, b, c = [catalog(db_session, "client", key) for key in ("base", "shop", "retail")]
    product = {**ITEM, "name": "Кресло", "id": "chair"}
    product.pop("sbisId")
    create(client, h, a, product)
    master = card(client, h, a, "chair")
    for site in [b, c]:
        create(client, h, site, {**product, "id": "local", "description": site, "price": 42})
        candidates = client.get(site + "/catalog/control/sources?q=chair", headers=h).json()
        assert [x["id"] for x in candidates] == [master["id"]]
        assert link(client, h, site, card(client, h, site, "local"), master).status_code == 200
        assert not client.get(site + "/catalog/control/sources", headers=h).json()
        info = client.get(site + "/catalog/control", headers=h).json()
        assert next(iter(info["items"].values()))["source_card"]["site_key"] == "base"

    info = client.get(a + "/catalog/control", headers=h).json()
    assert sorted(info["items"][master["id"]]["linked_sites"]) == ["retail", "shop"]
    batch = {"backorder": False, "items": [
        {"product_id": "chair", "expected_revision_id": master["current_revision"]["id"]}]}
    assert client.post(a + "/catalog/control/sales", headers=h, json=batch).json()["updated"] == 1
    for site in [b, c]:
        row = card(client, h, site, "local")
        assert not row["website_visible"]
        assert row["current_revision"]["payload"] == {
            **product, "id": "local", "description": site, "sales": {"backorder": False}}
    control(client, h, row["id"], "unlink", c)
    head = card(client, h, a, "chair")["current_revision"]
    update = client.post(a + "/products/chair/revisions", headers=h,
                         json={"base_revision_id": head["id"], "payload": {**head["payload"], "price": 260}})
    assert update.status_code == 200
    assert card(client, h, b, "local")["current_revision"]["payload"]["price"] == 260
    assert card(client, h, c, "local")["current_revision"]["payload"]["price"] == 100
    assert client.post(a + "/products/chair/archive", headers=h,
                       json={"expected_revision_id": update.json()["id"]}).status_code == 200
    assert client.get(b + "/products/local", headers=h).status_code == 404
    assert client.get(c + "/products/local", headers=h).status_code == 200


def test_link_guards_and_import(client, db_session):
    h = auth_header(make_token(role="manager"))
    b, c = [catalog(db_session, "wcb", key) for key in ("second", "third")]
    foreign = catalog(db_session, "client", "third")
    other = auth_header(make_token(org_id="client", role="manager"))
    for site, headers in [(W, h), (b, h), (c, h), (foreign, other)]:
        create(client, headers, site)
    master, target, third = [card(client, h, site, "evotor") for site in (W, b, c)]
    assert link(client, h, b, target, card(client, other, foreign, "evotor")).status_code == 409
    assert link(client, h, W, master, master).status_code == 409
    restricted = auth_header(make_token(role="manager", modules=["products"], token_type="catalog-editor"))
    assert link(client, restricted, W, master, third).status_code == 403
    assert client.get(W + "/catalog/control/sources", headers=restricted).status_code in (401, 403)
    assert link(client, h, b, target, master).status_code == 200
    assert link(client, h, c, third, target).status_code == 409
    assert link(client, h, W, master, third).status_code == 409
    create(client, h, b, {**ITEM, "id": "duplicate"})
    assert link(client, h, b, card(client, h, b, "duplicate"), master).status_code == 409
    assert send(db_session, {**ITEM, "stock": 99})["updated"] == 1
    assert link(client, h, c, third, master).status_code == 409
    assert link(client, h, c, third, card(client, h, W, "evotor")).status_code == 200
    assert send(db_session, {**ITEM, "stock": 44}, False)["updated"] == 1
    for site in (b, c):
        assert card(client, h, site, "evotor")["current_revision"]["payload"]["stock"] == 44


def test_incompatible_storefront_rolls_back_whole_group(client, db_session):
    h = auth_header(make_token(role="manager"))
    b, c = [catalog(db_session, "wcb", key) for key in ("first-shop", "second-shop")]
    create(client, h)
    master = card(client, h, W, "evotor")
    for site in (b, c):
        create(client, h, site)
        assert link(client, h, site, card(client, h, site, "evotor"), master).status_code == 200
    _, schema, _ = SitesService(db_session).list_products("wcb", "second-shop")
    schema.json_schema = {**schema.json_schema, "allOf": [{"properties": {"price": {"maximum": 150}}}]}
    db_session.commit()
    result = client.post(W + "/products/evotor/revisions", headers=h, json={
        "base_revision_id": master["current_revision"]["id"], "payload": {**ITEM, "price": 200}})
    assert result.status_code == 422
    for site in (W, b, c):
        assert card(client, h, site, "evotor")["current_revision"]["payload"]["price"] == 100
