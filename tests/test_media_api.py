from __future__ import annotations

import hashlib
import io
import uuid
from datetime import datetime, timedelta, timezone

import jwt

import pytest
from PIL import Image, PngImagePlugin
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError

from app.config import Settings
from app.deps import media_storage, settings_dep
from app.integrations.media_storage import MediaStorageError, UploadTarget
from app.models import MediaAsset, MediaUploadSession, MediaVersion
from tests.conftest import JWT_ISSUER, JWT_SECRET, auth_header, make_token


class FakeMediaStorage:
    def __init__(self) -> None:
        self.private: dict[str, bytes] = {}
        self.public: dict[str, bytes] = {}
        self.fail_load = False

    def create_upload_target(self, *, key, media_type, sha256, expires_seconds):
        return UploadTarget(f"https://upload.test/{key}", {"Content-Type": media_type})

    def load_private(self, *, key, max_bytes):
        if self.fail_load:
            raise MediaStorageError("offline")
        if key not in self.private:
            raise MediaStorageError("missing")
        return self.private[key][:max_bytes + 1]

    def put_private(self, *, key, body, media_type):
        self.private[key] = body

    def put_public(self, *, key, body, media_type):
        self.public[key] = body

    def public_url(self, *, key):
        return f"https://media.test/{key}"


def _png_bytes(width=100, height=50) -> bytes:
    output = io.BytesIO()
    metadata = PngImagePlugin.PngInfo()
    metadata.add_text("private", "must-not-survive")
    Image.new("RGB", (width, height), (20, 80, 140)).save(
        output, format="PNG", pnginfo=metadata
    )
    return output.getvalue()


@pytest.fixture()
def media_client(client):
    fake = FakeMediaStorage()
    settings = Settings(
        office_jwt_secret=JWT_SECRET,
        office_jwt_issuer=JWT_ISSUER,
        media_public_base_url="https://media.test",
        media_max_upload_bytes=1024 * 1024,
    )
    client.app.dependency_overrides[media_storage] = lambda: fake
    client.app.dependency_overrides[settings_dep] = lambda: settings
    try:
        yield client, fake
    finally:
        client.app.dependency_overrides.clear()


def _create_intent(client, body: bytes, *, sha256: str | None = None, media_type="image/png"):
    return client.post(
        "/api/v1/sites/worldcashbox/media/uploads",
        headers=auth_header(make_token(role="manager")),
        json={
            "filename": "hero.png",
            "media_type": media_type,
            "byte_size": len(body),
            "sha256": sha256 or hashlib.sha256(body).hexdigest(),
            "title": "Hero",
        },
    )


def test_upload_complete_is_idempotent_and_creates_safe_variants(media_client):
    client, storage = media_client
    body = _png_bytes()
    intent = _create_intent(client, body)
    assert intent.status_code == 200, intent.text
    payload = intent.json()
    original_key = payload["upload_url"].removeprefix("https://upload.test/")
    storage.private[original_key] = body

    url = f"/api/v1/sites/worldcashbox/media/uploads/{payload['session_id']}/complete"
    first = client.post(url, headers=auth_header(make_token(role="manager")))
    assert first.status_code == 200, first.text
    result = first.json()
    assert result["media_type"] == "image/png"
    assert (result["width"], result["height"]) == (100, 50)
    assert len(result["variants"]) == 3
    assert {(item["width"], item["height"]) for item in result["variants"]} == {(100, 50)}
    assert all(item["media_type"] == "image/webp" for item in result["variants"])
    assert all(url.startswith("https://media.test/variants/") for url in (item["url"] for item in result["variants"]))
    assert len(storage.public) == 3
    for variant in storage.public.values():
        with Image.open(io.BytesIO(variant)) as image:
            assert image.format == "WEBP"
            assert image.info.get("private") is None

    second = client.post(url, headers=auth_header(make_token(role="manager")))
    assert second.status_code == 200
    assert second.json()["id"] == result["id"]
    assert len(storage.public) == 3

    listing = client.get(
        "/api/v1/sites/worldcashbox/media",
        headers=auth_header(make_token(role="viewer")),
    )
    assert listing.status_code == 200
    assert listing.json()[0]["id"] == payload["asset_id"]


def test_checksum_mismatch_is_terminal(media_client, db_session):
    client, storage = media_client
    body = _png_bytes()
    intent = _create_intent(client, body, sha256="0" * 64)
    assert intent.status_code == 200
    payload = intent.json()
    key = payload["upload_url"].removeprefix("https://upload.test/")
    storage.private[key] = body
    url = f"/api/v1/sites/worldcashbox/media/uploads/{payload['session_id']}/complete"

    response = client.post(url, headers=auth_header(make_token(role="manager")))
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "media_checksum_mismatch"
    db_session.expire_all()
    session = db_session.get(MediaUploadSession, uuid.UUID(payload["session_id"]))
    assert session is not None and session.status == "failed"
    assert session.version_id is None

    retry = client.post(url, headers=auth_header(make_token(role="manager")))
    assert retry.status_code == 409
    assert retry.json()["error"]["code"] == "media_upload_failed"


def test_storage_read_failure_is_retryable(media_client, db_session):
    client, storage = media_client
    body = _png_bytes()
    intent = _create_intent(client, body)
    payload = intent.json()
    storage.fail_load = True
    response = client.post(
        f"/api/v1/sites/worldcashbox/media/uploads/{payload['session_id']}/complete",
        headers=auth_header(make_token(role="manager")),
    )
    assert response.status_code == 503
    db_session.expire_all()
    session = db_session.get(MediaUploadSession, uuid.UUID(payload["session_id"]))
    assert session is not None and session.status == "pending"


