from __future__ import annotations

import hashlib
import hmac
import re
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import httpx

from app.checksum import canonical_json_bytes
from app.config import Settings
from app.models import RELEASE_STREAM_BLOG, RELEASE_STREAM_CATALOG, RELEASE_STREAM_CONTENT

_CHECKSUM_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
_APPLIED_AT_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$"
)


class ReleaseDeliveryError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(code)
        self.code = code
        self.message = message


@dataclass(frozen=True, slots=True)
class ReleaseAcknowledgement:
    release_id: uuid.UUID
    manifest_checksum: str
    applied_at: str
    replay: bool


@dataclass(frozen=True, slots=True)
class ReceiverDeploymentStatus:
    release_id: uuid.UUID | None
    manifest_checksum: str | None
    observed_at: str | None


class ReleaseDeliveryClient:
    """Production release HTTP client. Routes content vs catalog by stream."""

    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.BaseTransport | None = None,
        stream: str = RELEASE_STREAM_CONTENT,
    ) -> None:
        if stream not in {
            RELEASE_STREAM_CONTENT,
            RELEASE_STREAM_CATALOG,
            RELEASE_STREAM_BLOG,
        }:
            raise ValueError(f"unsupported release stream: {stream}")
        self.settings = settings
        self.transport = transport
        self.stream = stream

    def _client(self) -> httpx.Client:
        return httpx.Client(
            timeout=self.settings.release_delivery_timeout_seconds,
            follow_redirects=False,
            transport=self.transport,
            trust_env=False,
        )

    def _require_secret(self) -> str:
        if self.stream == RELEASE_STREAM_CATALOG:
            secret = self.settings.release_catalog_delivery_secret.strip()
            content_secret = self.settings.release_delivery_secret.strip()
            preview = self.settings.preview_delivery_secret.strip()
            blog = self.settings.release_blog_delivery_secret.strip()
            if len(secret) < 32:
                raise ReleaseDeliveryError(
                    "release_not_configured", "Catalog release delivery is not configured"
                )
            if secret == content_secret:
                raise ReleaseDeliveryError(
                    "release_not_configured",
                    "Catalog delivery secret must be distinct from content release",
                )
            if preview and secret == preview:
                raise ReleaseDeliveryError(
                    "release_not_configured",
                    "Catalog delivery secret must be distinct from preview",
                )
            if blog and secret == blog:
                raise ReleaseDeliveryError(
                    "release_not_configured",
                    "Catalog delivery secret must be distinct from blog release",
                )
            return secret

        if self.stream == RELEASE_STREAM_BLOG:
            secret = self.settings.release_blog_delivery_secret.strip()
            content_secret = self.settings.release_delivery_secret.strip()
            catalog = self.settings.release_catalog_delivery_secret.strip()
            preview = self.settings.preview_delivery_secret.strip()
            if len(secret) < 32:
                raise ReleaseDeliveryError(
                    "release_not_configured", "Blog release delivery is not configured"
                )
            if secret == content_secret:
                raise ReleaseDeliveryError(
                    "release_not_configured",
                    "Blog delivery secret must be distinct from content release",
                )
            if catalog and secret == catalog:
                raise ReleaseDeliveryError(
                    "release_not_configured",
                    "Blog delivery secret must be distinct from catalog release",
                )
            if preview and secret == preview:
                raise ReleaseDeliveryError(
                    "release_not_configured",
                    "Blog delivery secret must be distinct from preview",
                )
            return secret

        secret = self.settings.release_delivery_secret.strip()
        if len(secret) < 32:
            raise ReleaseDeliveryError(
                "release_not_configured", "Release delivery is not configured"
            )
        if secret == self.settings.preview_delivery_secret.strip():
            raise ReleaseDeliveryError(
                "release_not_configured",
                "Release delivery secret must be distinct from preview",
            )
        return secret

    def _receive_url(self) -> str:
        if self.stream == RELEASE_STREAM_CATALOG:
            path = self.settings.release_catalog_receive_path
        elif self.stream == RELEASE_STREAM_BLOG:
            path = self.settings.release_blog_receive_path
        else:
            path = "/api/cms-release/receive"
        if not path.startswith("/"):
            path = f"/{path}"
        return self.settings.release_site_origin.rstrip("/") + path

    def _deployment_url(self) -> str:
        if self.stream == RELEASE_STREAM_CATALOG:
            path = self.settings.release_catalog_deployment_path
        elif self.stream == RELEASE_STREAM_BLOG:
            path = self.settings.release_blog_deployment_path
        else:
            path = "/api/cms-release/deployment"
        if not path.startswith("/"):
            path = f"/{path}"
        return self.settings.release_site_origin.rstrip("/") + path

    def deliver(self, snapshot: dict[str, Any]) -> ReleaseAcknowledgement:
        secret = self._require_secret()
        body = canonical_json_bytes(snapshot)
        signature = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
        try:
            with self._client() as client:
                response = client.post(
                    self._receive_url(),
                    content=body,
                    headers={
                        "Content-Type": "application/json",
                        "X-WCB-Release-Signature": f"sha256={signature}",
                        "Accept": "application/json",
                    },
                )
        except httpx.TimeoutException as exc:
            raise ReleaseDeliveryError(
                "release_delivery_unknown",
                "Release delivery timed out",
            ) from exc
        except httpx.HTTPError as exc:
            raise ReleaseDeliveryError(
                "release_delivery_unknown",
                "Release delivery transport failed",
            ) from exc

        if response.status_code in {301, 302, 303, 307, 308}:
            raise ReleaseDeliveryError(
                "release_bad_acknowledgement",
                "Release receiver redirected the request",
            )
        if response.status_code not in {200, 201}:
            raise ReleaseDeliveryError(
                "release_delivery_failed",
                "Site rejected the release snapshot",
            )
        if len(response.content) > self.settings.release_delivery_max_response_bytes:
            raise ReleaseDeliveryError(
                "release_bad_acknowledgement",
                "Release acknowledgement is too large",
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise ReleaseDeliveryError(
                "release_bad_acknowledgement",
                "Release acknowledgement is not JSON",
            ) from exc
        return self._parse_acknowledgement(payload, snapshot)

    def get_deployment(self) -> ReceiverDeploymentStatus:
        self._require_secret()
        try:
            with self._client() as client:
                response = client.get(
                    self._deployment_url(),
                    headers={"Accept": "application/json"},
                )
        except httpx.HTTPError as exc:
            raise ReleaseDeliveryError(
                "release_status_unavailable",
                "Release deployment status is unavailable",
            ) from exc

        if response.status_code in {301, 302, 303, 307, 308}:
            raise ReleaseDeliveryError(
                "release_status_unavailable",
                "Release deployment status redirected",
            )
        if response.status_code != 200:
            raise ReleaseDeliveryError(
                "release_status_unavailable",
                "Release deployment status is unavailable",
            )
        if len(response.content) > self.settings.release_delivery_max_response_bytes:
            raise ReleaseDeliveryError(
                "release_status_unavailable",
                "Release deployment status response is too large",
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise ReleaseDeliveryError(
                "release_status_unavailable",
                "Release deployment status is not JSON",
            ) from exc
        if not isinstance(payload, dict):
            raise ReleaseDeliveryError(
                "release_status_unavailable",
                "Release deployment status is invalid",
            )
        return self._parse_deployment_status(payload)

    def _parse_acknowledgement(
        self, payload: Any, snapshot: dict[str, Any]
    ) -> ReleaseAcknowledgement:
        if not isinstance(payload, dict):
            raise ReleaseDeliveryError(
                "release_bad_acknowledgement",
                "Release acknowledgement is invalid",
            )
        raw_id = payload.get("release_id")
        checksum = payload.get("manifest_checksum")
        applied_at = payload.get("applied_at")
        replay = payload.get("replay")
        expected_id = str(snapshot.get("release_id"))
        expected_checksum = snapshot.get("manifest_checksum")
        if (
            not isinstance(raw_id, str)
            or raw_id != expected_id
            or not isinstance(checksum, str)
            or checksum != expected_checksum
            or not isinstance(checksum, str)
            or not _CHECKSUM_RE.fullmatch(checksum)
            or not isinstance(applied_at, str)
            or not _APPLIED_AT_RE.fullmatch(applied_at)
            or not isinstance(replay, bool)
        ):
            raise ReleaseDeliveryError(
                "release_bad_acknowledgement",
                "Release acknowledgement does not match the release",
            )
        try:
            release_id = uuid.UUID(raw_id)
        except ValueError as exc:
            raise ReleaseDeliveryError(
                "release_bad_acknowledgement",
                "Release acknowledgement has an invalid release_id",
            ) from exc
        return ReleaseAcknowledgement(
            release_id=release_id,
            manifest_checksum=checksum,
            applied_at=applied_at,
            replay=replay,
        )

    def _parse_deployment_status(self, payload: dict[str, Any]) -> ReceiverDeploymentStatus:
        raw_id = payload.get("release_id")
        checksum = payload.get("manifest_checksum")
        observed_at = payload.get("observed_at")
        if raw_id is None and checksum is None:
            return ReceiverDeploymentStatus(
                release_id=None,
                manifest_checksum=None,
                observed_at=observed_at if isinstance(observed_at, str) else None,
            )
        if (
            not isinstance(raw_id, str)
            or not isinstance(checksum, str)
            or not _CHECKSUM_RE.fullmatch(checksum)
        ):
            raise ReleaseDeliveryError(
                "release_status_unavailable",
                "Release deployment status is invalid",
            )
        try:
            release_id = uuid.UUID(raw_id)
        except ValueError as exc:
            raise ReleaseDeliveryError(
                "release_status_unavailable",
                "Release deployment status has an invalid release_id",
            ) from exc
        if observed_at is not None and (
            not isinstance(observed_at, str) or not _APPLIED_AT_RE.fullmatch(observed_at)
        ):
            raise ReleaseDeliveryError(
                "release_status_unavailable",
                "Release deployment status has an invalid observed_at",
            )
        return ReceiverDeploymentStatus(
            release_id=release_id,
            manifest_checksum=checksum,
            observed_at=observed_at,
        )


def parse_applied_at(value: str) -> datetime:
    normalized = value.replace("Z", "+00:00")
    return datetime.fromisoformat(normalized)
