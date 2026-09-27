from __future__ import annotations

import copy
import uuid

import pytest
from sqlalchemy import select

from app.checksum import payload_checksum
from app.models import MediaAsset, MediaVariant, MediaVersion, PreviewSnapshot
from app.seed import PAGE_HOME_DEFAULT_PAYLOAD
from app.services.sites import ServiceError, SitesService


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
        "object_key": variant.object_key,
    }


def _create_home_v2_head(service: SitesService, db_session, seeded_db):
    media = _ready_media(db_session, seeded_db)
    payload = copy.deepcopy(PAGE_HOME_DEFAULT_PAYLOAD)
    payload["hero"]["media"] = {
        "left": media,
        "right": {**media, "alt": "POS-система"},
    }
    revision = service.create_page_home_v2_revision(
        org_id="wcb",
        site_key="worldcashbox",
        actor_sub="editor-a",
        base_revision_id=None,
        payload=payload,
        request_id="seed-home-v2",
    )
    return revision, media


def test_preview_is_immutable_copy_of_selected_revision(seeded_db, db_session):
    service = SitesService(db_session)
    head, media = _create_home_v2_head(service, db_session, seeded_db)
    original_payload = copy.deepcopy(head.payload)
    preview = service.create_page_home_preview(
        org_id="wcb", site_key="worldcashbox", actor_sub="editor-a",
        revision_id=head.id, renderer_build="a" * 40, request_id="test-preview",
    )
    assert preview.snapshot["revision_id"] == str(head.id)
    assert preview.snapshot["renderer_contract"] == "worldcashbox@2"
    public_hero = preview.snapshot["payload"]["hero"]
    assert public_hero["lead"] == original_payload["hero"]["lead"]
    assert public_hero["media"]["left"]["src"] == (
        f"https://media.test/{media['object_key']}"
    )
    assert "asset_id" not in public_hero["media"]["left"]
    assert preview.snapshot["payload_checksum"] == payload_checksum(
        preview.snapshot["payload"]
    )
    assert preview.snapshot["baseline"]["renderer_build"] == "a" * 40
    without_checksum = {k: v for k, v in preview.snapshot.items() if k != "snapshot_checksum"}
    assert preview.snapshot["snapshot_checksum"] == payload_checksum(without_checksum)
    assert preview.snapshot_checksum == payload_checksum(preview.snapshot)
    assert db_session.scalar(select(PreviewSnapshot).where(PreviewSnapshot.id == preview.id))

    changed = copy.deepcopy(original_payload)
    changed["hero"]["lead"] = "Новый текст"
    service.create_page_home_v2_revision(
        org_id="wcb", site_key="worldcashbox", actor_sub="editor-b",
        base_revision_id=head.id, payload=changed, request_id="test-revision",
    )
    db_session.refresh(preview)
    assert preview.snapshot["payload"]["hero"]["lead"] == original_payload["hero"]["lead"]


def test_preview_is_tenant_and_entry_scoped(seeded_db, db_session):
    service = SitesService(db_session)
    head, _ = _create_home_v2_head(service, db_session, seeded_db)
    for org, site, revision in [
        ("other", "worldcashbox", head.id),
        ("wcb", "other", head.id),
        ("wcb", "worldcashbox", uuid.uuid4()),
    ]:
        with pytest.raises(ServiceError) as error:
            service.create_page_home_preview(
                org_id=org, site_key=site, actor_sub="editor",
                revision_id=revision, renderer_build="a" * 40,
                request_id="test-denied",
            )
        assert error.value.status_code == 404
