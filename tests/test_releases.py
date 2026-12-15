from __future__ import annotations

import copy
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, func, inspect, select, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.orm.attributes import flag_modified

from app.checksum import payload_checksum
from app.models import (
    AuditEvent,
    ContentType,
    Entry,
    ObservedDeployment,
    OutboxEvent,
    Release,
    ReleaseItem,
    Revision,
    SiteRef,
)
from app.seed import PAGE_HOME_DEFAULT_PAYLOAD
from app.services.sites import ServiceError, SitesService
from tests.conftest import TEST_DB_URL, auth_header, make_token
from tests.db_guard import require_destructive_reset_confirmation

ROOT = Path(__file__).resolve().parents[1]
RELEASES = "/api/v1/sites/worldcashbox/releases"
DEPLOYMENT = "/api/v1/sites/worldcashbox/deployment"


def _home_revision_id(client) -> str:
    response = client.get(
        "/api/v1/sites/worldcashbox/entries/home",
        headers=auth_header(make_token()),
    )
    assert response.status_code == 200
    return response.json()["current_revision"]["id"]


def _create_release(client, revision_id: str, *, expected=None, role="admin"):
    return client.post(
        RELEASES,
        headers=auth_header(make_token(role=role)),
        json={
            "revision_id": revision_id,
            "expected_observed_release_id": expected,
        },
    )


def _mark_succeeded_and_observe(db_session, release: Release) -> ObservedDeployment:
    release.status = "succeeded"
    release.observed_at = datetime.now(timezone.utc)
    stream = getattr(release, "stream", "content") or "content"
    observed = db_session.get(
        ObservedDeployment,
        (release.org_id, release.site_id, release.environment, stream),
    )
    if observed is None:
        observed = ObservedDeployment(
            org_id=release.org_id,
            site_id=release.site_id,
            environment=release.environment,
            stream=stream,
            release_id=release.id,
            manifest_checksum=release.manifest_checksum,
            observed_at=release.observed_at,
        )
        db_session.add(observed)
    else:
        observed.release_id = release.id
        observed.manifest_checksum = release.manifest_checksum
        observed.observed_at = release.observed_at
    db_session.commit()
    db_session.refresh(release)
    return observed


def test_migration_upgrade_downgrade_upgrade(prepared_database):
    require_destructive_reset_confirmation(raw_url=TEST_DB_URL, explicit_confirm=True)
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", TEST_DB_URL)

    engine = create_engine(TEST_DB_URL, future=True)
    try:
        command.downgrade(cfg, "0005_preview_snapshots")
        insp = inspect(engine)
        assert "releases" not in insp.get_table_names()
        assert "outbox_events" not in insp.get_table_names()
        assert "observed_deployments" not in insp.get_table_names()
        assert "release_items" not in insp.get_table_names()

        command.upgrade(cfg, "head")
        insp = inspect(engine)
        assert "releases" in insp.get_table_names()
        assert "release_items" in insp.get_table_names()
        assert "outbox_events" in insp.get_table_names()
        assert "observed_deployments" in insp.get_table_names()
        entry_uniques = {
            tuple(constraint["column_names"])
            for constraint in insp.get_unique_constraints("entries")
        }
        assert ("org_id", "site_id", "id") in entry_uniques
    finally:
        command.upgrade(cfg, "head")
        engine.dispose()


def test_release_item_outbox_audit_created_atomically(client, db_session):
    revision_id = _home_revision_id(client)
    response = _create_release(client, revision_id)
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "queued"
    assert body["number"] == 1
    assert body["rollback_of_id"] is None
    assert body["revision_id"] == revision_id

    release = db_session.get(Release, uuid.UUID(body["id"]))
    assert release is not None
    item = db_session.scalar(
        select(ReleaseItem).where(ReleaseItem.release_id == release.id)
    )
    outbox = db_session.scalar(
        select(OutboxEvent).where(OutboxEvent.aggregate_id == release.id)
    )
    audit = db_session.scalar(
        select(AuditEvent).where(
            AuditEvent.entity_id == str(release.id),
            AuditEvent.action == "release.create",
        )
    )
    assert item is not None
    assert item.revision_id == uuid.UUID(revision_id)
    assert outbox is not None
    assert outbox.topic == "release.deliver"
    assert outbox.status == "pending"
    assert outbox.delivery_key == f"release.deliver:{release.id}"
    assert audit is not None
    assert "payload" not in audit.metadata_json
    assert audit.metadata_json["revision_id"] == revision_id
    assert audit.metadata_json["release_number"] == 1
    assert audit.metadata_json["manifest_checksum"] == release.manifest_checksum

    without_checksum = {
        key: value for key, value in release.snapshot.items() if key != "manifest_checksum"
    }
    assert release.manifest_checksum == payload_checksum(without_checksum)
    assert release.snapshot["manifest_checksum"] == release.manifest_checksum
    assert release.snapshot["entries"][0]["entry_key"] == "route:/"
    assert release.snapshot["entries"][0]["content_type"] == "page.home"


