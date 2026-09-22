"""Slice 08 SBIS machine auth and taxonomy gate unit tests (no DB)."""

from __future__ import annotations

import hmac

from app.config import Settings
from app.security import (
    MACHINE_SBIS_SUB,
    Permission,
    authenticate_sbis_machine_token,
)
from app.services.sites import SitesService


def _sbis_settings(secret: str = "sbis-sync-secret-with-at-least-32-chars!!") -> Settings:
    return Settings(
        app_env="test",
        database_url="postgresql+psycopg://sites:sites@localhost:5434/wcb_sites_test",
        office_jwt_secret="test-sites-secret",
        office_jwt_issuer="https://office.test.local",
        office_jwt_audience="sites",
        cors_origins="http://localhost:3010",
        sbis_sync_secret=secret,
        sbis_sync_org_id="wcb",
        sbis_sync_site_key="worldcashbox",
        release_delivery_secret="release-secret-with-at-least-32-characters!",
        preview_delivery_secret="preview-secret-with-at-least-32-characters!",
        release_catalog_delivery_secret="catalog-secret-with-at-least-32-characters!",
    )


def test_sbis_machine_auth_fail_closed_and_scoped():
    settings = _sbis_settings()
    assert authenticate_sbis_machine_token("wrong", settings) is None
    assert authenticate_sbis_machine_token("short", settings) is None

    principal = authenticate_sbis_machine_token(settings.sbis_sync_secret, settings)
    assert principal is not None
    assert principal.sub == MACHINE_SBIS_SUB
    assert principal.is_sbis_machine is True
    assert Permission.EDIT in principal.permissions
    assert Permission.PUBLISH not in principal.permissions
    assert Permission.ROLLBACK not in principal.permissions

    wrong = ("x" * len(settings.sbis_sync_secret)).encode()
    expected = settings.sbis_sync_secret.encode()
    assert not hmac.compare_digest(wrong, expected)
    assert authenticate_sbis_machine_token(wrong.decode(), settings) is None


def test_sbis_machine_auth_requires_configured_secret():
    settings = _sbis_settings(secret="")
    assert (
        authenticate_sbis_machine_token(
            "anything-long-enough-to-look-like-secret!!", settings
        )
        is None
    )


def test_sbis_secret_must_differ_from_delivery_secrets():
    with __import__("pytest").raises(RuntimeError, match="SBIS_SYNC_SECRET"):
        Settings(
            app_env="test",
            database_url="postgresql+psycopg://sites:sites@localhost:5434/wcb_sites_test",
            office_jwt_secret="test-sites-secret",
            office_jwt_issuer="https://office.test.local",
            office_jwt_audience="sites",
            cors_origins="http://localhost:3010",
            sbis_sync_secret="shared-secret-with-at-least-32-characters!",
            release_delivery_secret="shared-secret-with-at-least-32-characters!",
            preview_delivery_secret="preview-secret-with-at-least-32-characters!",
            release_catalog_delivery_secret="catalog-secret-with-at-least-32-characters!",
        ).validate_runtime_safety()


def test_taxonomy_pairs_helper_accepts_category_and_subcategory():
    service = SitesService.__new__(SitesService)
    pairs = service._taxonomy_category_pairs(
        {
            "categories": [
                {
                    "id": "equipment",
                    "subcategories": [{"id": "pos"}, {"id": "printers"}],
                },
                {"id": "software", "subcategories": []},
            ]
        }
    )
    assert ("equipment", None) in pairs
    assert ("equipment", "pos") in pairs
    assert ("equipment", "printers") in pairs
    assert ("software", None) in pairs
    assert ("equipment", "missing") not in pairs
