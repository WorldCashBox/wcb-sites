from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from tests.db_guard import (
    UnsafeTestDatabaseError,
    require_destructive_reset_confirmation,
    resolve_admin_url,
)

ROOT = Path(__file__).resolve().parents[1]

TEST_DB_URL = os.environ.get(
    "SITES_TEST_DATABASE_URL",
    "postgresql+psycopg://sites:sites@localhost:5434/wcb_sites_test",
)
ADMIN_DB_URL = resolve_admin_url(
    TEST_DB_URL,
    os.environ.get("SITES_TEST_ADMIN_DATABASE_URL"),
)

JWT_SECRET = "test-sites-secret"
JWT_ISSUER = "https://office.test.local"
JWT_AUDIENCE = "sites"


def _ensure_test_database() -> None:
    parsed = require_destructive_reset_confirmation(
        raw_url=TEST_DB_URL,
        explicit_confirm=True,
    )
    admin_url = resolve_admin_url(
        TEST_DB_URL,
        os.environ.get("SITES_TEST_ADMIN_DATABASE_URL"),
    )
    engine = create_engine(admin_url, isolation_level="AUTOCOMMIT", future=True)
    db_name = parsed.database
    with engine.connect() as conn:
        exists = conn.execute(
            text("SELECT 1 FROM pg_database WHERE datname = :name"),
            {"name": db_name},
        ).scalar()
        if not exists:
            # Identifier validated by guard (suffix _test, no quotes injection chars needed).
            if not db_name.replace("_", "").isalnum():
                raise UnsafeTestDatabaseError(
                    f"Refusing CREATE DATABASE for unsafe identifier {db_name!r}"
                )
            conn.execute(text(f'CREATE DATABASE "{db_name}"'))
    engine.dispose()


def _reset_schema(engine) -> None:
    require_destructive_reset_confirmation(
        raw_url=TEST_DB_URL,
        explicit_confirm=True,
    )
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
        conn.execute(text("GRANT ALL ON SCHEMA public TO sites"))
        conn.execute(text("GRANT ALL ON SCHEMA public TO public"))


def _truncate_tenant_tables(session) -> None:
    require_destructive_reset_confirmation(
        raw_url=TEST_DB_URL,
        explicit_confirm=True,
    )
    session.execute(
        text(
            "TRUNCATE media_upload_sessions, media_variants, media_versions, media_assets, "
            "delivery_attempts, observed_deployments, outbox_events, release_items, releases, "
            "preview_snapshots, audit_events, revisions, entries, content_types, site_refs "
            "RESTART IDENTITY CASCADE"
        )
    )
    session.commit()


def _run_migrations() -> None:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", TEST_DB_URL)
    command.upgrade(cfg, "head")


@pytest.fixture(scope="session")
def prepared_database():
    os.environ["DATABASE_URL"] = TEST_DB_URL
    os.environ["OFFICE_JWT_SECRET"] = JWT_SECRET
    os.environ["OFFICE_JWT_ISSUER"] = JWT_ISSUER
    os.environ["OFFICE_JWT_AUDIENCE"] = JWT_AUDIENCE
    os.environ["CORS_ORIGINS"] = "http://localhost:3010"
    os.environ["MEDIA_PUBLIC_BASE_URL"] = "https://media.test"
    os.environ["SITES_TEST_ALLOW_DESTRUCTIVE_RESET"] = "1"

    _ensure_test_database()

    from app import config as config_module
    from app import db as db_module

    config_module.get_settings.cache_clear()

    engine = create_engine(TEST_DB_URL, future=True)
    _reset_schema(engine)
    engine.dispose()

    config_module.get_settings.cache_clear()
    settings = config_module.get_settings()
    assert settings.database_url == TEST_DB_URL

    new_engine = create_engine(TEST_DB_URL, pool_pre_ping=True, future=True)
    db_module.engine = new_engine
    db_module.SessionLocal = sessionmaker(
        bind=new_engine, autoflush=False, autocommit=False, future=True
    )

    _run_migrations()
    yield
    new_engine.dispose()


@pytest.fixture()
def db_session(prepared_database):
    from app.db import SessionLocal

    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def seeded_db(db_session):
    from app.seed import seed

    _truncate_tenant_tables(db_session)
    result = seed(db_session)
    db_session.commit()
    return result


@pytest.fixture()
def client(prepared_database, seeded_db):
    from app.main import create_app

    app = create_app()
    with TestClient(app) as test_client:
        yield test_client


def make_token(
    *,
    sub: str | None = "user-1",
    org_id: str | None = "wcb",
    modules: list[str] | None = None,
    role: str = "admin",
    aud: list[str] | str | None = None,
    token_type: str = "access",
    issuer: str | None = None,
    secret: str | None = None,
    exp_delta: timedelta = timedelta(hours=1),
    include_sub: bool = True,
    include_org: bool = True,
    include_modules: bool = True,
) -> str:
    now = datetime.now(timezone.utc)
    payload: dict = {
        "email": "user@example.com",
        "name": "Test User",
        "role": role,
        "iss": issuer if issuer is not None else JWT_ISSUER,
        "aud": aud if aud is not None else [JWT_AUDIENCE],
        "type": token_type,
        "iat": int(now.timestamp()),
        "exp": int((now + exp_delta).timestamp()),
        "jti": str(uuid.uuid4()),
    }
    if include_sub:
        payload["sub"] = sub
    if include_org:
        payload["org_id"] = org_id
    if include_modules:
        payload["modules"] = modules if modules is not None else ["sites"]
    return jwt.encode(payload, secret or JWT_SECRET, algorithm="HS256")


def auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def auth_cookie(token: str) -> dict[str, str]:
    return {"wcb_access": token}


VALID_PAYLOAD = {
    "brand_name": "WorldCashbox",
    "phone": {"e164": "+74232799759", "display": "+7 (423) 2-799-759"},
    "email": "vl@worldcashbox.ru",
    "address": {
        "region": "Приморский край",
        "locality": "Владивосток",
        "street": "ул. Толстого 32а",
        "office": "офис 308",
    },
    "footer": {"contact_copy": "WorldCashbox contact"},
}
