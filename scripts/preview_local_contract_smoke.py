"""Local-only Python → Next receiver and signed URL contract smoke.

Run only against the local site with its documented test-only environment.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from urllib.parse import urlsplit

import httpx

from app.checksum import payload_checksum
from app.config import Settings
from app.integrations.preview_delivery import PreviewDeliveryClient
from app.integrations.preview_url import signed_preview_url
from app.seed import PAGE_HOME_DEFAULT_PAYLOAD


def main() -> None:
    origin = "http://localhost:3037"
    secret = "local-preview-test-secret-with-32-plus-characters"
    settings = Settings(
        app_env="development", preview_site_origin=origin,
        preview_delivery_secret=secret,
    )
    client = PreviewDeliveryClient(settings)
    build = client.renderer_build()
    assert build == "a" * 40
    now = datetime.now(timezone.utc)
    preview_id = uuid.uuid4()
    revision_id = uuid.uuid4()
    payload = {
        "hero": {
            **PAGE_HOME_DEFAULT_PAYLOAD["hero"],
            "title_line_1": "PYTHON PREVIEW CONTRACT",
            "media": {
                "left": {
                    "src": "https://media.test/variants/left.webp",
                    "alt": "Кассовое оборудование",
                },
                "right": {
                    "src": "https://media.test/variants/right.webp",
                    "alt": "POS-система",
                },
            },
        }
    }
    baseline = {"renderer_build": build, "non_editorial_slots": "site-local-live"}
    snapshot = {
        "preview_id": str(preview_id), "org_id": "wcb", "site_key": "worldcashbox",
        "environment": "preview", "renderer_contract": "worldcashbox@2",
        "route": "/", "revision_id": str(revision_id),
        "baseline": baseline, "baseline_checksum": payload_checksum(baseline),
        "payload": payload, "payload_checksum": payload_checksum(payload),
        "expires_at": (now + timedelta(minutes=9)).isoformat().replace("+00:00", "Z"),
    }
    snapshot["snapshot_checksum"] = payload_checksum(snapshot)
    assert client.deliver(snapshot) is False
    assert client.deliver(snapshot) is True
    preview = SimpleNamespace(
        id=preview_id, org_id="wcb", snapshot=snapshot,
        expires_at=now + timedelta(minutes=9),
    )
    url = signed_preview_url(preview=preview, origin=origin, delivery_secret=secret)
    token = urlsplit(url).fragment
    with httpx.Client() as browser:
        exchange = browser.post(
            f"{origin}/api/cms-preview/session",
            json={"preview_id": str(preview_id), "token": token},
        )
        assert exchange.status_code == 200, exchange.text
        # HTTPX correctly refuses a Secure cookie over plain local HTTP.
        # The browser smoke covers the actual localhost cookie exchange.
        page = browser.get(
            f"{origin}/cms-preview/{preview_id}",
            headers={"Cookie": f"wcb_cms_preview={token}"},
        )
        assert page.status_code == 200
        assert "PYTHON PREVIEW CONTRACT" in page.text, {
            "cookie_sent": "wcb_cms_preview" in page.request.headers.get("cookie", ""),
            "gate_shown": "Открываем сохранённую версию" in page.text,
            "expired_shown": "Ссылка недействительна" in page.text,
        }
        assert page.headers["x-robots-tag"] == "noindex, nofollow, noarchive"
        assert page.headers["cache-control"] == "private, no-store"
        assert 'rel="canonical"' not in page.text
        assert "mc.yandex.ru/metrika" not in page.text
        assert "googletagmanager.com/gtag" not in page.text
    print("Python-to-Next delivery, replay, URL token and preview render passed")


if __name__ == "__main__":
    main()
