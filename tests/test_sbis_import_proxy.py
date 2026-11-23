from __future__ import annotations

import asyncio

from fastapi.responses import JSONResponse

from app.config import Settings
from app.routers import api_v1


IMPORT_SECRET = "site-import-secret-with-at-least-32-chars"


def _settings(secret: str = IMPORT_SECRET) -> Settings:
    return Settings(
        app_env="test",
        database_url="postgresql+psycopg://sites:sites@localhost:5434/wcb_sites_test",
        sbis_site_import_secret=secret,
    )


def test_sbis_import_proxy_fails_closed_without_secret():
    result = asyncio.run(
        api_v1._request_sbis_import(
            method="GET", settings=_settings(secret=""), request_id="test-request"
        )
    )

    assert isinstance(result, JSONResponse)
    assert result.status_code == 503


def test_sbis_import_secret_must_differ_from_site_to_cms_secret():
    settings = Settings(
        app_env="test",
        database_url="postgresql+psycopg://sites:sites@localhost:5434/wcb_sites_test",
        sbis_sync_secret=IMPORT_SECRET,
        sbis_site_import_secret=IMPORT_SECRET,
    )

    try:
        settings.validate_runtime_safety()
    except RuntimeError as error:
        assert "SBIS_SITE_IMPORT_SECRET" in str(error)
    else:
        raise AssertionError("shared SBIS sync and import secrets must be rejected")


def test_sbis_import_proxy_sends_fixed_non_force_request(monkeypatch):
    calls = []

    class Response:
        status_code = 200
        is_success = True

        @staticmethod
        def json():
            return {"started": True, "status": {"status": "running"}}

    class Client:
        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def request(self, method, url, *, headers, json):
            calls.append((method, url, headers, json))
            return Response()

    monkeypatch.setattr(api_v1.httpx, "AsyncClient", Client)
    result = asyncio.run(
        api_v1._request_sbis_import(
            method="POST", settings=_settings(), request_id="test-request"
        )
    )

    assert result == {"started": True, "status": {"status": "running"}}
    assert calls == [
        (
            "POST",
            "https://worldcashbox.ru/api/sbis/products/import",
            {"Authorization": f"Bearer {IMPORT_SECRET}", "Accept": "application/json"},
            {"force": False},
        )
    ]


def test_sbis_import_proxy_treats_existing_job_as_running(monkeypatch):
    class Response:
        status_code = 409
        is_success = False

        @staticmethod
        def json():
            return {
                "error": "Импорт уже выполняется",
                "status": {"status": "running", "percent": 42},
            }

    class Client:
        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def request(self, *_args, **_kwargs):
            return Response()

    monkeypatch.setattr(api_v1.httpx, "AsyncClient", Client)
    result = asyncio.run(
        api_v1._request_sbis_import(
            method="POST", settings=_settings(), request_id="test-request"
        )
    )

    assert result == {"started": False, "status": {"status": "running", "percent": 42}}
