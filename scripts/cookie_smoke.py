#!/usr/bin/env python3
"""API-level cookie SSO smoke (no browser). For UI smoke use a real browser with wcb_access."""

from __future__ import annotations

import os
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import jwt

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "api"))

from app.config import get_settings  # noqa: E402


def mint() -> str:
    settings = get_settings()
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(uuid.uuid4()),
        "email": "smoke@worldcashbox.local",
        "name": "Smoke",
        "role": "admin",
        "org_id": "wcb",
        "modules": ["sites"],
        "iss": settings.office_jwt_issuer,
        "aud": [settings.office_jwt_audience],
        "type": "access",
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(hours=1)).timestamp()),
        "jti": str(uuid.uuid4()),
    }
    return jwt.encode(payload, settings.office_jwt_secret, algorithm="HS256")


def main() -> None:
    base = os.environ.get("SITES_API_ORIGIN", "http://127.0.0.1:8001")
    token = mint()
    cookie = get_settings().office_access_cookie
    with httpx.Client(base_url=base, timeout=5.0) as client:
        denied = client.get("/api/v1/sites")
        assert denied.status_code == 401, denied.text
        ok = client.get("/api/v1/sites", cookies={cookie: token})
        assert ok.status_code == 200, ok.text
        entry = client.get(
            "/api/v1/sites/worldcashbox/entries/site-settings",
            cookies={cookie: token},
        )
        assert entry.status_code == 200, entry.text
    print("cookie_smoke_ok")


if __name__ == "__main__":
    main()
