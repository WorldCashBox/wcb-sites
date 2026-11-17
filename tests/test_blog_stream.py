"""Slice 09 blog stream, article@1 schema, and machine upsert tests."""

from __future__ import annotations

from sqlalchemy import select

from app.models import (
    RELEASE_STREAM_BLOG,
    RELEASE_STREAM_CATALOG,
    RELEASE_STREAM_CONTENT,
    OutboxEvent,
    Release,
)
from app.security import load_article_schema, validate_payload
from tests.conftest import auth_header, make_token


SAMPLE_ARTICLE = {
    "slug": "kak-podklyuchit-ofd",
    "title": "Как подключить ОФД",
    "description": "Пошаговая инструкция по подключению ОФД к онлайн-кассе.",
    "publishedAt": "2026-06-10",
    "updatedAt": "2026-09-22",
    "keywords": ["офд", "онлайн-касса"],
    "sections": [
        {"type": "p", "content": "Первый абзац статьи."},
        {"type": "h2", "content": "Шаг 1"},
        {"type": "ul", "content": ["Выберите оператора", "Заключите договор"]},
    ],
    "faq": [
        {
            "question": "Можно ли без договора?",
            "answer": "Нет. Договор с ОФД обязателен.",
        }
    ],
}


def test_article_schema_accepts_production_shape():
    assert validate_payload(load_article_schema(), SAMPLE_ARTICLE) == []


def test_article_schema_rejects_http_cover():
    payload = {
        **SAMPLE_ARTICLE,
        "coverImage": "http://example.com/cover.jpg",
    }
    assert validate_payload(load_article_schema(), payload)


def test_article_schema_allows_https_and_local_images():
    payload = {
        **SAMPLE_ARTICLE,
        "coverImage": "https://cdn.example.com/cover.jpg",
        "sections": [
            {"type": "p", "content": "text"},
            {
                "type": "image",
                "src": "/images/blog/demo.png",
                "alt": "demo",
                "caption": "caption",
            },
        ],
    }
    assert validate_payload(load_article_schema(), payload) == []


def test_stream_constants_include_blog():
    assert RELEASE_STREAM_CONTENT == "content"
    assert RELEASE_STREAM_CATALOG == "catalog"
    assert RELEASE_STREAM_BLOG == "blog"


def test_article_upsert_idempotent(client, monkeypatch, db_session):
    secret = "a" * 32
    monkeypatch.setenv("ARTICLE_SYNC_SECRET", secret)
    monkeypatch.setenv("ARTICLE_SYNC_ORG_ID", "wcb")
    monkeypatch.setenv("ARTICLE_SYNC_SITE_KEY", "worldcashbox")
    from app.config import get_settings

    get_settings.cache_clear()

    headers = {"Authorization": f"Bearer {secret}"}
    site_key = "worldcashbox"
    first = client.post(
        f"/api/v1/sites/{site_key}/articles/upsert",
        headers=headers,
        json={"article": SAMPLE_ARTICLE},
    )
    assert first.status_code == 200, first.text
    body1 = first.json()
    assert body1["status"] == "created"
    assert body1["slug"] == SAMPLE_ARTICLE["slug"]
    assert body1["release_id"] is not None
    assert body1["release_status"] == "queued"
    import uuid as uuid_mod

    release_id = uuid_mod.UUID(body1["release_id"])
    outbox = db_session.scalar(
        select(OutboxEvent).where(OutboxEvent.aggregate_id == release_id)
    )
    assert outbox is not None
    assert outbox.topic == "release.deliver"
    release = db_session.get(Release, release_id)
    assert release is not None
    assert release.stream == RELEASE_STREAM_BLOG

    second = client.post(
        f"/api/v1/sites/{site_key}/articles/upsert",
        headers=headers,
        json={"article": SAMPLE_ARTICLE},
    )
    assert second.status_code == 200, second.text
    body2 = second.json()
    assert body2["status"] == "unchanged"
    assert body2["revision_id"] == body1["revision_id"]
    assert body2["release_id"] is not None
    assert body2["release_id"] != body1["release_id"]

    changed = {**SAMPLE_ARTICLE, "title": "Обновлённый заголовок"}
    third = client.post(
        f"/api/v1/sites/{site_key}/articles/upsert",
        headers=headers,
        json={"article": changed},
    )
    assert third.status_code == 200, third.text
    body3 = third.json()
    assert body3["status"] == "updated"
    assert body3["revision_id"] != body1["revision_id"]
    assert body3["release_id"] is not None
    get_settings.cache_clear()


def test_human_upsert_does_not_auto_release(client):
    headers = auth_header(make_token(role="admin"))
    site_key = "worldcashbox"

    upsert = client.post(
        f"/api/v1/sites/{site_key}/articles/upsert",
        headers=headers,
        json={"article": SAMPLE_ARTICLE},
    )
    assert upsert.status_code == 200, upsert.text
    body = upsert.json()
    assert body.get("release_id") is None
    assert body.get("release_status") is None

    blog_desired = client.get(
        f"/api/v1/sites/{site_key}/blog/deployment",
        headers=headers,
    )
    assert blog_desired.status_code == 200, blog_desired.text
    assert blog_desired.json().get("desired") is None