def test_release_snapshot_immutable_after_new_draft(client, db_session):
    revision_id = _home_revision_id(client)
    created = _create_release(client, revision_id)
    assert created.status_code == 200
    release_id = uuid.UUID(created.json()["id"])
    original_snapshot = copy.deepcopy(
        db_session.get(Release, release_id).snapshot
    )

    changed = copy.deepcopy(PAGE_HOME_DEFAULT_PAYLOAD)
    changed["hero"]["lead"] = "Изменённый lead после release"
    save = client.post(
        "/api/v1/sites/worldcashbox/entries/home/revisions",
        headers=auth_header(make_token(role="manager")),
        json={"base_revision_id": revision_id, "payload": changed},
    )
    assert save.status_code == 200

    db_session.expire_all()
    release = db_session.get(Release, release_id)
    assert release.snapshot == original_snapshot
    assert release.snapshot["entries"][0]["payload"] == PAGE_HOME_DEFAULT_PAYLOAD


def test_manager_can_publish_but_cannot_rollback(client, db_session):
    revision_id = _home_revision_id(client)
    denied = _create_release(client, revision_id, role="viewer")
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "permission_forbidden"

    created = _create_release(client, revision_id, role="manager")
    assert created.status_code == 200
    release = db_session.get(Release, uuid.UUID(created.json()["id"]))
    _mark_succeeded_and_observe(db_session, release)

    rollback = client.post(
        f"{RELEASES}/{release.id}/rollback",
        headers=auth_header(make_token(role="manager")),
        json={"expected_observed_release_id": str(release.id)},
    )
    assert rollback.status_code == 403
    assert rollback.json()["error"]["code"] == "permission_forbidden"


def test_cross_org_revision_returns_404(client, db_session):
    revision_id = _home_revision_id(client)
    before = db_session.scalar(select(func.count()).select_from(Release))
    response = client.post(
        RELEASES,
        headers=auth_header(make_token(org_id="other-org")),
        json={"revision_id": revision_id, "expected_observed_release_id": None},
    )
    assert response.status_code == 404
    assert db_session.scalar(select(func.count()).select_from(Release)) == before


def test_revision_from_other_site_or_entry_rejected(client, db_session, seeded_db):
    other_site = SiteRef(
        id=uuid.uuid4(),
        org_id="wcb",
        site_key="other-site",
        name="Other",
        origins={},
        active=True,
    )
    db_session.add(other_site)
    db_session.flush()
    content_type = ContentType(
        id=uuid.uuid4(),
        org_id="wcb",
        site_id=other_site.id,
        key="page.home",
        schema_version=1,
        json_schema={"type": "object"},
        ui_schema={},
        active=True,
    )
    db_session.add(content_type)
    db_session.flush()
    entry = Entry(
        id=uuid.uuid4(),
        org_id="wcb",
        site_id=other_site.id,
        content_type_id=content_type.id,
        entry_key="route:/",
    )
    db_session.add(entry)
    db_session.flush()
    foreign_revision = Revision(
        id=uuid.uuid4(),
        org_id="wcb",
        entry_id=entry.id,
        number=1,
        payload=PAGE_HOME_DEFAULT_PAYLOAD,
        payload_checksum=payload_checksum(PAGE_HOME_DEFAULT_PAYLOAD),
        base_revision_id=None,
        created_by="seed",
    )
    db_session.add(foreign_revision)
    db_session.commit()

    response = _create_release(client, str(foreign_revision.id))
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "revision_not_found"

    settings_revision = uuid.UUID(seeded_db["revision_id"])
    response = _create_release(client, str(settings_revision))
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "revision_not_found"


