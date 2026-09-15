#!/usr/bin/env python3
"""Mint a local development access JWT for Sites Slice 01 UI/API checks."""

from __future__ import annotations

import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "api"))

from app.config import get_settings  # noqa: E402


def main() -> None:
    settings = get_settings()
    if not settings.auth_configured():
        raise SystemExit("Auth is not configured in .env")

    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(uuid.uuid4()),
        "email": "dev@worldcashbox.local",
        "name": "Sites Dev",
        "role": "admin",
        "org_id": "wcb",
        "modules": ["sites"],
        "iss": settings.office_jwt_issuer,
        "aud": [settings.office_jwt_audience],
        "type": "access",
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(hours=8)).timestamp()),
        "jti": str(uuid.uuid4()),
    }
    token = jwt.encode(payload, settings.office_jwt_secret, algorithm="HS256")
    print(token)


if __name__ == "__main__":
    main()
