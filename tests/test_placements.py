from app.checksum import payload_checksum
from app.models import ContentType, Entry, Revision, SiteRef
from app.services.sites import SitesService
from tests.conftest import auth_header, make_token
from tests.test_catalog_control import W, E, ITEM, create, control

URL = W + "/catalog/control/placements"


def test_placements(client, db_session):
    h = auth_header(make_token(role="admin"))
    rev = create(client, h)
    master = client.get(W + "/products/evotor", headers=h).json()
    _, schema, _ = SitesService(db_session).list_products("wcb", "worldcashbox")
    for org, key in [("wcb", "evobox"), ("other", "worldcashbox"), ("wcb", "third")]:
        site = SiteRef(org_id=org, site_key=key, name=key)
        db_session.add(site)
        db_session.flush()
        db_session.add(ContentType(org_id=org, site_id=site.id, key="product",
                                   schema_version=1, json_schema=schema.json_schema))
    db_session.commit()
    create(client, h, E, {**ITEM, "id": "local-code"})
    control(client, h, client.get(E + "/products/local-code", headers=h).json()["id"],
            "link", E, source=master["id"], source_revision=rev["id"])
    create(client, h, "/api/v1/sites/third")
    assert client.get(URL, headers=auth_header(make_token(org_id="other", role="admin"))).json() == {
        "total": 0, "items": [], "can_edit": True}
    assert client.get(URL, headers=h, params={"limit": 101}).status_code == 422
    result = client.get(URL, headers=h, params={"limit": 1}).json()
    assert result["total"] == 2 and len(result["items"]) == 1
    assert client.get(URL + "?offset=2", headers=h).json() == {"total": 2, "items": [], "can_edit": True}
    assert not client.get(URL, headers=auth_header(make_token(role="viewer"))).json()["can_edit"]
    group, = client.get(URL + "?q=LOCAL-code&target=worldcashbox", headers=h).json()["items"]
    assert group["id"] == master["id"]
    assert [card["site_key"] for card in group["cards"]] == ["worldcashbox", "evobox"]
    card = group["cards"][1]
    body = {"items": [dict(product_id=card["product_id"], expected_revision_id=card["revision"],
                           expected_website_visible=False, website_visible=True)]}
    assert client.post(E + "/products/visibility", headers=h, json=body).status_code == 200
    assert client.post(E + "/products/visibility", headers=h, json=body).status_code == 409
    assert client.get(URL + "?target=evobox&state=selected", headers=h).json()["total"] == 1
    assert client.get(URL + "?target=worldcashbox&state=selected", headers=h).json()["total"] == 0


def test_thousand_products(client, db_session):
    h = auth_header(make_token(role="manager"))
    site, schema, _ = SitesService(db_session).list_products("wcb", "worldcashbox")
    for i in range(1000):
        code = f"unit-{i:04d}"
        payload = {**ITEM, "id": code, "name": f"Касса {i:04d}", "sbisId": str(i)}
        entry = Entry(org_id="wcb", site_id=site.id, content_type_id=schema.id,
                      entry_key="product:" + code, website_visible=False)
        db_session.add(Revision(org_id="wcb", entry=entry, number=1, payload=payload,
                                payload_checksum=payload_checksum(payload), created_by="test"))
    db_session.commit()
    last = client.get(URL + "?offset=950", headers=h).json()
    assert last["total"] == 1000 and len(last["items"]) == 50
    assert last["items"][0]["name"] == "Касса 0950"
    assert client.get(URL, params={"q": "касса 0999"}, headers=h).json()["total"] == 1
    changes = [dict(product_id=c["product_id"], expected_revision_id=c["revision"],
                    expected_website_visible=False, website_visible=True)
               for item in last["items"] for c in item["cards"]]
    response = client.post(W + "/products/visibility", headers=h, json={"items": changes})
    assert response.json()["updated"] == 50
    assert client.get(URL + "?state=hidden", headers=h).json()["total"] == 950