def test_checksum_and_schema_mismatch_block_release(client, db_session):
    revision_id = uuid.UUID(_home_revision_id(client))
    revision = db_session.get(Revision, revision_id)
    assert revision is not None
    revision.payload_checksum = "sha256:" + ("0" * 64)
    db_session.commit()

    response = _create_release(client, str(revision_id))
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "revision_checksum_mismatch"

    revision.payload = {"hero": {"broken": True}}
    revision.payload_checksum = payload_checksum(revision.payload)
    db_session.commit()
    response = _create_release(client, str(revision_id))
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "revision_schema_mismatch"


def test_observed_optimistic_conflict_returns_409(client, db_session):
    revision_id = _home_revision_id(client)
    first = _create_release(client, revision_id)
    assert first.status_code == 200
    release = db_session.get(Release, uuid.UUID(first.json()["id"]))
    _mark_succeeded_and_observe(db_session, release)

    conflict = _create_release(client, revision_id, expected=None)
    assert conflict.status_code == 409
    body = conflict.json()["error"]
    assert body["code"] == "deployment_conflict"
    assert body["details"]["expected"] is None
    assert body["details"]["actual"] == str(release.id)

    ok = _create_release(client, revision_id, expected=str(release.id))
    assert ok.status_code == 200


def test_concurrent_release_numbers_are_unique_and_sequential(
    prepared_database, seeded_db
):
    from app.db import engine

    SessionFactory = sessionmaker(
        bind=engine, autoflush=False, autocommit=False, future=True
    )
    revision_id = uuid.UUID(seeded_db["page_home_revision_id"])
    barrier = threading.Barrier(2)
    outcomes: list[tuple[int, int | None, str | None]] = []
    lock = threading.Lock()

    def worker(label: str) -> None:
        db = SessionFactory()
        try:
            service = SitesService(db)
            barrier.wait(timeout=10)
            try:
                release, _ = service.create_page_home_release(
                    org_id="wcb",
                    site_key="worldcashbox",
                    actor_sub=f"publisher-{label}",
                    revision_id=revision_id,
                    expected_observed_release_id=None,
                    request_id=f"req-{label}",
                )
                with lock:
                    outcomes.append((200, release.number, str(release.id)))
            except ServiceError as exc:
                with lock:
                    outcomes.append((exc.status_code, None, exc.code))
        finally:
            db.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(worker, "A"), pool.submit(worker, "B")]
        for future in as_completed(futures):
            future.result(timeout=30)

    assert sorted(status for status, _, _ in outcomes) == [200, 200], outcomes
    numbers = sorted(number for _, number, _ in outcomes if number is not None)
    assert numbers == [1, 2]

    verify = SessionFactory()
    try:
        releases = list(
            verify.scalars(select(Release).order_by(Release.number.asc())).all()
        )
        assert [item.number for item in releases] == [1, 2]
        outbox_count = verify.scalar(select(func.count()).select_from(OutboxEvent))
        assert outbox_count == 2
    finally:
        verify.close()


def test_rollback_creates_new_release_without_mutating_old(client, db_session):
    revision_id = _home_revision_id(client)
    first = _create_release(client, revision_id)
    assert first.status_code == 200
    first_id = uuid.UUID(first.json()["id"])
    first_release = db_session.get(Release, first_id)
    original_snapshot = copy.deepcopy(first_release.snapshot)
    original_checksum = first_release.manifest_checksum
    _mark_succeeded_and_observe(db_session, first_release)

    rollback = client.post(
        f"{RELEASES}/{first_id}/rollback",
        headers=auth_header(make_token()),
        json={"expected_observed_release_id": str(first_id)},
    )
    assert rollback.status_code == 200
    body = rollback.json()
    assert body["id"] != str(first_id)
    assert body["number"] == 2
    assert body["status"] == "queued"
    assert body["rollback_of_id"] == str(first_id)
    assert body["revision_id"] == revision_id

    db_session.expire_all()
    old = db_session.get(Release, first_id)
    assert old.status == "succeeded"
    assert old.snapshot == original_snapshot
    assert old.manifest_checksum == original_checksum
    assert old.rollback_of_id is None

    new_release = db_session.get(Release, uuid.UUID(body["id"]))
    assert new_release.snapshot["entries"] == original_snapshot["entries"]
    assert new_release.snapshot["release_id"] == body["id"]
    assert new_release.snapshot["release_number"] == 2
    audit = db_session.scalar(
        select(AuditEvent).where(
            AuditEvent.entity_id == body["id"],
            AuditEvent.action == "release.rollback",
        )
    )
    assert audit is not None
    assert audit.metadata_json["rollback_of_id"] == str(first_id)
    outbox = db_session.scalar(
        select(OutboxEvent).where(OutboxEvent.aggregate_id == new_release.id)
    )
    assert outbox is not None and outbox.topic == "release.deliver"


