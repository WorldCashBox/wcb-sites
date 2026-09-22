from __future__ import annotations

import copy
import uuid

from sqlalchemy import select

from app.models import (
    AuditEvent,
    ContentType,
    MediaAsset,
    MediaVariant,
    MediaVersion,
    SiteRef,
)
from app.seed import PAGE_HOME_DEFAULT_PAYLOAD, seed
from tests.conftest import auth_header, make_token


HEADERS = auth_header(make_token(role="manager"))
HOME_V2 = "/api/v1/sites/worldcashbox/entries/home-v2"
PROMOTIONS = "/api/v1/sites/worldcashbox/promotions"


def _ready_media(db_session, seeded_db):
    site_id = uuid.UUID(seeded_db["site_id"])
    asset = MediaAsset(
        org_id="wcb", site_id=site_id, title="Ready image", created_by="test"
    )
    db_session.add(asset)
    db_session.flush()
    version = MediaVersion(
        org_id="wcb", site_id=site_id, asset_id=asset.id, sha256="a" * 64,
        byte_size=100, media_type="image/png", width=100, height=50,
        original_key=f"originals/{asset.id}", created_by="test",
    )
    db_session.add(version)
    db_session.flush()
    variant = MediaVariant(
        org_id="wcb", site_id=site_id, version_id=version.id, name="lg",
        sha256="b" * 64, byte_size=80, media_type="image/webp",
        width=100, height=50, object_key=f"variants/{version.id}/lg.webp",
    )
    db_session.add(variant)
    db_session.commit()
    return {
        "asset_id": str(asset.id), "version_id": str(version.id),
        "variant": "lg", "alt": "Кассовое оборудование",
    }


def test_seed_registers_immutable_home_v2_and_promotion(db_session, seeded_db):
    first = dict(seeded_db)
    second = seed(db_session)
    db_session.commit()
    assert first["page_home_v2_content_type_id"] == second["page_home_v2_content_type_id"]
    assert first["promotion_content_type_id"] == second["promotion_content_type_id"]
    versions = list(db_session.scalars(
        select(ContentType.schema_version).where(ContentType.key == "page.home")
        .order_by(ContentType.schema_version)
    ))
    assert versions == [1, 2]


def test_home_v2_initial_revision_requires_ready_same_site_media(
    client, db_session, seeded_db
):
    entry = client.get(HOME_V2, headers=HEADERS)
    assert entry.status_code == 200
    assert entry.json()["current_revision"] is None

    payload = copy.deepcopy(PAGE_HOME_DEFAULT_PAYLOAD)
    missing = {
        "asset_id": str(uuid.uuid4()), "version_id": str(uuid.uuid4()),
        "variant": "lg", "alt": "Hero",
    }
    payload["hero"]["media"] = {"left": missing, "right": missing}
    rejected = client.post(
        f"{HOME_V2}/revisions", headers=HEADERS,
        json={"base_revision_id": None, "payload": payload},
    )
    assert rejected.status_code == 422
    assert rejected.json()["error"]["code"] == "media_reference_not_ready"

    media = _ready_media(db_session, seeded_db)
    payload["hero"]["media"] = {
        "left": media,
        "right": {**media, "alt": "POS-система"},
    }
    created = client.post(
        f"{HOME_V2}/revisions", headers=HEADERS,
        json={"base_revision_id": None, "payload": payload},
    )
    assert created.status_code == 200, created.text
    assert created.json()["number"] == 1

    conflict = client.post(
        f"{HOME_V2}/revisions", headers=HEADERS,
        json={"base_revision_id": None, "payload": payload},
    )
    assert conflict.status_code == 409


def test_promotions_create_update_list_and_archive_with_concurrency(
    client, db_session, seeded_db
):
    media = _ready_media(db_session, seeded_db)
    payload = {
        "id": 42,
        "title": "Акция",
        "description": "Описание акции",
        "date": "2026-01-09T00:00:00.000Z",
        "validUntil": "2026-12-31T00:00:00.000Z",
        "badge": "ВЫГОДНО",
        "image": "/images/legacy.png",
        "productName": "",
        "order": 7,
        "media": {**media, "alt": "Акционное предложение"},
    }
    created = client.post(
        PROMOTIONS, headers=HEADERS,
        json={"base_revision_id": None, "payload": payload},
    )
    assert created.status_code == 200, created.text
    revision = created.json()

    listing = client.get(PROMOTIONS, headers=HEADERS)
    assert listing.status_code == 200
    assert [item["entry_key"] for item in listing.json()] == ["promotion:42"]

    changed = copy.deepcopy(payload)
    changed["title"] = "Новая акция"
    updated = client.post(
        f"{PROMOTIONS}/42/revisions", headers=HEADERS,
        json={"base_revision_id": revision["id"], "payload": changed},
    )
    assert updated.status_code == 200
    stale_archive = client.post(
        f"{PROMOTIONS}/42/archive", headers=HEADERS,
        json={"expected_revision_id": revision["id"]},
    )
    assert stale_archive.status_code == 409

    archived = client.post(
        f"{PROMOTIONS}/42/archive", headers=HEADERS,
        json={"expected_revision_id": updated.json()["id"]},
    )
    assert archived.status_code == 200
    assert client.get(PROMOTIONS, headers=HEADERS).json() == []
    assert db_session.scalar(
        select(AuditEvent).where(
            AuditEvent.action == "entry.archive",
            AuditEvent.entity_id == archived.json()["id"],
        )
    ) is not None


def test_promotion_rejects_id_mismatch_and_cross_site_media(
    client, db_session, seeded_db
):
    media = _ready_media(db_session, seeded_db)
    payload = {
        "id": 2, "title": "Акция", "description": "Описание",
        "date": "2026-01-09T00:00:00.000Z",
        "validUntil": "2026-12-31T00:00:00.000Z", "badge": "NEW",
        "image": "/legacy.png", "productName": "", "order": 1, "media": media,
    }
    response = client.post(
        f"{PROMOTIONS}/1/revisions", headers=HEADERS,
        json={"base_revision_id": None, "payload": payload},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "promotion_id_mismatch"

    foreign_site = SiteRef(
        org_id="other-org", site_key="foreign", name="Foreign", origins={},
        active=True,
    )
    db_session.add(foreign_site)
    db_session.flush()
    foreign_asset = MediaAsset(
        org_id="other-org", site_id=foreign_site.id,
        title="Foreign", created_by="test",
    )
    db_session.add(foreign_asset)
    db_session.flush()
    foreign_version = MediaVersion(
        org_id="other-org", site_id=foreign_site.id, asset_id=foreign_asset.id,
        sha256="c" * 64, byte_size=10, media_type="image/png",
        width=10, height=10, original_key="foreign/original", created_by="test",
    )
    db_session.add(foreign_version)
    db_session.flush()
    db_session.add(MediaVariant(
        org_id="other-org", site_id=foreign_site.id, version_id=foreign_version.id,
        name="lg", sha256="d" * 64, byte_size=10, media_type="image/webp",
        width=10, height=10, object_key="foreign/lg.webp",
    ))
    db_session.commit()
    payload["id"] = 1
    payload["media"] = {
        "asset_id": str(foreign_asset.id),
        "version_id": str(foreign_version.id),
        "variant": "lg",
        "alt": "Foreign",
    }
    cross_tenant = client.post(
        f"{PROMOTIONS}/1/revisions", headers=HEADERS,
        json={"base_revision_id": None, "payload": payload},
    )
    assert cross_tenant.status_code == 422
    assert cross_tenant.json()["error"]["code"] == "media_reference_not_ready"
