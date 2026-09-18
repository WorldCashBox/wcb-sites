from __future__ import annotations

import hashlib
import hmac
import re
from typing import Any

import httpx

from app.checksum import canonical_json_bytes
from app.config import Settings


class PreviewDeliveryError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(code)
        self.code = code
        self.message = message


class PreviewDeliveryClient:
    def __init__(self, settings: Settings, *, transport: httpx.BaseTransport | None = None) -> None:
        self.settings = settings
        self.transport = transport

    def _client(self) -> httpx.Client:
        return httpx.Client(
            timeout=self.settings.preview_delivery_timeout_seconds,
            follow_redirects=False,
            transport=self.transport,
            trust_env=False,
        )

    def renderer_build(self) -> str:
        url = self.settings.preview_site_origin.rstrip("/") + "/api/cms-preview/receive"
        try:
            with self._client() as client:
                response = client.get(url, headers={"Accept": "application/json"})
            response.raise_for_status()
            if len(response.content) > 1024:
                raise ValueError("renderer response too large")
            value = response.json()
            build = value.get("renderer_build") if isinstance(value, dict) else None
            if not isinstance(build, str) or not re.fullmatch(r"[0-9a-fA-F]{40}", build):
                raise ValueError("invalid renderer build")
            return build.lower()
        except (httpx.HTTPError, ValueError) as exc:
            raise PreviewDeliveryError(
                "preview_receiver_unavailable", "Site preview receiver is unavailable"
            ) from exc

    def deliver(self, snapshot: dict[str, Any]) -> bool:
        secret = self.settings.preview_delivery_secret
        if len(secret) < 32:
            raise PreviewDeliveryError("preview_not_configured", "Preview delivery is not configured")
        body = canonical_json_bytes(snapshot)
        signature = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
        url = self.settings.preview_site_origin.rstrip("/") + "/api/cms-preview/receive"
        try:
            with self._client() as client:
                response = client.post(
                    url, content=body,
                    headers={"Content-Type": "application/json",
                             "X-WCB-Preview-Signature": f"sha256={signature}"},
                )
            if response.status_code not in {200, 201} or len(response.content) > 1024:
                raise PreviewDeliveryError(
                    "preview_delivery_failed", "Site rejected the preview snapshot"
                )
            receipt = response.json()
            if (not isinstance(receipt, dict)
                    or receipt.get("preview_id") != snapshot.get("preview_id")
                    or receipt.get("payload_checksum") != snapshot.get("payload_checksum")
                    or not isinstance(receipt.get("replay"), bool)):
                raise PreviewDeliveryError(
                    "preview_bad_acknowledgement", "Site returned an invalid acknowledgement"
                )
            return receipt["replay"]
        except (httpx.HTTPError, ValueError) as exc:
            raise PreviewDeliveryError(
                "preview_delivery_unknown", "Preview delivery result is unknown; retry the same ID"
            ) from exc