def test_rollback_foreign_tenant_or_site_forbidden(client, db_session):
    revision_id = _home_revision_id(client)
    created = _create_release(client, revision_id)
    release = db_session.get(Release, uuid.UUID(created.json()["id"]))
    _mark_succeeded_and_observe(db_session, release)

    foreign = client.post(
        f"{RELEASES}/{release.id}/rollback",
        headers=auth_header(make_token(org_id="other-org")),
        json={"expected_observed_release_id": str(release.id)},
    )
    assert foreign.status_code == 404

    missing = client.post(
        f"/api/v1/sites/missing/releases/{release.id}/rollback",
        headers=auth_header(make_token()),
        json={"expected_observed_release_id": str(release.id)},
    )
    assert missing.status_code == 404


def test_failed_transaction_leaves_no_orphan_release_or_outbox(
    client, db_session, monkeypatch
):
    revision_id = uuid.UUID(_home_revision_id(client))
    before_releases = db_session.scalar(select(func.count()).select_from(Release))
    before_outbox = db_session.scalar(select(func.count()).select_from(OutboxEvent))
    before_audit = db_session.scalar(select(func.count()).select_from(AuditEvent))

    service = SitesService(db_session)

    def boom(*args, **kwargs):
        raise RuntimeError("forced failure")

    monkeypatch.setattr(service.audit, "create", boom)
    with pytest.raises(RuntimeError, match="forced failure"):
        service.create_page_home_release(
            org_id="wcb",
            site_key="worldcashbox",
            actor_sub="admin",
            revision_id=revision_id,
            expected_observed_release_id=None,
            request_id="fail-tx",
        )

    db_session.expire_all()
    assert db_session.scalar(select(func.count()).select_from(Release)) == before_releases
    assert db_session.scalar(select(func.count()).select_from(OutboxEvent)) == before_outbox
    assert db_session.scalar(select(func.count()).select_from(AuditEvent)) == before_audit
    assert db_session.scalar(select(func.count()).select_from(ReleaseItem)) == 0


def test_releases_and_deployment_are_tenant_scoped(client, db_session):
    revision_id = _home_revision_id(client)
    created = _create_release(client, revision_id)
    assert created.status_code == 200

    foreign_list = client.get(
        RELEASES, headers=auth_header(make_token(org_id="other-org"))
    )
    assert foreign_list.status_code == 404

    foreign_deployment = client.get(
        DEPLOYMENT, headers=auth_header(make_token(org_id="other-org"))
    )
    assert foreign_deployment.status_code == 404

    own_list = client.get(RELEASES, headers=auth_header(make_token()))
    assert own_list.status_code == 200
    assert len(own_list.json()) == 1
    assert own_list.json()[0]["id"] == created.json()["id"]

    deployment = client.get(DEPLOYMENT, headers=auth_header(make_token()))
    assert deployment.status_code == 200
    body = deployment.json()
    assert body["environment"] == "production"
    assert body["desired"]["id"] == created.json()["id"]
    assert body["desired"]["status"] == "queued"
    assert body["observed"] is None
    assert body["sync_state"] == "pending"


def _counts(db_session) -> dict[str, int]:
    return {
        "releases": db_session.scalar(select(func.count()).select_from(Release)),
        "items": db_session.scalar(select(func.count()).select_from(ReleaseItem)),
        "outbox": db_session.scalar(select(func.count()).select_from(OutboxEvent)),
        "audit": db_session.scalar(select(func.count()).select_from(AuditEvent)),
    }


