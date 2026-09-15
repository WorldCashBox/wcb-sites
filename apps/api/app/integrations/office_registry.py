from __future__ import annotations

import json
import uuid
from datetime import datetime
from urllib.parse import urlsplit, urlunsplit

import httpx
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.config import Settings

ALLOWED_ENVIRONMENTS = frozenset({"production", "preview"})
LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
MAX_REGISTRY_ROWS = 1_000


class OfficeRegistryError(Exception):
    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(code)
        self.status_code = status_code
        self.code = code
        self.message = message


def _normalize_origin(value: str, environment: str) -> str:
    raw = value.strip()
    parts = urlsplit(raw)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise ValueError("origin must be an absolute http(s) origin")
    if (
        parts.path not in {"", "/"}
        or parts.query
        or parts.fragment
        or parts.username
        or parts.password
    ):
        raise ValueError("origin must not contain credentials, path, query or fragment")
    try:
        port = parts.port
    except ValueError as exc:
        raise ValueError("origin port is invalid") from exc
    host = parts.hostname.lower()
    if environment == "production" and (parts.scheme != "https" or host in LOCAL_HOSTS):
        raise ValueError("production origin must be non-local https")
    if environment == "preview" and parts.scheme == "http" and host not in LOCAL_HOSTS:
        raise ValueError("preview http origin is allowed only on loopback")
    default_port = 443 if parts.scheme == "https" else 80
    port_suffix = f":{port}" if port is not None and port != default_port else ""
    netloc = f"[{host}]{port_suffix}" if ":" in host else f"{host}{port_suffix}"
    return urlunsplit((parts.scheme.lower(), netloc, "", "", ""))


class OfficeRegistrySite(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: uuid.UUID
    org_id: str = Field(min_length=1, max_length=128)
    site_key: str = Field(
        min_length=1, max_length=63, pattern=r"^[a-z0-9][a-z0-9-]{0,62}$"
    )
    name: str = Field(min_length=1, max_length=255)
    origins: dict[str, str]
    active: bool
    registry_version: int = Field(ge=1)
    created_at: datetime | None = None
    updated_at: datetime | None = None

    @field_validator("org_id", "name")
    @classmethod
    def strip_non_empty(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("must not be blank")
        return cleaned

    @field_validator("origins")
    @classmethod
    def validate_origins(cls, value: dict[str, str]) -> dict[str, str]:
        if not value or set(value) - ALLOWED_ENVIRONMENTS:
            raise ValueError("origins must use production/preview keys")
        return {
            environment: _normalize_origin(origin, environment)
            for environment, origin in sorted(value.items())
        }


class OfficeRegistryClient:
    def __init__(self, settings: Settings, *, transport: httpx.BaseTransport | None = None) -> None:
        self.settings = settings
        self.transport = transport

    def fetch_sites(
        self, *, access_token: str, org_id: str, request_id: str
    ) -> list[OfficeRegistrySite]:
        url = self.settings.office_url.rstrip("/") + "/api/v1/platform/sites"
        max_bytes = self.settings.office_registry_max_bytes
        try:
            with httpx.Client(
                timeout=self.settings.office_registry_timeout_seconds,
                follow_redirects=False,
                transport=self.transport,
            ) as client:
                with client.stream(
                    "GET",
                    url,
                    headers={
                        "Authorization": f"Bearer {access_token}",
                        "Accept": "application/json",
                        "X-Request-Id": request_id,
                    },
                ) as response:
                    if response.status_code == 401:
                        raise OfficeRegistryError(
                            401,
                            "office_registry_auth_rejected",
                            "Office rejected the access token",
                        )
                    if response.status_code == 403:
                        raise OfficeRegistryError(
                            403,
                            "office_registry_forbidden",
                            "Office registry access is forbidden",
                        )
                    if response.status_code != 200:
                        raise OfficeRegistryError(
                            503,
                            "office_registry_unavailable",
                            "Office registry is unavailable",
                        )
                    body = bytearray()
                    for chunk in response.iter_bytes():
                        body.extend(chunk)
                        if len(body) > max_bytes:
                            raise OfficeRegistryError(
                                502,
                                "office_registry_invalid_response",
                                "Office registry response is too large",
                            )
        except OfficeRegistryError:
            raise
        except httpx.HTTPError as exc:
            raise OfficeRegistryError(
                503, "office_registry_unavailable", "Office registry is unavailable"
            ) from exc

        try:
            payload = json.loads(body)
            if not isinstance(payload, list) or len(payload) > MAX_REGISTRY_ROWS:
                raise ValueError("registry response must be a bounded list")
            sites = [OfficeRegistrySite.model_validate(item) for item in payload]
        except (ValueError, TypeError) as exc:
            raise OfficeRegistryError(
                502, "office_registry_invalid_response", "Office registry response is invalid"
            ) from exc
        if any(site.org_id != org_id for site in sites):
            raise OfficeRegistryError(
                502,
                "office_registry_tenant_mismatch",
                "Office registry returned another tenant",
            )
        return sites
