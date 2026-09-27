from __future__ import annotations

import copy
import uuid

from app.config import get_settings
from app.deps import preview_delivery_client, settings_dep
from app.integrations.preview_delivery import PreviewDeliveryError
from app.models import MediaAsset, MediaVariant, MediaVersion
from app.seed import PAGE_HOME_DEFAULT_PAYLOAD
from tests.conftest import auth_header, make_token


class FakeDelivery:
    fail = False
    seen: list[dict]

    def __init__(self) -> None:
        self.seen = []

    def renderer_build(self) -> str:
        return "a" * 40

    def deliver(self, snapshot: dict) -> bool:
        self.seen.append(snapshot)
        if self.fail:
            raise PreviewDeliveryError("preview_delivery_unknown", "timeout")
        return False


def _ready_media(db_session, seeded_db):
    site_id = uuid.UUID(seeded_db["site_id"])
    asset = MediaAsset(
        org_id="wcb", site_id=site_id, title="Ready image", created_by="test"
    )
    db_session.add(asset)
    db_session.flush()
    version = MediaVersion(
        org_id="wcb", site_id=site_id, asset_id=asset.id, sha256="a" * 64,
        byte_size=100, media_type="image/png", width=100, height=50,
        original_key=f"originals/{asset.id}", created_by="test",
    )
    db_session.add(version)
    db_session.flush()
    variant = MediaVariant(
        org_id="wcb", site_id=site_id, version_id=version.id, name="lg",
        sha256="b" * 64, byte_size=80, media_type="image/webp",
        width=100, height=50, object_key=f"variants/{version.id}/lg.webp",
    )
    db_session.add(variant)
    db_session.commit()
    return {
        "asset_id": str(asset.id), "version_id": str(version.id),
        "variant": "lg", "alt": "Кассовое оборудование",
        "object_key": variant.object_key,
    }


def _create_home_v2_revision(client, db_session, seeded_db):
    media = _ready_media(db_session, seeded_db)
    payload = copy.deepcopy(PAGE_HOME_DEFAULT_PAYLOAD)
    payload["hero"]["media"] = {
        "left": media,
        "right": {**media, "alt": "POS-система"},
    }
    created = client.post(
        "/api/v1/sites/worldcashbox/entries/home-v2/revisions",
        headers=auth_header(make_token(role="manager")),
        json={"base_revision_id": None, "payload": payload},
    )
    assert created.status_code == 200, created.text
    return created.json()["id"], media


def test_preview_requires_editor_and_returns_signed_fragment_url(
    client, db_session, seeded_db,
):
    fake = FakeDelivery()
    settings = get_settings().model_copy(update={
        "preview_delivery_secret": "test-preview-delivery-secret-32-bytes-minimum",
        "media_public_base_url": "https://media.test",
    })
    client.app.dependency_overrides[preview_delivery_client] = lambda: fake
    client.app.dependency_overrides[settings_dep] = lambda: settings
    try:
        revision_id, media = _create_home_v2_revision(client, db_session, seeded_db)
        path = "/api/v1/sites/worldcashbox/previews"
        assert client.post(path, json={"revision_id": revision_id}).status_code == 401
        assert client.post(path, headers=auth_header(make_token(modules=["crm"])),
                           json={"revision_id": revision_id}).status_code == 403
        assert client.post(path, headers=auth_header(make_token(org_id="other")),
                           json={"revision_id": revision_id}).status_code == 404
        assert client.post(path, headers=auth_header(make_token(role="manager")),
                           json={"revision_id": str(uuid.uuid4())}).status_code == 404

        created = client.post(path, headers=auth_header(make_token(role="manager")),
                              json={"revision_id": revision_id})
        assert created.status_code == 200
        result = created.json()
        assert result["delivery_status"] == "delivered"
        assert result["preview_url"].startswith(
            f"https://worldcashbox.ru/cms-preview/{result['id']}#"
        )
        assert len(fake.seen) == 1
        assert fake.seen[0]["revision_id"] == revision_id
        assert fake.seen[0]["renderer_contract"] == "worldcashbox@2"
        assert fake.seen[0]["payload"]["hero"]["media"]["left"]["src"] == (
            f"https://media.test/{media['object_key']}"
        )
        assert fake.seen[0]["payload"]["hero"]["media"]["right"]["alt"] == "POS-система"
        retry = client.post(f"{path}/{result['id']}/deliver",
                            headers=auth_header(make_token(role="manager")))
        assert retry.status_code == 200
        assert fake.seen[0] == fake.seen[1]
    finally:
        client.app.dependency_overrides.clear()


def test_delivery_timeout_is_not_reported_as_success(client, db_session, seeded_db):
    fake = FakeDelivery()
    fake.fail = True
    settings = get_settings().model_copy(update={
        "preview_delivery_secret": "test-preview-delivery-secret-32-bytes-minimum",
        "media_public_base_url": "https://media.test",
    })
    client.app.dependency_overrides[preview_delivery_client] = lambda: fake
    client.app.dependency_overrides[settings_dep] = lambda: settings
    try:
        revision_id, _ = _create_home_v2_revision(client, db_session, seeded_db)
        response = client.post("/api/v1/sites/worldcashbox/previews",
                               headers=auth_header(make_token(role="manager")),
                               json={"revision_id": revision_id})
        assert response.status_code == 202
        assert response.json()["delivery_status"] == "unknown"
        assert response.json()["preview_url"] is None
        assert response.json()["id"]
    finally:
        client.app.dependency_overrides.clear()


def test_article_preview_delivers_blog_contract(client):
    from tests.test_blog_stream import SAMPLE_ARTICLE

    fake = FakeDelivery()
    settings = get_settings().model_copy(update={
        "preview_delivery_secret": "test-preview-delivery-secret-32-bytes-minimum",
    })
    client.app.dependency_overrides[preview_delivery_client] = lambda: fake
    client.app.dependency_overrides[settings_dep] = lambda: settings
    headers = auth_header(make_token(role="manager"))
    site_key = "worldcashbox"
    try:
        upsert = client.post(
            f"/api/v1/sites/{site_key}/articles/upsert",
            headers=headers,
            json={"article": SAMPLE_ARTICLE},
        )
        assert upsert.status_code == 200, upsert.text
        revision_id = upsert.json()["revision_id"]
        slug = SAMPLE_ARTICLE["slug"]

        path = f"/api/v1/sites/{site_key}/articles/{slug}/previews"
        created = client.post(
            path,
            headers=headers,
            json={"revision_id": revision_id},
        )
        assert created.status_code == 200, created.text
        result = created.json()
        assert result["delivery_status"] == "delivered"
        assert result["preview_url"].startswith(
            f"https://worldcashbox.ru/cms-preview/{result['id']}#"
        )
        assert len(fake.seen) == 1
        snapshot = fake.seen[0]
        assert snapshot["renderer_contract"] == "worldcashbox-blog@1"
        assert snapshot["route"] == f"/blog/{slug}"
        assert snapshot["payload"]["article"]["slug"] == slug
        assert snapshot["payload"]["article"]["title"] == SAMPLE_ARTICLE["title"]

        retry = client.post(
            f"/api/v1/sites/{site_key}/previews/{result['id']}/deliver",
            headers=headers,
        )
        assert retry.status_code == 200
        assert fake.seen[0] == fake.seen[1]
    finally:
        client.app.dependency_overrides.clear()
