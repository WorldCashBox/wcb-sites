from __future__ import annotations

import hashlib
import hmac
import json

import httpx
import pytest

from app.config import Settings
from app.integrations.preview_delivery import PreviewDeliveryClient, PreviewDeliveryError


def settings() -> Settings:
    return Settings(
        app_env="development", preview_site_origin="https://worldcashbox.ru",
        preview_delivery_secret="test-preview-delivery-secret-32-bytes-minimum",
    )


def test_build_probe_and_signed_delivery():
    seen = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.method == "GET":
            return httpx.Response(200, json={"renderer_build": "a" * 40})
        expected = hmac.new(settings().preview_delivery_secret.encode(), request.content,
                            hashlib.sha256).hexdigest()
        assert request.headers["x-wcb-preview-signature"] == f"sha256={expected}"
        payload = json.loads(request.content)
        return httpx.Response(201, json={
            "preview_id": payload["preview_id"],
            "payload_checksum": payload["payload_checksum"], "replay": False,
        })

    client = PreviewDeliveryClient(settings(), transport=httpx.MockTransport(handle))
    assert client.renderer_build() == "a" * 40
    assert client.deliver({"preview_id": "id", "payload_checksum": "checksum"}) is False
    assert [request.method for request in seen] == ["GET", "POST"]


def test_failed_delivery_never_reports_success():
    client = PreviewDeliveryClient(settings(), transport=httpx.MockTransport(
        lambda request: httpx.Response(503)
    ))
    with pytest.raises(PreviewDeliveryError, match="preview_delivery_failed"):
        client.deliver({"preview_id": "id", "payload_checksum": "checksum"})
