"""Unit tests for Hub integration connection status (no DB)."""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

from app.config import Settings
from app.security import MACHINE_ARTICLE_SUB
from app.services.sites import SitesService


def _service(**settings_overrides) -> SitesService:
    settings = Settings(
        office_jwt_secret="x" * 32,
        **settings_overrides,
    )
    svc = SitesService(db=MagicMock(), settings=settings)
    site = SimpleNamespace(id="site-1", site_key="worldcashbox")
    svc._require_site = MagicMock(return_value=site)  # type: ignore[method-assign]
    return svc


def test_hub_integration_connected_without_audit():
    svc = _service(
        article_sync_secret="a" * 32,
        article_sync_org_id="wcb",
        article_sync_site_key="worldcashbox",
        hub_public_url="https://hub.example.test/",
    )
    svc.audit.latest_for_site_action = MagicMock(return_value=None)

    out = svc.get_hub_integration("wcb", "worldcashbox")
    assert out["status"] == "connected"
    assert out["hub_url"] == "https://hub.example.test"
    assert out["deep_link"] == "https://hub.example.test/posts"
    assert out["last_success_at"] is None
    svc.audit.latest_for_site_action.assert_called_once_with(
        "wcb",
        "site-1",
        action="article.upsert",
        actor_sub=MACHINE_ARTICLE_SUB,
        result="success",
    )


def test_hub_integration_not_configured_short_secret():
    svc = _service(article_sync_secret="short")
    out = svc.get_hub_integration("wcb", "worldcashbox")
    assert out["status"] == "not_configured"
    assert out["last_success_at"] is None


def test_hub_integration_last_success_from_audit():
    when = datetime(2026, 9, 27, 12, 0, tzinfo=timezone.utc)
    svc = _service(
        article_sync_secret="b" * 32,
        article_sync_org_id="wcb",
        article_sync_site_key="worldcashbox",
    )
    svc.audit.latest_for_site_action = MagicMock(
        return_value=SimpleNamespace(created_at=when)
    )
    out = svc.get_hub_integration("wcb", "worldcashbox")
    assert out["status"] == "connected"
    assert out["last_success_at"] == when
