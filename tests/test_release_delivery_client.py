from __future__ import annotations

import uuid
from datetime import datetime, timezone

import httpx
import pytest

from app.config import Settings
from app.integrations.release_delivery import ReleaseDeliveryClient, ReleaseDeliveryError


RELEASE_SECRET = "release-secret-value-with-32b-min!!"
PREVIEW_SECRET = "preview-secret-value-with-32b-min!!"


def _settings(**overrides) -> Settings:
    base = {
        "office_jwt_secret": "test",
        "office_jwt_issuer": "https://office.test.local",
        "office_jwt_audience": "sites",
        "office_url": "https://office.test.local",
        "preview_site_origin": "https://worldcashbox.ru",
        "preview_delivery_secret": PREVIEW_SECRET,
        "release_site_origin": "https://worldcashbox.ru",
        "release_delivery_secret": RELEASE_SECRET,
        "release_delivery_timeout_seconds": 2.0,
        "cors_origins": "http://localhost:3010",
    }
    base.update(overrides)
    return Settings(_env_file=None, **base)


def _snapshot(release_id: uuid.UUID | None = None) -> dict:
    rid = release_id or uuid.uuid4()
    return {
        "release_id": str(rid),
        "org_id": "wcb",
        "site_key": "worldcashbox",
        "environment": "production",
        "release_number": 1,
        "renderer_contract": "worldcashbox@1",
        "manifest_checksum": "sha256:" + ("a" * 64),
        "entries": [],
        "assets": [],
        "created_at": "2026-09-20T00:00:00Z",
    }


def test_deliver_success_validates_acknowledgement():
    snapshot = _snapshot()

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/cms-release/receive"
        assert request.headers["X-WCB-Release-Signature"].startswith("sha256=")
        body = {
            "release_id": snapshot["release_id"],
            "manifest_checksum": snapshot["manifest_checksum"],
            "applied_at": "2026-09-20T00:00:01Z",
            "replay": False,
        }
        return httpx.Response(200, json=body)

    client = ReleaseDeliveryClient(
        _settings(), transport=httpx.MockTransport(handler)
    )
    ack = client.deliver(snapshot)
    assert str(ack.release_id) == snapshot["release_id"]
    assert ack.manifest_checksum == snapshot["manifest_checksum"]
    assert ack.replay is False


def test_deliver_mismatched_checksum_is_bad_acknowledgement():
    snapshot = _snapshot()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "release_id": snapshot["release_id"],
                "manifest_checksum": "sha256:" + ("b" * 64),
                "applied_at": "2026-09-20T00:00:01Z",
                "replay": False,
            },
        )

    client = ReleaseDeliveryClient(
        _settings(), transport=httpx.MockTransport(handler)
    )
    with pytest.raises(ReleaseDeliveryError) as err:
        client.deliver(snapshot)
    assert err.value.code == "release_bad_acknowledgement"


def test_deliver_timeout_is_unknown():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow")

    client = ReleaseDeliveryClient(
        _settings(), transport=httpx.MockTransport(handler)
    )
    with pytest.raises(ReleaseDeliveryError) as err:
        client.deliver(_snapshot())
    assert err.value.code == "release_delivery_unknown"


def test_deliver_http_rejection_is_failed():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(409, json={"error": "conflict"})

    client = ReleaseDeliveryClient(
        _settings(), transport=httpx.MockTransport(handler)
    )
    with pytest.raises(ReleaseDeliveryError) as err:
        client.deliver(_snapshot())
    assert err.value.code == "release_delivery_failed"


def test_get_deployment_parses_absent_and_present():
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        assert request.url.path == "/api/cms-release/deployment"
        if calls["n"] == 1:
            return httpx.Response(
                200, json={"release_id": None, "manifest_checksum": None}
            )
        rid = str(uuid.uuid4())
        return httpx.Response(
            200,
            json={
                "release_id": rid,
                "manifest_checksum": "sha256:" + ("c" * 64),
                "observed_at": "2026-09-20T00:00:02Z",
            },
        )

    client = ReleaseDeliveryClient(
        _settings(), transport=httpx.MockTransport(handler)
    )
    absent = client.get_deployment()
    assert absent.release_id is None
    present = client.get_deployment()
    assert present.release_id is not None
    assert present.manifest_checksum.startswith("sha256:")


def test_release_secret_must_differ_from_preview():
    with pytest.raises(RuntimeError, match="distinct"):
        _settings(
            release_delivery_secret=PREVIEW_SECRET,
            preview_delivery_secret=PREVIEW_SECRET,
        ).validate_runtime_safety()


def test_lease_must_cover_reconciliation_get_plus_post():
    from app.config import minimum_release_worker_lease_seconds

    timeout = 10.0
    min_lease = minimum_release_worker_lease_seconds(timeout)
    assert min_lease == 25
    with pytest.raises(RuntimeError, match="RELEASE_WORKER_LEASE_SECONDS"):
        _settings(
            release_delivery_timeout_seconds=timeout,
            release_worker_lease_seconds=min_lease - 1,
            release_delivery_secret=RELEASE_SECRET,
            preview_delivery_secret=PREVIEW_SECRET,
        ).validate_runtime_safety()
    _settings(
        release_delivery_timeout_seconds=timeout,
        release_worker_lease_seconds=min_lease,
        release_delivery_secret=RELEASE_SECRET,
        preview_delivery_secret=PREVIEW_SECRET,
    ).validate_runtime_safety()
    assert minimum_release_worker_lease_seconds(2.0) == 9
    assert minimum_release_worker_lease_seconds(2.1) == 10