def _prepare_succeeded_target(client, db_session) -> Release:
    revision_id = _home_revision_id(client)
    observed = db_session.scalar(select(ObservedDeployment).limit(1))
    expected = str(observed.release_id) if observed is not None else None
    created = _create_release(client, revision_id, expected=expected)
    assert created.status_code == 200, created.text
    release = db_session.get(Release, uuid.UUID(created.json()["id"]))
    assert release is not None
    _mark_succeeded_and_observe(db_session, release)
    return release


def _assert_rollback_snapshot_rejected(client, db_session, release: Release) -> None:
    before = _counts(db_session)
    response = client.post(
        f"{RELEASES}/{release.id}/rollback",
        headers=auth_header(make_token()),
        json={"expected_observed_release_id": str(release.id)},
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "release_snapshot_invalid"
    db_session.expire_all()
    assert _counts(db_session) == before


def test_rollback_rejects_tampered_manifest_checksum(client, db_session):
    release = _prepare_succeeded_target(client, db_session)
    release.manifest_checksum = "sha256:" + ("a" * 64)
    flag_modified(release, "manifest_checksum")
    db_session.commit()
    _assert_rollback_snapshot_rejected(client, db_session, release)


def test_rollback_rejects_tampered_embedded_checksum(client, db_session):
    release = _prepare_succeeded_target(client, db_session)
    snapshot = copy.deepcopy(release.snapshot)
    snapshot["manifest_checksum"] = "sha256:" + ("b" * 64)
    release.snapshot = snapshot
    flag_modified(release, "snapshot")
    db_session.commit()
    _assert_rollback_snapshot_rejected(client, db_session, release)


def test_rollback_rejects_wrong_renderer_site_or_environment(client, db_session):
    cases = [
        ("renderer_contract", "other@1"),
        ("site_key", "other-site"),
        ("environment", "preview"),
        ("org_id", "other-org"),
    ]
    for field, value in cases:
        release = _prepare_succeeded_target(client, db_session)
        snapshot = copy.deepcopy(release.snapshot)
        snapshot[field] = value
        without = {k: v for k, v in snapshot.items() if k != "manifest_checksum"}
        checksum = payload_checksum(without)
        snapshot["manifest_checksum"] = checksum
        release.snapshot = snapshot
        release.manifest_checksum = checksum
        flag_modified(release, "snapshot")
        db_session.commit()
        _assert_rollback_snapshot_rejected(client, db_session, release)


def test_rollback_rejects_substituted_revision_id(client, db_session):
    release = _prepare_succeeded_target(client, db_session)
    snapshot = copy.deepcopy(release.snapshot)
    snapshot["entries"][0]["revision_id"] = str(uuid.uuid4())
    without = {k: v for k, v in snapshot.items() if k != "manifest_checksum"}
    checksum = payload_checksum(without)
    snapshot["manifest_checksum"] = checksum
    release.snapshot = snapshot
    release.manifest_checksum = checksum
    flag_modified(release, "snapshot")
    db_session.commit()
    _assert_rollback_snapshot_rejected(client, db_session, release)


def test_rollback_rejects_wrong_payload_checksum(client, db_session):
    release = _prepare_succeeded_target(client, db_session)
    snapshot = copy.deepcopy(release.snapshot)
    snapshot["entries"][0]["payload_checksum"] = "sha256:" + ("c" * 64)
    without = {k: v for k, v in snapshot.items() if k != "manifest_checksum"}
    checksum = payload_checksum(without)
    snapshot["manifest_checksum"] = checksum
    release.snapshot = snapshot
    release.manifest_checksum = checksum
    flag_modified(release, "snapshot")
    db_session.commit()
    _assert_rollback_snapshot_rejected(client, db_session, release)


def test_rollback_rejects_schema_invalid_payload(client, db_session):
    release = _prepare_succeeded_target(client, db_session)
    snapshot = copy.deepcopy(release.snapshot)
    snapshot["entries"][0]["payload"] = {"hero": {"broken": True}}
    snapshot["entries"][0]["payload_checksum"] = payload_checksum(
        snapshot["entries"][0]["payload"]
    )
    without = {k: v for k, v in snapshot.items() if k != "manifest_checksum"}
    checksum = payload_checksum(without)
    snapshot["manifest_checksum"] = checksum
    release.snapshot = snapshot
    release.manifest_checksum = checksum
    flag_modified(release, "snapshot")
    db_session.commit()
    _assert_rollback_snapshot_rejected(client, db_session, release)
