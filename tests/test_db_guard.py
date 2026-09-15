from __future__ import annotations

import pytest

from tests.db_guard import (
    UnsafeTestDatabaseError,
    assert_disposable_test_database,
    derive_admin_url,
    require_destructive_reset_confirmation,
    resolve_admin_url,
)


def test_accepts_disposable_test_url():
    parsed = assert_disposable_test_database(
        "postgresql+psycopg://sites:sites@localhost:5434/wcb_sites_test"
    )
    assert parsed.database == "wcb_sites_test"
    assert parsed.host == "localhost"
    assert parsed.admin_url.endswith("/postgres")


def test_rejects_production_database_name():
    with pytest.raises(UnsafeTestDatabaseError, match="_test"):
        assert_disposable_test_database(
            "postgresql+psycopg://sites:sites@localhost:5434/wcb_sites"
        )


def test_rejects_forbidden_database_name_even_with_suffix_pattern():
    with pytest.raises(UnsafeTestDatabaseError, match="forbidden token"):
        assert_disposable_test_database(
            "postgresql+psycopg://u:p@localhost:5434/production_test"
        )
    with pytest.raises(UnsafeTestDatabaseError, match="forbidden token"):
        assert_disposable_test_database(
            "postgresql+psycopg://u:p@localhost:5434/prod_app_test"
        )


def test_rejects_production_without_test_suffix():
    with pytest.raises(UnsafeTestDatabaseError, match="_test"):
        assert_disposable_test_database(
            "postgresql+psycopg://u:p@localhost:5434/production"
        )


def test_rejects_production_like_host():
    with pytest.raises(UnsafeTestDatabaseError, match="production-like"):
        assert_disposable_test_database(
            "postgresql+psycopg://u:p@db.prod.worldcashbox.ru:5432/app_test"
        )


def test_rejects_sqlite():
    with pytest.raises(UnsafeTestDatabaseError):
        assert_disposable_test_database("sqlite+pysqlite:///./tmp_test.db")


def test_rejects_empty_database_name():
    with pytest.raises(UnsafeTestDatabaseError, match="missing"):
        assert_disposable_test_database("postgresql+psycopg://sites:sites@localhost:5434")


def test_destructive_reset_requires_confirmation():
    url = "postgresql+psycopg://sites:sites@localhost:5434/wcb_sites_test"
    with pytest.raises(UnsafeTestDatabaseError, match="Destructive test reset refused"):
        require_destructive_reset_confirmation(
            raw_url=url,
            confirm_env_value="",
            explicit_confirm=False,
        )
    parsed = require_destructive_reset_confirmation(
        raw_url=url,
        confirm_env_value="1",
        explicit_confirm=False,
    )
    assert parsed.database == "wcb_sites_test"
    parsed2 = require_destructive_reset_confirmation(
        raw_url=url,
        confirm_env_value="",
        explicit_confirm=True,
    )
    assert parsed2.database == "wcb_sites_test"


def test_admin_url_derived_from_test_url():
    url = assert_disposable_test_database(
        "postgresql+psycopg://sites:secret@dbhost:5555/wcb_sites_test"
    ).url
    admin = derive_admin_url(url)
    assert "dbhost" in admin
    assert admin.endswith("/postgres")
    assert "wcb_sites_test" not in admin.split("/")[-1] or admin.endswith("/postgres")


def test_admin_override_must_match_host():
    test_url = "postgresql+psycopg://sites:sites@localhost:5434/wcb_sites_test"
    with pytest.raises(UnsafeTestDatabaseError, match="host must match"):
        resolve_admin_url(
            test_url,
            "postgresql+psycopg://sites:sites@other-host:5434/postgres",
        )
    resolved = resolve_admin_url(
        test_url,
        "postgresql+psycopg://sites:sites@localhost:5434/postgres",
    )
    assert "localhost" in resolved
