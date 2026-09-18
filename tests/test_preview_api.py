from __future__ import annotations

import uuid

from app.config import get_settings
from app.deps import preview_delivery_client, settings_dep
from app.integrations.preview_delivery import PreviewDeliveryError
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


def test_preview_requires_editor_and_returns_signed_fragment_url(client):
    fake = FakeDelivery()
    settings = get_settings().model_copy(update={
        "preview_delivery_secret": "test-preview-delivery-secret-32-bytes-minimum",
    })
    client.app.dependency_overrides[preview_delivery_client] = lambda: fake
    client.app.dependency_overrides[settings_dep] = lambda: settings
    try:
        entry = client.get("/api/v1/sites/worldcashbox/entries/home",
                           headers=auth_header(make_token())).json()
        revision_id = entry["current_revision"]["id"]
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
        retry = client.post(f"{path}/{result['id']}/deliver",
                            headers=auth_header(make_token(role="manager")))
        assert retry.status_code == 200
        assert fake.seen[0] == fake.seen[1]
    finally:
        client.app.dependency_overrides.clear()


def test_delivery_timeout_is_not_reported_as_success(client):
    fake = FakeDelivery()
    fake.fail = True
    settings = get_settings().model_copy(update={
        "preview_delivery_secret": "test-preview-delivery-secret-32-bytes-minimum",
    })
    client.app.dependency_overrides[preview_delivery_client] = lambda: fake
    client.app.dependency_overrides[settings_dep] = lambda: settings
    try:
        revision_id = client.get("/api/v1/sites/worldcashbox/entries/home",
                                 headers=auth_header(make_token())).json()["current_revision"]["id"]
        response = client.post("/api/v1/sites/worldcashbox/previews",
                               headers=auth_header(make_token(role="manager")),
                               json={"revision_id": revision_id})
        assert response.status_code == 202
        assert response.json()["delivery_status"] == "unknown"
        assert response.json()["preview_url"] is None
        assert response.json()["id"]
    finally:
        client.app.dependency_overrides.clear()