def test_svg_is_rejected_before_storage(media_client):
    client, _ = media_client
    body = b"<svg xmlns='http://www.w3.org/2000/svg'/>"
    response = _create_intent(client, body, media_type="image/svg+xml")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "media_type_not_allowed"


def test_decoded_mime_spoof_is_rejected(media_client):
    client, storage = media_client
    output = io.BytesIO()
    Image.new("RGB", (2, 2)).save(output, format="JPEG")
    body = output.getvalue()
    intent = _create_intent(client, body, media_type="image/png")
    payload = intent.json()
    key = payload["upload_url"].removeprefix("https://upload.test/")
    storage.private[key] = body
    response = client.post(
        f"/api/v1/sites/worldcashbox/media/uploads/{payload['session_id']}/complete",
        headers=auth_header(make_token(role="manager")),
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "media_type_mismatch"


def test_cross_tenant_media_version_fk_is_rejected(db_session, seeded_db):
    asset = MediaAsset(
        org_id="wcb", site_id=uuid.UUID(seeded_db["site_id"]),
        title="Asset", created_by="test",
    )
    db_session.add(asset)
    db_session.flush()
    version = MediaVersion(
        org_id="other-org", site_id=asset.site_id, asset_id=asset.id,
        sha256="a" * 64, byte_size=1, media_type="image/png",
        width=1, height=1, original_key="originals/a", created_by="test",
    )
    db_session.add(version)
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_media_migration_has_composite_tenant_constraints(db_session):
    inspector = inspect(db_session.bind)
    expected_foreign_keys = {
        "media_assets": {"fk_media_assets_site_org"},
        "media_versions": {"fk_media_versions_asset_org_site"},
        "media_variants": {"fk_media_variants_version_org_site"},
        "media_upload_sessions": {
            "fk_media_upload_sessions_asset_org_site",
            "fk_media_upload_sessions_version_org_site",
        },
    }
    for table, names in expected_foreign_keys.items():
        actual = {item["name"] for item in inspector.get_foreign_keys(table)}
        assert names <= actual
        for item in inspector.get_foreign_keys(table):
            if item["name"] in names:
                assert item["constrained_columns"][:2] == ["org_id", "site_id"]

    version_uniques = {item["name"] for item in inspector.get_unique_constraints("media_versions")}
    variant_uniques = {item["name"] for item in inspector.get_unique_constraints("media_variants")}
    session_uniques = {item["name"] for item in inspector.get_unique_constraints("media_upload_sessions")}
    assert "uq_media_versions_asset_sha" in version_uniques
    assert "uq_media_variants_version_name" in variant_uniques
    assert "uq_media_upload_sessions_asset_sha" in session_uniques


def test_office_catalog_upload_uses_the_same_media_library(media_client):
    client, storage = media_client
    body = _png_bytes()
    path = "/api/v1/sites/worldcashbox/media/catalog-upload"
    office_manager = auth_header(make_token(role="manager", modules=["products"], token_type="catalog-editor"))
    uploaded = client.post(
        path, params={"filename": "test.png"}, content=body,
        headers={**office_manager, "Content-Type": "image/png"},
    )
    assert uploaded.status_code == 200, uploaded.text
    result = uploaded.json()
    assert result["sha256"] == hashlib.sha256(body).hexdigest()
    assert len(result["variants"]) == 3
    assert len(storage.private) == 1
    listing = client.get("/api/v1/sites/worldcashbox/media", headers=auth_header(make_token()))
    assert listing.json()[0]["id"] == result["asset_id"]
    assert listing.json()[0]["versions"][0]["id"] == result["id"]

    repeated = client.post(
        path, params={"filename": "another.png"}, content=body,
        headers={**office_manager, "Content-Type": "image/png"},
    )
    assert repeated.status_code == 200, repeated.text
    assert repeated.json()["id"] != result["id"]
    assert len(storage.private) == 1
    assert len(storage.public) == 6


def test_office_directory_resolves_product_images(media_client):
    client, _ = media_client
    base = "/api/v1/sites/worldcashbox"
    headers = auth_header(make_token(role="manager"))
    uploaded = client.post(
        base + "/media/catalog-upload", params={"filename": "POS.png"}, content=_png_bytes(),
        headers={**headers, "Content-Type": "image/png"},
    )
    assert uploaded.status_code == 200, uploaded.text
    photo = uploaded.json()

    def create_product(product_id, **fields):
        saved = client.post(base + "/products", headers=headers, json={"payload": {
            "id": product_id, "name": product_id, "category": "equipment",
            "description": "Catalog product", "features": [], "gallery": [], **fields,
        }})
        assert saved.status_code == 200, saved.text

    create_product("office-primary", image="/images/old.png", gallery=[{
        "asset_id": photo["asset_id"], "version_id": photo["id"], "variant": "lg", "alt": "POS",
    }])
    create_product("office-legacy", images=["/images/legacy.png"])
    create_product("office-no-photo", image="//example.org/tracker")
    now = datetime.now(timezone.utc)
    token = jwt.encode({
        "iss": JWT_ISSUER, "aud": "wcb-sites-catalog-directory", "sub": "office-product-directory",
        "org_id": "wcb", "site_key": "worldcashbox", "type": "catalog-directory",
        "iat": now, "exp": now + timedelta(minutes=1),
    }, JWT_SECRET, algorithm="HS256")
    directory = client.get(base + "/catalog/office-directory", headers=auth_header(token))
    assert directory.status_code == 200, directory.text
    urls = {row["entry_key"]: row["image_url"] for row in directory.json()}
    assert urls["product:office-primary"] == next(v["url"] for v in photo["variants"] if v["name"] == "lg")
    assert urls["product:office-legacy"] == "https://worldcashbox.ru/images/legacy.png"
    assert urls["product:office-no-photo"] is None
