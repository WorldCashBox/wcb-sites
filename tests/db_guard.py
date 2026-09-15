"""Guards for destructive PostgreSQL test operations.

Never DROP/TRUNCATE until the URL is proven to target a disposable *_test database.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from sqlalchemy.engine import make_url
from sqlalchemy.engine.url import URL

FORBIDDEN_DB_NAMES = frozenset(
    {
        "postgres",
        "template0",
        "template1",
        "wcb_sites",
        "wcb_office",
        "wcb_content_hub",
        "production",
        "prod",
    }
)

# Rejected even when the name ends with `_test` (e.g. production_test, prod_app_test).
FORBIDDEN_DB_NAME_TOKENS = frozenset(
    {
        "production",
        "prod",
        "postgres",
        "template0",
        "template1",
    }
)

FORBIDDEN_HOST_MARKERS = frozenset(
    {
        "prod",
        "production",
        "worldcashbox.ru",
        "rds.amazonaws.com",
        "azure.com",
        "cloudsql",
    }
)


class UnsafeTestDatabaseError(RuntimeError):
    """Raised when a destructive test reset would target a non-disposable database."""


@dataclass(frozen=True, slots=True)
class ParsedTestDatabase:
    url: URL
    database: str
    host: str | None
    admin_url: str


def parse_database_url(raw_url: str) -> URL:
    try:
        return make_url(raw_url)
    except Exception as exc:  # noqa: BLE001 - surface parse failures as guard errors
        raise UnsafeTestDatabaseError(f"Invalid database URL: {exc}") from exc


def assert_disposable_test_database(raw_url: str) -> ParsedTestDatabase:
    """Fail closed before any DROP/TRUNCATE/CREATE DATABASE."""
    if not raw_url or not raw_url.strip():
        raise UnsafeTestDatabaseError("SITES_TEST_DATABASE_URL is empty")

    url = parse_database_url(raw_url.strip())
    driver = (url.get_backend_name() or "").lower()
    if driver != "postgresql":
        raise UnsafeTestDatabaseError(
            f"Only PostgreSQL is allowed for Sites tests, got backend={driver!r}"
        )
    if "sqlite" in raw_url.lower():
        raise UnsafeTestDatabaseError("SQLite is not allowed for Sites integration tests")

    database = url.database
    if not database or not str(database).strip():
        raise UnsafeTestDatabaseError("Test database name is missing from URL")
    database = str(database).strip()
    db_lower = database.lower()

    if not db_lower.endswith("_test"):
        raise UnsafeTestDatabaseError(
            f"Database name {database!r} must end with '_test' for destructive tests"
        )
    if db_lower in FORBIDDEN_DB_NAMES:
        raise UnsafeTestDatabaseError(
            f"Database name {database!r} is forbidden for destructive tests"
        )

    tokens = [part for part in db_lower.replace("-", "_").split("_") if part]
    if tokens and tokens[-1] == "test":
        tokens = tokens[:-1]
    banned = FORBIDDEN_DB_NAME_TOKENS.intersection(tokens)
    if banned:
        raise UnsafeTestDatabaseError(
            f"Database name {database!r} contains forbidden token(s) "
            f"{sorted(banned)} and is not disposable"
        )

    host = url.host
    if host:
        host_lower = host.lower()
        for marker in FORBIDDEN_HOST_MARKERS:
            if marker in host_lower:
                raise UnsafeTestDatabaseError(
                    f"Host {host!r} looks production-like and is forbidden for destructive tests"
                )

    return ParsedTestDatabase(
        url=url,
        database=database,
        host=host,
        admin_url=derive_admin_url(url),
    )


def derive_admin_url(url: URL, *, admin_database: str = "postgres") -> str:
    """Derive a maintenance URL from the test URL (same host/user/creds)."""
    return url.set(database=admin_database).render_as_string(hide_password=False)


def resolve_admin_url(test_url: str, admin_url_override: str | None = None) -> str:
    parsed = assert_disposable_test_database(test_url)
    if admin_url_override and admin_url_override.strip():
        admin = parse_database_url(admin_url_override.strip())
        if (admin.get_backend_name() or "").lower() != "postgresql":
            raise UnsafeTestDatabaseError("Admin URL must be PostgreSQL")
        # Admin DB itself may be "postgres"; still require same host as test URL.
        if (admin.host or "").lower() != (parsed.host or "").lower():
            raise UnsafeTestDatabaseError(
                "Admin URL host must match SITES_TEST_DATABASE_URL host"
            )
        return admin.render_as_string(hide_password=False)
    return parsed.admin_url


def require_destructive_reset_confirmation(
    *,
    raw_url: str,
    confirm_env_value: str | None = None,
    explicit_confirm: bool = False,
) -> ParsedTestDatabase:
    """Require an explicit confirmation before DROP SCHEMA / TRUNCATE.

    Confirmation is either:
    - explicit_confirm=True from test-only caller after assert_disposable_test_database, or
    - SITES_TEST_ALLOW_DESTRUCTIVE_RESET=1 in the environment.
    """
    parsed = assert_disposable_test_database(raw_url)
    env_value = (
        confirm_env_value
        if confirm_env_value is not None
        else os.environ.get("SITES_TEST_ALLOW_DESTRUCTIVE_RESET", "")
    )
    if not explicit_confirm and env_value.strip() != "1":
        raise UnsafeTestDatabaseError(
            "Destructive test reset refused: set SITES_TEST_ALLOW_DESTRUCTIVE_RESET=1 "
            "or call require_destructive_reset_confirmation(..., explicit_confirm=True) "
            "only from the Sites test harness after URL guards pass"
        )
    return parsed
