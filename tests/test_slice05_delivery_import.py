from __future__ import annotations

import copy
import io
import json
import uuid
from datetime import datetime, timezone

import pytest
from PIL import Image
from sqlalchemy import func, select

from app.models import Entry, MediaAsset, MediaVariant, MediaVersion, ObservedDeployment, Release, ReleaseItem, Revision
from app.seed import PAGE_HOME_DEFAULT_PAYLOAD
from app.services.legacy_import import LegacyImportError, LegacySiteImporter
from tests.conftest import auth_header, make_token


class ImportStorage:
    def __init__(self) -> None:
        self.private = {}
        self.public = {}

    def put_private(self, *, key, body, media_type):
        self.private[key] = body

    def put_public(self, *, key, body, media_type):
        self.public[key] = body

    def public_url(self, *, key):
        return f"https://media.test/{key}"


def _png() -> bytes:
    output = io.BytesIO()
    Image.new("RGB", (32, 16), (10, 30, 70)).save(output, format="PNG")
    return output.getvalue()


def _ready_ref(db, seeded_db):
    site_id = uuid.UUID(seeded_db["site_id"])
    asset = MediaAsset(org_id="wcb", site_id=site_id, title="shared", created_by="test")
    db.add(asset)
    db.flush()
    version = MediaVersion(
        org_id="wcb", site_id=site_id, asset_id=asset.id, sha256="1" * 64,
        byte_size=20, media_type="image/png", width=32, height=16,
        original_key="original/shared", created_by="test",
    )
    db.add(version)
    db.flush()
    db.add(MediaVariant(
        org_id="wcb", site_id=site_id, version_id=version.id, name="lg",
        sha256="2" * 64, byte_size=12, media_type="image/webp",
        width=32, height=16, object_key="variants/shared/lg.webp",
    ))
    db.commit()
    return {"asset_id": str(asset.id), "version_id": str(version.id), "variant": "lg"}


def _create_bundle_content(client, db, seeded_db):
    ref = _ready_ref(db, seeded_db)
    headers = auth_header(make_token(role="manager"))
    home = copy.deepcopy(PAGE_HOME_DEFAULT_PAYLOAD)
    home["hero"]["media"] = {
        "left": {**ref, "alt": "left"},
        "right": {**ref, "alt": "right"},
    }
    home_response = client.post(
        "/api/v1/sites/worldcashbox/entries/home-v2/revisions",
        headers=headers, json={"base_revision_id": None, "payload": home},
    )
    assert home_response.status_code == 200, home_response.text
    promotion_ids = []
    for legacy_id, order in ((8, 2), (3, 1)):
        payload = {
            "id": legacy_id, "title": f"Promo {legacy_id}", "description": "Description",
            "date": "2026-01-01T00:00:00Z", "validUntil": "2026-12-31T00:00:00Z",
            "badge": "NEW", "image": f"/images/{legacy_id}.png",
            "productName": "", "order": order, "media": {**ref, "alt": "promo"},
        }
        response = client.post(
            "/api/v1/sites/worldcashbox/promotions",
            headers=headers, json={"base_revision_id": None, "payload": payload},
        )
        assert response.status_code == 200, response.text
        promotion_ids.append(response.json()["id"])
    return home_response.json()["id"], promotion_ids


