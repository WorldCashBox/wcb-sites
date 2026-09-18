from __future__ import annotations

import base64
import hashlib
import hmac
import json
from urllib.parse import quote

from app.models import PreviewSnapshot


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def signed_preview_url(
    *, preview: PreviewSnapshot, origin: str, delivery_secret: str,
) -> str:
    if len(delivery_secret) < 32:
        raise ValueError("Preview delivery is not configured")
    snapshot = preview.snapshot
    claims = {
        "aud": "worldcashbox-preview",
        "org_id": preview.org_id,
        "site_key": snapshot["site_key"],
        "preview_id": str(preview.id),
        "renderer_build": snapshot["baseline"]["renderer_build"],
        "exp": int(preview.expires_at.timestamp()),
    }
    payload = _b64url(json.dumps(claims, ensure_ascii=False,
                                  separators=(",", ":")).encode("utf-8"))
    key = hmac.new(delivery_secret.encode("utf-8"), b"preview-url:v1", hashlib.sha256).digest()
    signature = _b64url(hmac.new(key, payload.encode("ascii"), hashlib.sha256).digest())
    return f"{origin.rstrip('/')}/cms-preview/{quote(str(preview.id))}#{payload}.{signature}"
