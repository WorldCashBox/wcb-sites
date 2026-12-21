from app.models import ContentType, SiteRef
from app.services.sites import SitesService
from tests.conftest import auth_header, make_token

W = "/api/v1/sites/worldcashbox"
E = "/api/v1/sites/evobox"
ITEM = dict(id="evotor", name="Эвотор 7", price=100, stock=10, sbisId="1",
            category="equipment", description="text", features=[], gallery=[])


def create(client, headers, site=W, item=ITEM):
    response = client.post(site+"/products", headers=headers, json={"base_revision_id": None, "payload": item})
    assert response.status_code == 200, response.text
    return response.json()


def control(client, headers, entry, action, site=W, **kwargs):
    url = site + "/catalog/control"
    state = client.get(url, headers=headers).json()["items"][entry]
    response = client.post(url+"/"+entry, headers=headers,
                           json=dict(action=action, version=state["version"], revision=state["revision"], **kwargs))
    assert response.status_code == 200, response.text
    return state


def send(db, item, bulk=True):
    svc = SitesService(db)
    method = svc.bulk_upsert_products if bulk else svc.sbis_sync_products
    return method(org_id="wcb", site_key="worldcashbox", actor_sub="sbis", items=[item], request_id="t")


def test_archive_restore_purge_and_exclusion(client, db_session):
    h = auth_header(make_token(role="admin"))
    rev = create(client, h)
    for action in ("restore", "purge"):
        r = client.post(W+"/products/evotor/archive", headers=h, json={"expected_revision_id": rev["id"]})
        assert r.status_code == 200, r.text
        assert send(db_session, {**ITEM, "id": "renamed"})["skipped"][0]["reason"] == "archived"
        control(client, h, r.json()["id"], action)
    assert send(db_session, ITEM)["created"] == 0
    assert client.get(W+"/catalog/control", headers=h).json()["items"] == {}


def test_both_imports_and_review(client, db_session):
    h = auth_header(make_token(role="admin"))
    rev = create(client, h)
    incoming = {**ITEM, "name": "new", "price": 55, "stock": 11, "description": "bad"}
    assert send(db_session, incoming)["updated"] == 1
    url = W+"/products/evotor"
    row = client.get(url, headers=h).json()
    assert row["current_revision"]["payload"] == {**ITEM, "stock": 11}
    control(client, h, row["id"], "mode", mode="off")
    assert send(db_session, ITEM, False)["updated"] == 0
    control(client, h, row["id"], "mode", mode="review")
    assert send(db_session, incoming, False)["updated"] == 0
    state = control(client, h, row["id"], "accept", field="price")
    assert state["pending"] == {"name": "new", "price": 55}
    stale = client.post(W+"/catalog/control/"+row["id"], headers=h,
                        json=dict(action="reject", version=state["version"], revision=state["revision"], field="name"))
    assert stale.status_code == 409
    control(client, h, row["id"], "reject", field="name")
    send(db_session, incoming)
    assert not client.get(W+"/catalog/control", headers=h).json()["items"][row["id"]]["pending"]
    assert client.get(url, headers=h).json()["current_revision"]["payload"]["price"] == 55
    assert send(db_session, {**ITEM, "_expected_revision_id": None})["skipped"]
    assert rev["id"] != row["current_revision"]["id"]


