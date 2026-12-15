import pytest

from app.scripts.stage_evobox import restore, stage


CARD = dict(id="one", slug="one", name="One", category="Кассы", image="/1.jpg",
            status="current", fullDescription="Description", highlights=[],
            priceFromRub=120, specifications=[dict(label="A", value="1")])


def test_runtime_wins_and_roundtrips():
    updated = dict(CARD, priceFromRub=0, priceNote="Уточняйте", gallery=["/2.jpg"],
                   subcategory="КСО", status="archive")
    batch = stage([CARD], [updated])
    record, = batch["products"]
    assert restore(record, batch["taxonomy"]) == updated
    record["product"]["price"] = 99
    assert restore(record, batch["taxonomy"]) == dict(updated, priceFromRub=99)


@pytest.mark.parametrize("cards", [[CARD, CARD], [CARD, dict(CARD, slug="two")],
                                   [dict(CARD, specifications=CARD["specifications"] * 2)]])
def test_reject_ambiguous_import(cards):
    with pytest.raises(ValueError):
        stage(cards, [])


def test_bootstrap(db_session, seeded_db):
    import uuid
    from datetime import UTC, datetime
    from app.models import SiteRef
    from app.scripts.import_evobox import bootstrap, prepare
    from app.services.sites import SitesService

    data = prepare([CARD], [])
    with pytest.raises(ValueError, match="Reconcile"):
        bootstrap(db_session, data)
    db_session.add(SiteRef(org_id="wcb", site_key="evobox", name="EVOBOX", active=True,
                           registry_id=uuid.uuid4(), registry_version=1,
                           registry_synced_at=datetime.now(UTC)))
    db_session.flush()
    bootstrap(db_session, data)
    service = SitesService(db_session)
    _, _, entry = service.get_product("wcb", "evobox", "one")
    revision = service.revisions.get_head("wcb", entry.id)
    assert not entry.website_visible
    assert revision.payload["storefront"]["evobox"]["slug"] == "one"
    with pytest.raises(ValueError, match="already configured"):
        bootstrap(db_session, data)
    db_session.rollback()



def test_evobox_delivery(db_session, seeded_db, tmp_path):
    import hashlib
    import hmac
    import json
    import uuid
    from datetime import UTC, datetime

    import httpx

    from app.integrations.release_delivery import ReleaseDeliveryClient, ReleaseDeliveryError
    from app.models import SiteRef
    from app.scripts.import_evobox import bootstrap, prepare
    from app.services.release_worker import ReleaseWorker
    from app.services.sites import SitesService, ServiceError

    db_session.add(SiteRef(org_id="wcb", site_key="evobox", name="EVOBOX", active=True,
                           registry_id=uuid.uuid4(), registry_version=1,
                           registry_synced_at=datetime.now(UTC)))
    db_session.flush()
    card = dict(CARD, image="/images/one.jpg", sourceUrl="", shortDescription="Summary")
    bootstrap(db_session, prepare([card, dict(card, id="two", slug="two")], []))
    service = SitesService(db_session)
    with pytest.raises(ServiceError):
        service.list_releases("wcb", "evobox", stream="blog")
    entry = service.get_product("wcb", "evobox", "one")[-1]
    entry.website_visible = True
    db_session.commit()
    release, _ = service.create_catalog_release(
        org_id="wcb", site_key="evobox", actor_sub="test",
        expected_observed_release_id=None, request_id="test")
    secret = uuid.uuid4().hex
    settings = service.settings.model_copy(update={
        "evobox_catalog_origin": "https://evoboxvl.ru",
        "evobox_catalog_delivery_secret": secret,
    })
    calls = []

    def handler(request):
        calls.append(str(request.url))
        assert request.url.host == "evoboxvl.ru"
        signature = "sha256=" + hmac.new(secret.encode(), request.content, hashlib.sha256).hexdigest()
        assert request.headers["X-WCB-Release-Signature"] == signature
        data = json.loads(request.content)
        assert [x["entry_key"] for x in data["entries"]] == ["catalog:taxonomy", "product:one"]
        (tmp_path / "release.json").write_bytes(request.content)
        return httpx.Response(200, json=dict(release_id=data["release_id"],
            manifest_checksum=data["manifest_checksum"], applied_at="2026-12-15T00:00:00Z", replay=False))

    client = ReleaseDeliveryClient(settings, transport=httpx.MockTransport(handler))
    disabled = settings.model_copy(update={"evobox_catalog_origin": ""})
    with pytest.raises(ReleaseDeliveryError):
        ReleaseWorker(db_session, disabled, client)._delivery_client(release)
    worker = ReleaseWorker(db_session, settings, client)
    assert worker._delivery_client(release)._deployment_url() == "https://evoboxvl.ru/api/cms-catalog-release/deployment"
    assert worker.process_one()
    assert calls == ["https://evoboxvl.ru/api/cms-catalog-release/receive"]
    db_session.refresh(release)
    assert release.status == "succeeded"