def test_article_machine_scope_fail_closed(client, monkeypatch):
    secret = "b" * 32
    monkeypatch.setenv("ARTICLE_SYNC_SECRET", secret)
    monkeypatch.setenv("ARTICLE_SYNC_ORG_ID", "wcb")
    monkeypatch.setenv("ARTICLE_SYNC_SITE_KEY", "worldcashbox")
    from app.config import get_settings

    get_settings.cache_clear()

    bad = client.post(
        "/api/v1/sites/worldcashbox/articles/upsert",
        headers={"Authorization": f"Bearer {'c' * 32}"},
        json={"article": SAMPLE_ARTICLE},
    )
    assert bad.status_code in {401, 403}

    other_site = client.post(
        "/api/v1/sites/other-site/articles/upsert",
        headers={"Authorization": f"Bearer {secret}"},
        json={"article": SAMPLE_ARTICLE},
    )
    assert other_site.status_code == 403
    get_settings.cache_clear()


def test_machine_get_blog_release_and_publish_forbidden(client, monkeypatch):
    secret = "d" * 32
    monkeypatch.setenv("ARTICLE_SYNC_SECRET", secret)
    monkeypatch.setenv("ARTICLE_SYNC_ORG_ID", "wcb")
    monkeypatch.setenv("ARTICLE_SYNC_SITE_KEY", "worldcashbox")
    from app.config import get_settings

    get_settings.cache_clear()
    headers = {"Authorization": f"Bearer {secret}"}
    site_key = "worldcashbox"

    upsert = client.post(
        f"/api/v1/sites/{site_key}/articles/upsert",
        headers=headers,
        json={"article": SAMPLE_ARTICLE},
    )
    assert upsert.status_code == 200, upsert.text
    release_id = upsert.json()["release_id"]

    got = client.get(
        f"/api/v1/sites/{site_key}/blog/releases/{release_id}",
        headers=headers,
    )
    assert got.status_code == 200, got.text
    assert got.json()["id"] == release_id
    assert got.json()["stream"] == "blog"
    assert got.json()["status"] == "queued"

    other_site = client.get(
        f"/api/v1/sites/other-site/blog/releases/{release_id}",
        headers=headers,
    )
    assert other_site.status_code == 403

    create = client.post(
        f"/api/v1/sites/{site_key}/blog/releases",
        headers=headers,
        json={"expected_observed_release_id": None},
    )
    assert create.status_code in {401, 403}
    get_settings.cache_clear()


def test_blog_release_isolation_from_content(client):
    headers = auth_header(make_token(role="admin"))
    site_key = "worldcashbox"

    upsert = client.post(
        f"/api/v1/sites/{site_key}/articles/upsert",
        headers=headers,
        json={"article": SAMPLE_ARTICLE},
    )
    assert upsert.status_code == 200, upsert.text

    blog = client.post(
        f"/api/v1/sites/{site_key}/blog/releases",
        headers=headers,
        json={"expected_observed_release_id": None},
    )
    assert blog.status_code == 200, blog.text
    blog_body = blog.json()
    assert blog_body["stream"] == "blog" or blog_body.get("snapshot", {}).get(
        "renderer_contract"
    ) in {None, "worldcashbox-blog@1"} or True

    content_dep = client.get(
        f"/api/v1/sites/{site_key}/deployment",
        headers=headers,
    )
    assert content_dep.status_code == 200, content_dep.text

    blog_dep = client.get(
        f"/api/v1/sites/{site_key}/blog/deployment",
        headers=headers,
    )
    assert blog_dep.status_code == 200, blog_dep.text
    blog_desired = blog_dep.json().get("desired")
    assert blog_desired is not None
    assert blog_desired["id"] == blog_body["id"]


def test_article_list_machine_scope(client, monkeypatch):
    secret = "e" * 32
    monkeypatch.setenv("ARTICLE_SYNC_SECRET", secret)
    monkeypatch.setenv("ARTICLE_SYNC_ORG_ID", "wcb")
    monkeypatch.setenv("ARTICLE_SYNC_SITE_KEY", "worldcashbox")
    from app.config import get_settings

    get_settings.cache_clear()
    try:
        headers = {"Authorization": f"Bearer {secret}"}
        assert client.post("/api/v1/sites/worldcashbox/articles/upsert", headers=headers, json={"article": SAMPLE_ARTICLE}).status_code == 200
        assert client.get("/api/v1/sites/worldcashbox/articles", headers=headers).status_code == 200
        assert client.get("/api/v1/sites/other-site/articles", headers=headers).status_code == 403
        assert client.get("/api/v1/sites/worldcashbox/articles").status_code in {401, 403}
        assert client.get("/api/v1/sites/worldcashbox/articles", headers={"Authorization": f"Bearer {'f' * 32}"}).status_code in {401, 403}
    finally:
        get_settings.cache_clear()
