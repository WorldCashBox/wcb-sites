"""Hub integration status endpoint (connection + last machine sync)."""

from __future__ import annotations

from tests.conftest import auth_header, make_token
from tests.test_blog_stream import SAMPLE_ARTICLE


def test_hub_integration_not_configured_without_secret(client):
    headers = auth_header(make_token())
    response = client.get(
        "/api/v1/sites/worldcashbox/integrations/hub",
        headers=headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "not_configured"
    assert body["site_key"] == "worldcashbox"
    assert body["hub_url"] == "https://hub.worldcashbox.ru"
    assert body["deep_link"] == "https://hub.worldcashbox.ru/posts"
    assert body["last_success_at"] is None


def test_hub_integration_connected_and_last_success(client, monkeypatch):
    secret = "b" * 32
    monkeypatch.setenv("ARTICLE_SYNC_SECRET", secret)
    monkeypatch.setenv("ARTICLE_SYNC_ORG_ID", "wcb")
    monkeypatch.setenv("ARTICLE_SYNC_SITE_KEY", "worldcashbox")
    monkeypatch.setenv("HUB_PUBLIC_URL", "https://hub.example.test/")
    from app.config import get_settings

    get_settings.cache_clear()

    headers = auth_header(make_token())
    before = client.get(
        "/api/v1/sites/worldcashbox/integrations/hub",
        headers=headers,
    )
    assert before.status_code == 200, before.text
    body_before = before.json()
    assert body_before["status"] == "connected"
    assert body_before["hub_url"] == "https://hub.example.test"
    assert body_before["deep_link"] == "https://hub.example.test/posts"
    assert body_before["last_success_at"] is None

    upsert = client.post(
        "/api/v1/sites/worldcashbox/articles/upsert",
        headers={"Authorization": f"Bearer {secret}"},
        json={"article": SAMPLE_ARTICLE},
    )
    assert upsert.status_code == 200, upsert.text

    after = client.get(
        "/api/v1/sites/worldcashbox/integrations/hub",
        headers=headers,
    )
    assert after.status_code == 200, after.text
    body_after = after.json()
    assert body_after["status"] == "connected"
    assert body_after["last_success_at"] is not None


def test_hub_integration_not_configured_when_site_mismatch(client, monkeypatch):
    monkeypatch.setenv("ARTICLE_SYNC_SECRET", "c" * 32)
    monkeypatch.setenv("ARTICLE_SYNC_ORG_ID", "wcb")
    monkeypatch.setenv("ARTICLE_SYNC_SITE_KEY", "other-site")
    from app.config import get_settings

    get_settings.cache_clear()

    headers = auth_header(make_token())
    response = client.get(
        "/api/v1/sites/worldcashbox/integrations/hub",
        headers=headers,
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "not_configured"
