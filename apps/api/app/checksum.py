from __future__ import annotations

import hashlib
import json
from typing import Any


def canonical_json_bytes(payload: Any) -> bytes:
    return json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def payload_checksum(payload: dict[str, Any]) -> str:
    digest = hashlib.sha256(canonical_json_bytes(payload)).hexdigest()
    return f"sha256:{digest}"


def schema_contract_checksum(json_schema: dict[str, Any], ui_schema: dict[str, Any]) -> str:
    """Stable checksum for an immutable content-type schema version."""
    digest = hashlib.sha256(
        canonical_json_bytes({"json_schema": json_schema, "ui_schema": ui_schema})
    ).hexdigest()
    return f"sha256:{digest}"