def test_bundle_release_deduplicates_assets_and_rolls_back(client, db_session, seeded_db):
    home_id, promotion_ids = _create_bundle_content(client, db_session, seeded_db)
    response = client.post(
        "/api/v1/sites/worldcashbox/releases",
        headers=auth_header(make_token()),
        json={
            "home_revision_id": home_id,
            "promotion_revision_ids": promotion_ids,
            "expected_observed_release_id": None,
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["revision_id"] == home_id
    assert [item["revision_id"] for item in body["items"]] == [home_id, *promotion_ids]
    release = db_session.get(Release, uuid.UUID(body["id"]))
    assert [item["entry_key"] for item in release.snapshot["entries"]] == [
        "route:/", "promotion:8", "promotion:3"
    ]
    assert len(release.snapshot["assets"]) == 1
    assert set(release.snapshot["assets"][0]) == {
        "asset_id", "version_id", "variant", "media_type", "width", "height",
        "byte_size", "sha256", "url",
    }
    assert db_session.scalar(select(func.count()).select_from(ReleaseItem)) == 3

    release.status = "succeeded"
    release.observed_at = datetime.now(timezone.utc)
    db_session.add(ObservedDeployment(
        org_id=release.org_id, site_id=release.site_id, environment=release.environment,
        release_id=release.id, manifest_checksum=release.manifest_checksum,
        observed_at=release.observed_at,
    ))
    db_session.commit()
    rollback = client.post(
        f"/api/v1/sites/worldcashbox/releases/{release.id}/rollback",
        headers=auth_header(make_token()),
        json={"expected_observed_release_id": str(release.id)},
    )
    assert rollback.status_code == 200, rollback.text
    restored = db_session.get(Release, uuid.UUID(rollback.json()["id"]))
    assert restored.snapshot["entries"] == release.snapshot["entries"]
    assert restored.snapshot["assets"] == release.snapshot["assets"]


def test_legacy_release_contract_still_returns_revision_and_items(client):
    revision = client.get(
        "/api/v1/sites/worldcashbox/entries/home",
        headers=auth_header(make_token()),
    ).json()["current_revision"]["id"]
    response = client.post(
        "/api/v1/sites/worldcashbox/releases",
        headers=auth_header(make_token()),
        json={"revision_id": revision, "expected_observed_release_id": None},
    )
    assert response.status_code == 200
    assert response.json()["revision_id"] == revision
    assert response.json()["items"] == [{
        "content_type": "page.home", "schema_version": 1,
        "entry_key": "route:/", "revision_id": revision,
    }]


def test_import_dry_run_idempotency_and_inventory_drift(tmp_path, db_session, seeded_db):
    root = tmp_path / "legacy"
    (root / "data").mkdir(parents=True)
    (root / "public" / "images").mkdir(parents=True)
    image = _png()
    (root / "public" / "images" / "shared.png").write_bytes(image)
    promotions = [{
        "id": 7, "title": "Legacy", "description": "Imported",
        "date": "2026-01-01T00:00:00Z", "validUntil": "2026-12-31T00:00:00Z",
        "badge": "SALE", "image": "/images/shared.png", "productName": "",
    }]
    (root / "data" / "promotions.json").write_text(
        json.dumps(promotions), encoding="utf-8"
    )
    storage = ImportStorage()
    importer = LegacySiteImporter(db_session, storage)
    before = db_session.scalar(select(func.count()).select_from(MediaAsset))
    dry = importer.run(
        org_id="wcb", site_key="worldcashbox", source_root=root,
        hero_left="public/images/shared.png", hero_right="/images/shared.png",
        actor_sub="import-test", dry_run=True,
    )
    assert dry["dry_run"] is True
    assert db_session.scalar(select(func.count()).select_from(MediaAsset)) == before
    expected = {row["path"]: row["sha256"] for row in dry["inventory"]}

    first = importer.run(
        org_id="wcb", site_key="worldcashbox", source_root=root,
        hero_left="public/images/shared.png", hero_right="/images/shared.png",
        actor_sub="import-test", expected_inventory=expected,
    )
    assert first["media"] == {"created": 1, "reused": 0}
    counts = (
        db_session.scalar(select(func.count()).select_from(MediaAsset)),
        db_session.scalar(select(func.count()).select_from(Entry)),
        db_session.scalar(select(func.count()).select_from(Revision)),
    )
    second = importer.run(
        org_id="wcb", site_key="worldcashbox", source_root=root,
        hero_left="public/images/shared.png", hero_right="/images/shared.png",
        actor_sub="import-test", expected_inventory=expected,
    )
    assert second["media"] == {"created": 0, "reused": 1}
    assert counts == (
        db_session.scalar(select(func.count()).select_from(MediaAsset)),
        db_session.scalar(select(func.count()).select_from(Entry)),
        db_session.scalar(select(func.count()).select_from(Revision)),
    )

    (root / "public" / "images" / "shared.png").write_bytes(image + b"drift")
    with pytest.raises(LegacyImportError, match="drifted"):
        importer.run(
            org_id="wcb", site_key="worldcashbox", source_root=root,
            hero_left="public/images/shared.png", hero_right="/images/shared.png",
            actor_sub="import-test", dry_run=True, expected_inventory=expected,
        )


def test_import_placeholder_missing_media_keeps_hero_required(tmp_path, db_session, seeded_db):
    root = tmp_path / "legacy"
    (root / "data").mkdir(parents=True)
    (root / "public" / "images").mkdir(parents=True)
    image = _png()
    (root / "public" / "images" / "shared.png").write_bytes(image)
    promotions = [
        {
            "id": 1, "title": "Keep", "description": "Has image",
            "date": "2026-01-01T00:00:00Z", "validUntil": "2026-12-31T00:00:00Z",
            "badge": "SALE", "image": "/images/shared.png", "productName": "",
        },
        {
            "id": 2, "title": "Stub", "description": "Lost banner",
            "date": "2026-01-01T00:00:00Z", "validUntil": "2026-12-31T00:00:00Z",
            "badge": "SALE", "image": "/images/missing.png", "productName": "",
        },
    ]
    (root / "data" / "promotions.json").write_text(json.dumps(promotions), encoding="utf-8")
    importer = LegacySiteImporter(db_session, ImportStorage())

    with pytest.raises(LegacyImportError, match="missing"):
        importer.run(
            org_id="wcb", site_key="worldcashbox", source_root=root,
            hero_left="public/images/shared.png", hero_right="/images/shared.png",
            actor_sub="import-test", dry_run=True,
        )

    dry = importer.run(
        org_id="wcb", site_key="worldcashbox", source_root=root,
        hero_left="public/images/shared.png", hero_right="/images/shared.png",
        actor_sub="import-test", dry_run=True, placeholder_missing_media=True,
    )
    assert dry["placeholder_missing_media"] is True
    assert dry["placeholder_promotions"] == [{
        "id": 2, "title": "Stub", "image": "/images/missing.png",
        "relative_path": "public/images/missing.png",
        "reason": "missing_source_image_placeholder",
        "placeholder": "wcb-import/placeholders/missing-banner.png",
    }]
    # home entry already seeded without a revision; two promotions are new
    assert dry["entries"]["created"] == 2
    assert dry["entries"]["unchanged"] == 1
    assert dry["revisions"]["created"] == 3
    assert any(
        row["path"] == "wcb-import/placeholders/missing-banner.png"
        for row in dry["inventory"]
    )

    real = importer.run(
        org_id="wcb", site_key="worldcashbox", source_root=root,
        hero_left="public/images/shared.png", hero_right="/images/shared.png",
        actor_sub="import-test", placeholder_missing_media=True,
    )
    assert real["entries"]["created"] == 2
    assert real["media"]["created"] == 2  # shared.png + placeholder

    with pytest.raises(LegacyImportError, match="missing"):
        importer.run(
            org_id="wcb", site_key="worldcashbox", source_root=root,
            hero_left="public/images/absent-left.png", hero_right="/images/shared.png",
            actor_sub="import-test", dry_run=True, placeholder_missing_media=True,
        )
