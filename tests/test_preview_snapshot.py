from __future__ import annotations

import copy
import uuid

import pytest
from sqlalchemy import select

from app.checksum import payload_checksum
from app.models import PreviewSnapshot
from app.seed import PAGE_HOME_DEFAULT_PAYLOAD
from app.services.sites import ServiceError, SitesService


def test_preview_is_immutable_copy_of_selected_revision(seeded_db, db_session):
    service = SitesService(db_session)
    _, _, _, head = service.get_page_home_entry("wcb", "worldcashbox")
    original_payload = copy.deepcopy(head.payload)
    preview = service.create_page_home_preview(
        org_id="wcb", site_key="worldcashbox", actor_sub="editor-a",
        revision_id=head.id, renderer_build="a" * 40, request_id="test-preview",
    )
    assert preview.snapshot["revision_id"] == str(head.id)
    assert preview.snapshot["payload"] == PAGE_HOME_DEFAULT_PAYLOAD
    assert preview.snapshot["payload_checksum"] == payload_checksum(original_payload)
    assert preview.snapshot["baseline"]["renderer_build"] == "a" * 40
    without_checksum = {k: v for k, v in preview.snapshot.items() if k != "snapshot_checksum"}
    assert preview.snapshot["snapshot_checksum"] == payload_checksum(without_checksum)
    assert preview.snapshot_checksum == payload_checksum(preview.snapshot)
    assert db_session.scalar(select(PreviewSnapshot).where(PreviewSnapshot.id == preview.id))

    changed = copy.deepcopy(original_payload)
    changed["hero"]["lead"] = "Новый текст"
    service.create_page_home_revision(
        org_id="wcb", site_key="worldcashbox", actor_sub="editor-b",
        base_revision_id=head.id, payload=changed, request_id="test-revision",
    )
    db_session.refresh(preview)
    assert preview.snapshot["payload"] == original_payload


def test_preview_is_tenant_and_entry_scoped(seeded_db, db_session):
    service = SitesService(db_session)
    _, _, _, head = service.get_page_home_entry("wcb", "worldcashbox")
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