def test_link_preserves_local_content(client, db_session):
    h = auth_header(make_token(role="admin"))
    src = create(client, h)
    master = client.get(W+"/products/evotor", headers=h).json()
    svc = SitesService(db_session)
    _, schema, _ = svc.list_products("wcb", "worldcashbox")
    site = SiteRef(org_id="wcb", site_key="evobox", name="EvoBox")
    db_session.add(site)
    db_session.flush()
    db_session.add(ContentType(org_id="wcb", site_id=site.id, key="product",
                                schema_version=1, json_schema=schema.json_schema))
    db_session.commit()
    item = {**ITEM, "id": "evo", "price": 90, "description": "local"}
    create(client, h, E, item)
    url = E+"/products/evo"
    target = client.get(url, headers=h).json()
    control(client, h, target["id"], "link", E, source=master["id"], source_revision=src["id"])
    revised = client.post(W+"/products/evotor/revisions", headers=h,
                          json=dict(base_revision_id=src["id"], payload={**ITEM, "price": 220}))
    assert revised.status_code == 200, revised.text
    current = client.get(url, headers=h).json()["current_revision"]
    assert current["payload"] == {**item, "price": 220}
    denied = client.post(url+"/revisions", headers=h, json=dict(base_revision_id=current["id"], payload=item))
    assert denied.status_code == 409
    batch = {"backorder": False, "items": [{"product_id": "evotor", "expected_revision_id": revised.json()["id"]}]}
    assert client.post(W+"/catalog/control/sales", headers=h, json=batch).json()["updated"] == 1
    assert client.get(url, headers=h).json()["current_revision"]["payload"]["sales"] == {"backorder": False}
    revised = client.get(W+"/products/evotor", headers=h).json()["current_revision"]
    client.post(W+"/products/evotor/archive", headers=h, json={"expected_revision_id": revised["id"]})
    assert client.get(url, headers=h).status_code == 404

def test_defaults_and_explicit_exceptions(client, db_session):
    h = auth_header(make_token(role="admin"))
    create(client, h)
    url = W + "/catalog/control/defaults"
    body = dict(expected="stock", mode="off")
    assert client.post(url, headers=h, json=body).status_code == 200
    assert client.post(url, headers=h, json=body).status_code == 409
    assert send(db_session, {**ITEM, "stock": 99})["updated"] == 0
    assert send(db_session, {**ITEM, "id": "other"})["created"] == 0
    row = client.get(W+"/products/evotor", headers=h).json()
    control(client, h, row["id"], "mode", mode="stock")
    assert send(db_session, {**ITEM, "stock": 99})["updated"] == 1
    control(client, h, row["id"], "inherit")
    assert send(db_session, ITEM)["updated"] == 0


def test_prepare_transfer_atomic(client, db_session):
    h = auth_header(make_token(role="admin"))
    create(client, h)
    create(client, h, W, {**ITEM, "id": "second", "sbisId": "2"})
    url = W + "/catalog/control"
    state = client.get(url, headers=h).json()["items"]
    items = [dict(entry_id=k, version=v["version"], revision=v["revision"])
             for k, v in sorted(state.items()) if v["key"] in ("product:evotor", "product:second")]
    assert len(items) == 2
    path = url + "/prepare-transfer"
    assert client.post(path, headers=auth_header(make_token(role="manager")), json=dict(items=items)).status_code == 403
    assert client.post(path, headers=h, json=dict(items=[items[0], items[1] | {"version": "old"}])).status_code == 409
    assert client.get(url, headers=h).json()["items"] == state
    assert client.post(path, headers=h, json=dict(items=items)).json() == {"prepared": 2}
    after = client.get(url, headers=h).json()["items"]
    for item in items:
        assert after[item["entry_id"]]["mode"] == "off"
        assert after[item["entry_id"]]["revision"] == item["revision"]
    assert client.post(path, headers=h, json=dict(items=items)).status_code == 409
    assert send(db_session, {**ITEM, "stock": 99})["updated"] == 0


def test_sales_atomic_and_import_safe(client, db_session):
    h = auth_header(make_token(role="admin"))
    policy = dict(leadTime="3–5 дней", showQuantity=True)
    a = create(client, h, W, {**ITEM, "sales": policy})
    b = create(client, h, W, {**ITEM, "id": "second", "sbisId": "2"})
    url = W + "/catalog/control/sales"
    batch = {"backorder": False, "items": [
        {"product_id": "evotor", "expected_revision_id": a["id"]},
        {"product_id": "second", "expected_revision_id": a["id"]}]}
    assert client.post(url, headers=h, json=batch).status_code == 409
    batch["items"][1]["expected_revision_id"] = b["id"]
    assert client.post(url, headers=h, json=batch).json()["updated"] == 2
    send(db_session, {**ITEM, "stock": 0, "sales": {"backorder": True}})
    row = client.get(W+"/products/evotor", headers=h).json()["current_revision"]
    assert row["payload"]["sales"] == {**policy, "backorder": False}
    assert row["payload"]["stock"] == 0
