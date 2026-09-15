from __future__ import annotations

import json

import httpx
import pytest

from app.config import Settings
from app.integrations.office_registry import OfficeRegistryClient, OfficeRegistryError


def _settings(**overrides) -> Settings:
    values = {
        "office_url": "https://office.test.local",
        "office_registry_timeout_seconds": 1,
        "office_registry_max_bytes": 4096,
    }
    values.update(overrides)
    return Settings(**values)


def _site(**overrides) -> dict:
    payload = {
        "id": "50af0dae-8e3a-482f-936e-d99db430de8e",
        "org_id": "wcb",
        "site_key": "worldcashbox",
        "name": "worldcashbox.ru",
        "origins": {"production": "https://worldcashbox.ru/"},
        "active": True,
        "registry_version": 1,
    }
    payload.update(overrides)
    return payload


def test_client_forwards_only_bearer_and_request_id():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url == "https://office.test.local/api/v1/platform/sites"
        assert request.headers["authorization"] == "Bearer signed-token"
        assert request.headers["x-request-id"] == "request-1"
        assert "cookie" not in request.headers
        return httpx.Response(200, json=[_site()])

    client = OfficeRegistryClient(
        _settings(), transport=httpx.MockTransport(handler)
    )
    sites = client.fetch_sites(
        access_token="signed-token", org_id="wcb", request_id="request-1"
    )
    assert len(sites) == 1
    assert sites[0].origins == {"production": "https://worldcashbox.ru"}


@pytest.mark.parametrize(
    ("status_code", "expected_status", "expected_code"),
    [
        (401, 401, "office_registry_auth_rejected"),
        (403, 403, "office_registry_forbidden"),
        (500, 503, "office_registry_unavailable"),
    ],
)
def test_client_maps_upstream_errors(status_code, expected_status, expected_code):
    client = OfficeRegistryClient(
        _settings(),
        transport=httpx.MockTransport(
            lambda request: httpx.Response(status_code, json={"detail": "not exposed"})
        ),
    )
    with pytest.raises(OfficeRegistryError) as caught:
        client.fetch_sites(access_token="token", org_id="wcb", request_id="r")
    assert caught.value.status_code == expected_status
    assert caught.value.code == expected_code
    assert "not exposed" not in caught.value.message


def test_client_rejects_invalid_or_cross_tenant_snapshot():
    for payload, code in [
        ({"not": "a list"}, "office_registry_invalid_response"),
        ([_site(org_id="other")], "office_registry_tenant_mismatch"),
        ([_site(registry_version=0)], "office_registry_invalid_response"),
    ]:
        client = OfficeRegistryClient(
            _settings(),
            transport=httpx.MockTransport(
                lambda request, payload=payload: httpx.Response(200, json=payload)
            ),
        )
        with pytest.raises(OfficeRegistryError) as caught:
            client.fetch_sites(access_token="token", org_id="wcb", request_id="r")
        assert caught.value.code == code


def test_client_rejects_oversized_response_before_json_parse():
    body = json.dumps([_site()] * 20).encode()
    client = OfficeRegistryClient(
        _settings(office_registry_max_bytes=1024),
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200, content=body, headers={"content-type": "application/json"}
            )
        ),
    )
    with pytest.raises(OfficeRegistryError) as caught:
        client.fetch_sites(access_token="token", org_id="wcb", request_id="r")
    assert caught.value.code == "office_registry_invalid_response"
