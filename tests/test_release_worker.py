from __future__ import annotations

import threading
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from alembic import command
from alembic.config import Config
from pathlib import Path
from sqlalchemy import create_engine, func, inspect, select, text
from sqlalchemy.orm import sessionmaker

from app.config import Settings
from app.integrations.release_delivery import ReleaseDeliveryClient
from app.models import (
    RELEASE_MAX_ATTEMPTS_PER_EVENT,
    RELEASE_RETRY_DELAYS_SECONDS,
    AuditEvent,
    DeliveryAttempt,
    ObservedDeployment,
    OutboxEvent,
    Release,
    release_delivery_key,
)
from app.services.release_worker import ReleaseWorker
from app.services.sites import SitesService
from tests.conftest import TEST_DB_URL, auth_header, make_token
from tests.db_guard import require_destructive_reset_confirmation

ROOT = Path(__file__).resolve().parents[1]
RELEASE_SECRET = "release-secret-value-with-32b-min!!"
PREVIEW_SECRET = "preview-secret-value-with-32b-min!!"


class FakeClock:
    def __init__(self, start: datetime | None = None) -> None:
        # Stay ahead of PostgreSQL server now() used for OutboxEvent.available_at.
        self.now = start or (datetime.now(timezone.utc) + timedelta(minutes=5))

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: int) -> None:
        self.now = self.now + timedelta(seconds=seconds)


def _worker_settings() -> Settings:
    return Settings(
        _env_file=None,
        office_jwt_secret="test-sites-secret",
        office_jwt_issuer="https://office.test.local",
        office_jwt_audience="sites",
        office_url="https://office.test.local",
        preview_site_origin="https://worldcashbox.ru",
        preview_delivery_secret=PREVIEW_SECRET,
        release_site_origin="https://worldcashbox.ru",
        release_delivery_secret=RELEASE_SECRET,
        release_delivery_timeout_seconds=2.0,
        release_worker_lease_seconds=30,
        release_worker_poll_seconds=0.1,
        cors_origins="http://localhost:3010",
        database_url=TEST_DB_URL,
    )


def _create_queued_release(db_session, seeded_db) -> Release:
    service = SitesService(db_session)
    release, _ = service.create_page_home_release(
        org_id="wcb",
        site_key="worldcashbox",
        actor_sub="publisher",
        revision_id=uuid.UUID(seeded_db["page_home_revision_id"]),
        expected_observed_release_id=None,
        request_id="req-create",
    )
    return release


def _outbox_for(db_session, release_id: uuid.UUID) -> OutboxEvent:
    event = db_session.scalar(
        select(OutboxEvent)
        .where(OutboxEvent.aggregate_id == release_id)
        .order_by(OutboxEvent.created_at.desc())
    )
    assert event is not None
    return event


def _success_transport(release: Release):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(
                200,
                json={
                    "release_id": str(release.id),
                    "manifest_checksum": release.manifest_checksum,
                    "applied_at": "2026-09-20T12:00:01Z",
                    "replay": False,
                },
            )
        return httpx.Response(404, json={"error": "missing"})

    return httpx.MockTransport(handler)


def test_migration_0007_upgrade_downgrade_upgrade(prepared_database):
    require_destructive_reset_confirmation(raw_url=TEST_DB_URL, explicit_confirm=True)
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", TEST_DB_URL)
    engine = create_engine(TEST_DB_URL, future=True)
    try:
        command.downgrade(cfg, "0006_release_outbox")
        insp = inspect(engine)
        assert "delivery_attempts" not in insp.get_table_names()
        command.upgrade(cfg, "head")
        insp = inspect(engine)
        assert "delivery_attempts" in insp.get_table_names()
        cols = {column["name"] for column in insp.get_columns("outbox_events")}
        assert "lease_expires_at" in cols
    finally:
        command.upgrade(cfg, "head")
        engine.dispose()


def test_two_workers_do_not_claim_same_event(prepared_database, seeded_db):
    from app.db import engine

    SessionFactory = sessionmaker(
        bind=engine, autoflush=False, autocommit=False, future=True
    )
    setup = SessionFactory()
    try:
        release = _create_queued_release(setup, seeded_db)
        release_id = release.id
    finally:
        setup.close()

    barrier = threading.Barrier(2)
    outcomes: list[uuid.UUID | None] = []
    lock = threading.Lock()
    settings = _worker_settings()

    def worker() -> None:
        db = SessionFactory()
        try:
            client = ReleaseDeliveryClient(
                settings, transport=_success_transport_by_id(db, release_id)
            )
            w = ReleaseWorker(db, settings, client)
            barrier.wait(timeout=10)
            claimed = w.claim_next()
            with lock:
                outcomes.append(claimed[0].id if claimed else None)
            if claimed:
                db.rollback()
        finally:
            db.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(worker), pool.submit(worker)]
        for future in as_completed(futures):
            future.result(timeout=30)

    claimed_ids = [item for item in outcomes if item is not None]
    assert len(claimed_ids) == 1
    assert outcomes.count(None) == 1


def _success_transport_by_id(db_session, release_id: uuid.UUID):
    release = db_session.get(Release, release_id)
    assert release is not None
    return _success_transport(release)


def test_stale_claimed_event_is_reclaimed_and_fresh_is_not(db_session, seeded_db):
    clock = FakeClock()
    settings = _worker_settings()
    release = _create_queued_release(db_session, seeded_db)
    event = _outbox_for(db_session, release.id)
    client = ReleaseDeliveryClient(settings, transport=_success_transport(release))
    worker = ReleaseWorker(db_session, settings, client, clock=clock)

    first = worker.claim_next()
    assert first is not None
    claimed_event, _, attempt, _ = first
    assert claimed_event.status == "claimed"
    assert attempt.status == "delivering"
    lease_expires = claimed_event.lease_expires_at
    assert lease_expires is not None

    # Fresh lease must not be stolen.
    other = ReleaseWorker(db_session, settings, client, clock=clock)
    assert other.claim_next() is None

    # Expire lease and reclaim.
    clock.now = lease_expires + timedelta(seconds=1)
    reclaimed = worker.claim_next()
    assert reclaimed is not None
    event2, _, attempt2, _ = reclaimed
    assert event2.id == event.id
    assert attempt2.attempt == 2
    stale = db_session.scalar(
        select(DeliveryAttempt).where(DeliveryAttempt.id == attempt.id)
    )
    assert stale is not None
    assert stale.status == "unknown"
    assert stale.error_code == "lease_expired"
    db_session.rollback()


def test_available_at_is_respected(db_session, seeded_db):
    clock = FakeClock()
    settings = _worker_settings()
    release = _create_queued_release(db_session, seeded_db)
    event = _outbox_for(db_session, release.id)
    event.available_at = clock.now + timedelta(seconds=60)
    db_session.commit()
    client = ReleaseDeliveryClient(settings, transport=_success_transport(release))
    worker = ReleaseWorker(db_session, settings, client, clock=clock)
    assert worker.claim_next() is None
    clock.advance(60)
    assert worker.claim_next() is not None
    db_session.rollback()


def test_matching_acknowledgement_marks_success_and_observed(db_session, seeded_db):
    clock = FakeClock()
    settings = _worker_settings()
    release = _create_queued_release(db_session, seeded_db)
    client = ReleaseDeliveryClient(settings, transport=_success_transport(release))
    worker = ReleaseWorker(db_session, settings, client, clock=clock)
    assert worker.process_one() is True

    db_session.expire_all()
    release = db_session.get(Release, release.id)
    event = _outbox_for(db_session, release.id)
    attempt = db_session.scalar(select(DeliveryAttempt))
    observed = db_session.get(
        ObservedDeployment, (release.org_id, release.site_id, release.environment, "content")
    )
    audit = db_session.scalar(
        select(AuditEvent).where(AuditEvent.action == "release.deliver")
    )
    assert release.status == "succeeded"
    assert release.observed_at is not None
    assert event.status == "completed"
    assert event.completed_at is not None
    assert attempt.status == "succeeded"
    assert observed is not None
    assert observed.release_id == release.id
    assert observed.manifest_checksum == release.manifest_checksum
    assert audit is not None
    assert "payload" not in audit.metadata_json
    assert "secret" not in str(audit.metadata_json).lower()
    assert "snapshot" not in audit.metadata_json


def test_mismatched_ack_does_not_succeed(db_session, seeded_db):
    clock = FakeClock()
    settings = _worker_settings()
    release = _create_queued_release(db_session, seeded_db)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "release_id": str(release.id),
                "manifest_checksum": "sha256:" + ("0" * 64),
                "applied_at": "2026-09-20T12:00:01Z",
                "replay": False,
            },
        )

    client = ReleaseDeliveryClient(settings, transport=httpx.MockTransport(handler))
    worker = ReleaseWorker(db_session, settings, client, clock=clock)
    worker.process_one()
    db_session.expire_all()
    release = db_session.get(Release, release.id)
    attempt = db_session.scalar(select(DeliveryAttempt))
    assert release.status == "delivering"
    assert attempt.status == "failed"
    assert attempt.error_code == "release_bad_acknowledgement"
    assert db_session.get(
        ObservedDeployment, (release.org_id, release.site_id, release.environment, "content")
    ) is None


def test_timeout_marks_unknown_and_schedules_retry(db_session, seeded_db):
    clock = FakeClock()
    settings = _worker_settings()
    release = _create_queued_release(db_session, seeded_db)

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timeout")

    client = ReleaseDeliveryClient(settings, transport=httpx.MockTransport(handler))
    worker = ReleaseWorker(db_session, settings, client, clock=clock)
    worker.process_one()
    db_session.expire_all()
    release = db_session.get(Release, release.id)
    event = _outbox_for(db_session, release.id)
    attempt = db_session.scalar(select(DeliveryAttempt))
    assert release.status == "unknown"
    assert attempt.status == "unknown"
    assert event.status == "pending"
    assert event.available_at == clock.now + timedelta(
        seconds=RELEASE_RETRY_DELAYS_SECONDS[0]
    )


def test_unknown_matching_deployment_succeeds_without_second_post(db_session, seeded_db):
    clock = FakeClock()
    settings = _worker_settings()
    release = _create_queued_release(db_session, seeded_db)
    posts = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            posts["n"] += 1
            raise httpx.ReadTimeout("timeout")
        return httpx.Response(
            200,
            json={
                "release_id": str(release.id),
                "manifest_checksum": release.manifest_checksum,
                "observed_at": "2026-09-20T12:00:05Z",
            },
        )

    client = ReleaseDeliveryClient(settings, transport=httpx.MockTransport(handler))
    worker = ReleaseWorker(db_session, settings, client, clock=clock)
    worker.process_one()
    assert posts["n"] == 1
    clock.advance(RELEASE_RETRY_DELAYS_SECONDS[0])
    worker.process_one()
    assert posts["n"] == 1
    db_session.expire_all()
    release = db_session.get(Release, release.id)
    assert release.status == "succeeded"
    audit = db_session.scalar(
        select(AuditEvent).where(AuditEvent.action == "release.reconcile")
    )
    assert audit is not None


def test_unknown_unavailable_status_does_not_post(db_session, seeded_db):
    clock = FakeClock()
    settings = _worker_settings()
    release = _create_queued_release(db_session, seeded_db)
    posts = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            posts["n"] += 1
            raise httpx.ReadTimeout("timeout")
        return httpx.Response(503, json={"error": "down"})

    client = ReleaseDeliveryClient(settings, transport=httpx.MockTransport(handler))
    worker = ReleaseWorker(db_session, settings, client, clock=clock)
    worker.process_one()
    clock.advance(RELEASE_RETRY_DELAYS_SECONDS[0])
    worker.process_one()
    assert posts["n"] == 1
    db_session.expire_all()
    release = db_session.get(Release, release.id)
    assert release.status == "unknown"
    event = _outbox_for(db_session, release.id)
    assert event.status == "pending"
    assert event.attempts == 2


def test_unknown_different_or_absent_allows_idempotent_post(db_session, seeded_db):
    clock = FakeClock()
    settings = _worker_settings()
    release = _create_queued_release(db_session, seeded_db)
    posts = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(
                200, json={"release_id": None, "manifest_checksum": None}
            )
        posts["n"] += 1
        if posts["n"] == 1:
            raise httpx.ReadTimeout("timeout")
        return httpx.Response(
            200,
            json={
                "release_id": str(release.id),
                "manifest_checksum": release.manifest_checksum,
                "applied_at": "2026-09-20T12:01:00Z",
                "replay": True,
            },
        )

    client = ReleaseDeliveryClient(settings, transport=httpx.MockTransport(handler))
    worker = ReleaseWorker(db_session, settings, client, clock=clock)
    worker.process_one()
    clock.advance(RELEASE_RETRY_DELAYS_SECONDS[0])
    worker.process_one()
    assert posts["n"] == 2
    db_session.expire_all()
    assert db_session.get(Release, release.id).status == "succeeded"


def test_retry_schedule_and_terminal_failure(db_session, seeded_db):
    clock = FakeClock()
    settings = _worker_settings()
    release = _create_queued_release(db_session, seeded_db)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "nope"})

    client = ReleaseDeliveryClient(settings, transport=httpx.MockTransport(handler))
    worker = ReleaseWorker(db_session, settings, client, clock=clock)

    expected_delays = list(RELEASE_RETRY_DELAYS_SECONDS)
    for index in range(RELEASE_MAX_ATTEMPTS_PER_EVENT):
        worker.process_one()
        db_session.expire_all()
        event = _outbox_for(db_session, release.id)
        if index < len(expected_delays):
            assert event.status == "pending"
            assert event.available_at == clock.now + timedelta(
                seconds=expected_delays[index]
            )
            clock.advance(expected_delays[index])
        else:
            assert event.status == "failed"
            assert event.completed_at is not None

    db_session.expire_all()
    release = db_session.get(Release, release.id)
    assert release.status == "failed"
    attempts = db_session.scalars(select(DeliveryAttempt)).all()
    assert len(attempts) == RELEASE_MAX_ATTEMPTS_PER_EVENT
    audit = db_session.scalar(
        select(AuditEvent).where(AuditEvent.action == "release.fail")
    )
    assert audit is not None
    assert audit.result == "failed"


def test_manual_retry_creates_new_generation(client, db_session, seeded_db):
    clock = FakeClock()
    settings = _worker_settings()
    release = _create_queued_release(db_session, seeded_db)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "nope"})

    worker = ReleaseWorker(
        db_session,
        settings,
        ReleaseDeliveryClient(settings, transport=httpx.MockTransport(handler)),
        clock=clock,
    )
    for delay in RELEASE_RETRY_DELAYS_SECONDS:
        worker.process_one()
        clock.advance(delay)
    worker.process_one()
    db_session.expire_all()
    assert db_session.get(Release, release.id).status == "failed"

    response = client.post(
        f"/api/v1/sites/worldcashbox/releases/{release.id}/retry",
        headers=auth_header(make_token()),
    )
    assert response.status_code == 200
    assert response.json()["status"] == "queued"
    events = list(
        db_session.scalars(
            select(OutboxEvent)
            .where(OutboxEvent.aggregate_id == release.id)
            .order_by(OutboxEvent.created_at.asc())
        ).all()
    )
    assert len(events) == 2
    assert events[0].delivery_key == release_delivery_key(release.id, 1)
    assert events[0].status == "failed"
    assert events[1].delivery_key == release_delivery_key(release.id, 2)
    assert events[1].status == "pending"
    assert events[1].payload["generation"] == 2
    audit = db_session.scalar(
        select(AuditEvent).where(AuditEvent.action == "release.retry")
    )
    assert audit is not None
    assert "payload" not in audit.metadata_json


def test_concurrent_manual_retry_unique_generations(prepared_database, seeded_db):
    from app.db import engine

    SessionFactory = sessionmaker(
        bind=engine, autoflush=False, autocommit=False, future=True
    )
    setup = SessionFactory()
    try:
        release = _create_queued_release(setup, seeded_db)
        release.status = "failed"
        setup.commit()
        release_id = release.id
    finally:
        setup.close()

    barrier = threading.Barrier(2)
    results: list[tuple[int, str | None]] = []
    lock = threading.Lock()

    def worker(label: str) -> None:
        db = SessionFactory()
        try:
            service = SitesService(db)
            barrier.wait(timeout=10)
            try:
                release, _ = service.retry_release(
                    org_id="wcb",
                    site_key="worldcashbox",
                    actor_sub=f"admin-{label}",
                    release_id=release_id,
                    request_id=f"retry-{label}",
                )
                with lock:
                    results.append((200, release.status))
            except Exception as exc:  # noqa: BLE001
                code = getattr(exc, "code", type(exc).__name__)
                with lock:
                    results.append((getattr(exc, "status_code", 500), str(code)))
        finally:
            db.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(worker, "A"), pool.submit(worker, "B")]
        for future in as_completed(futures):
            future.result(timeout=30)

    assert sorted(status for status, _ in results) == [200, 409]
    verify = SessionFactory()
    try:
        keys = list(
            verify.scalars(
                select(OutboxEvent.delivery_key).where(
                    OutboxEvent.aggregate_id == release_id
                )
            ).all()
        )
        assert len(keys) == len(set(keys))
        assert release_delivery_key(release_id, 1) in keys
        active = list(
            verify.scalars(
                select(OutboxEvent).where(
                    OutboxEvent.aggregate_id == release_id,
                    OutboxEvent.status.in_(("pending", "claimed")),
                )
            ).all()
        )
        assert len(active) == 1
    finally:
        verify.close()


def test_migration_0008_upgrade_downgrade_upgrade(prepared_database):
    require_destructive_reset_confirmation(raw_url=TEST_DB_URL, explicit_confirm=True)
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", TEST_DB_URL)
    engine = create_engine(TEST_DB_URL, future=True)
    try:
        command.downgrade(cfg, "0007_delivery_attempts")
        with engine.connect() as conn:
            indexes = {
                row[0]
                for row in conn.execute(
                    text(
                        "SELECT indexname FROM pg_indexes "
                        "WHERE tablename = 'outbox_events'"
                    )
                )
            }
            assert "uq_outbox_events_active_org_aggregate_topic" not in indexes
            check = conn.execute(
                text(
                    "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                    "WHERE conname = 'ck_outbox_events_status'"
                )
            ).scalar_one()
            assert "superseded" not in check

        command.upgrade(cfg, "head")
        with engine.connect() as conn:
            indexes = {
                row[0]
                for row in conn.execute(
                    text(
                        "SELECT indexname FROM pg_indexes "
                        "WHERE tablename = 'outbox_events'"
                    )
                )
            }
            assert "uq_outbox_events_active_org_aggregate_topic" in indexes
            check = conn.execute(
                text(
                    "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                    "WHERE conname = 'ck_outbox_events_status'"
                )
            ).scalar_one()
            assert "superseded" in check
    finally:
        command.upgrade(cfg, "head")
        engine.dispose()


def test_unknown_retry_supersedes_pending_and_blocks_old_claim(
    prepared_database, seeded_db
):
    from app.db import engine
    from app.integrations.release_delivery import ReleaseAcknowledgement

    SessionFactory = sessionmaker(
        bind=engine, autoflush=False, autocommit=False, future=True
    )
    setup = SessionFactory()
    try:
        release = _create_queued_release(setup, seeded_db)
        release_id = release.id
        checksum = release.manifest_checksum
        event = _outbox_for(setup, release_id)
        event.status = "pending"
        release.status = "unknown"
        setup.commit()
        old_event_id = event.id
    finally:
        setup.close()

    service_db = SessionFactory()
    try:
        service = SitesService(service_db)
        retried, _ = service.retry_release(
            org_id="wcb",
            site_key="worldcashbox",
            actor_sub="admin-retry",
            release_id=release_id,
            request_id="retry-unknown",
        )
        assert retried.status == "queued"
    finally:
        service_db.close()

    verify = SessionFactory()
    try:
        events = list(
            verify.scalars(
                select(OutboxEvent)
                .where(OutboxEvent.aggregate_id == release_id)
                .order_by(OutboxEvent.created_at.asc())
            ).all()
        )
        assert len(events) == 2
        old_event, new_event = events
        assert old_event.id == old_event_id
        assert old_event.status == "superseded"
        assert old_event.completed_at is not None
        assert old_event.claimed_at is None
        assert old_event.lease_expires_at is None
        assert new_event.status == "pending"
        assert new_event.delivery_key == release_delivery_key(release_id, 2)
        assert new_event.payload["generation"] == 2
        assert new_event.payload["requires_reconcile"] is True

        claimable_old = verify.scalar(
            select(OutboxEvent).where(
                OutboxEvent.id == old_event_id,
                OutboxEvent.status.in_(("pending", "claimed")),
            )
        )
        assert claimable_old is None
    finally:
        verify.close()

    stale_db = SessionFactory()
    try:
        settings = _worker_settings()
        worker = ReleaseWorker(
            stale_db,
            settings,
            ReleaseDeliveryClient(
                settings, transport=httpx.MockTransport(lambda r: httpx.Response(500))
            ),
        )
        stale_event = stale_db.get(OutboxEvent, old_event_id)
        assert stale_event is not None
        stale_attempt = DeliveryAttempt(
            id=uuid.uuid4(),
            org_id=stale_event.org_id,
            release_id=release_id,
            outbox_event_id=stale_event.id,
            attempt=max(int(stale_event.attempts or 0), 1),
            request_id=str(uuid.uuid4()),
            status="delivering",
            started_at=datetime.now(timezone.utc),
        )
        stale_db.add(stale_attempt)
        stale_db.commit()
        release_row = stale_db.get(Release, release_id)
        assert release_row is not None
        worker._mark_success(
            stale_event,
            release_row,
            stale_attempt,
            ReleaseAcknowledgement(
                release_id=release_id,
                manifest_checksum=checksum,
                applied_at="2026-09-20T12:00:01Z",
                replay=False,
            ),
        )
        stale_db.expire_all()
        assert stale_db.get(OutboxEvent, old_event_id).status == "superseded"
        assert stale_db.get(Release, release_id).status == "queued"
        assert (
            stale_db.scalar(
                select(func.count())
                .select_from(ObservedDeployment)
                .where(ObservedDeployment.release_id == release_id)
            )
            == 0
        )
    finally:
        stale_db.close()

    finish_db = SessionFactory()
    try:
        settings = _worker_settings()

        def handler(request: httpx.Request) -> httpx.Response:
            if request.method == "GET":
                return httpx.Response(
                    200, json={"release_id": None, "manifest_checksum": None}
                )
            return httpx.Response(
                200,
                json={
                    "release_id": str(release_id),
                    "manifest_checksum": checksum,
                    "applied_at": "2026-09-20T12:00:01Z",
                    "replay": False,
                },
            )

        worker = ReleaseWorker(
            finish_db,
            settings,
            ReleaseDeliveryClient(settings, transport=httpx.MockTransport(handler)),
        )
        assert worker.process_one() is True
        finish_db.expire_all()
        release = finish_db.get(Release, release_id)
        events = list(
            finish_db.scalars(
                select(OutboxEvent)
                .where(OutboxEvent.aggregate_id == release_id)
                .order_by(OutboxEvent.created_at.asc())
            ).all()
        )
        assert release.status == "succeeded"
        assert events[0].status == "superseded"
        assert events[1].status == "completed"
        observed = finish_db.get(
            ObservedDeployment, (release.org_id, release.site_id, release.environment, "content")
        )
        assert observed is not None
        assert observed.release_id == release_id
    finally:
        finish_db.close()


def test_claimed_retry_supersedes_and_fences_in_flight_worker(
    prepared_database, seeded_db
):
    from app.db import engine
    from app.integrations.release_delivery import ReleaseAcknowledgement

    SessionFactory = sessionmaker(
        bind=engine, autoflush=False, autocommit=False, future=True
    )
    setup = SessionFactory()
    try:
        release = _create_queued_release(setup, seeded_db)
        release_id = release.id
        checksum = release.manifest_checksum
    finally:
        setup.close()

    worker_db = SessionFactory()
    try:
        settings = _worker_settings()
        worker = ReleaseWorker(
            worker_db,
            settings,
            ReleaseDeliveryClient(
                settings, transport=_success_transport_by_id(worker_db, release_id)
            ),
        )
        claimed = worker.claim_next()
        assert claimed is not None
        event_a, release_a, attempt_a, _ = claimed
        old_event_id = event_a.id
        old_attempt_id = attempt_a.id
        assert event_a.status == "claimed"
        assert release_a.status == "delivering"
    finally:
        worker_db.close()

    retry_db = SessionFactory()
    try:
        release_row = retry_db.get(Release, release_id)
        release_row.status = "unknown"
        retry_db.commit()
        service = SitesService(retry_db)
        retried, _ = service.retry_release(
            org_id="wcb",
            site_key="worldcashbox",
            actor_sub="admin-retry",
            release_id=release_id,
            request_id="retry-claimed",
        )
        assert retried.status == "queued"
    finally:
        retry_db.close()

    verify = SessionFactory()
    try:
        old_event = verify.get(OutboxEvent, old_event_id)
        old_attempt = verify.get(DeliveryAttempt, old_attempt_id)
        assert old_event.status == "superseded"
        assert old_event.claimed_at is None
        assert old_event.lease_expires_at is None
        assert old_event.completed_at is not None
        assert old_attempt.status == "unknown"
        assert old_attempt.error_code == "manual_retry_superseded"
        active = list(
            verify.scalars(
                select(OutboxEvent).where(
                    OutboxEvent.aggregate_id == release_id,
                    OutboxEvent.status.in_(("pending", "claimed")),
                )
            ).all()
        )
        assert len(active) == 1
        assert active[0].delivery_key == release_delivery_key(release_id, 2)
    finally:
        verify.close()

    late_db = SessionFactory()
    try:
        settings = _worker_settings()
        worker = ReleaseWorker(
            late_db,
            settings,
            ReleaseDeliveryClient(
                settings, transport=_success_transport_by_id(late_db, release_id)
            ),
        )
        event_a = late_db.get(OutboxEvent, old_event_id)
        release_a = late_db.get(Release, release_id)
        attempt_a = late_db.get(DeliveryAttempt, old_attempt_id)
        # Restore attempt to delivering to simulate a still in-flight worker.
        attempt_a.status = "delivering"
        attempt_a.error_code = None
        attempt_a.finished_at = None
        late_db.commit()
        worker._mark_success(
            event_a,
            release_a,
            attempt_a,
            ReleaseAcknowledgement(
                release_id=release_id,
                manifest_checksum=checksum,
                applied_at="2026-09-20T12:00:01Z",
                replay=False,
            ),
        )
        late_db.expire_all()
        assert late_db.get(OutboxEvent, old_event_id).status == "superseded"
        assert late_db.get(Release, release_id).status == "queued"
        assert (
            late_db.scalar(
                select(func.count())
                .select_from(ObservedDeployment)
                .where(ObservedDeployment.release_id == release_id)
            )
            == 0
        )
    finally:
        late_db.close()

    finish_db = SessionFactory()
    try:
        settings = _worker_settings()

        def handler(request: httpx.Request) -> httpx.Response:
            if request.method == "GET":
                return httpx.Response(
                    200, json={"release_id": None, "manifest_checksum": None}
                )
            return httpx.Response(
                200,
                json={
                    "release_id": str(release_id),
                    "manifest_checksum": checksum,
                    "applied_at": "2026-09-20T12:00:01Z",
                    "replay": False,
                },
            )

        worker = ReleaseWorker(
            finish_db,
            settings,
            ReleaseDeliveryClient(settings, transport=httpx.MockTransport(handler)),
        )
        assert worker.process_one() is True
        finish_db.expire_all()
        events = list(
            finish_db.scalars(
                select(OutboxEvent)
                .where(OutboxEvent.aggregate_id == release_id)
                .order_by(OutboxEvent.created_at.asc())
            ).all()
        )
        assert finish_db.get(Release, release_id).status == "succeeded"
        assert events[0].status == "superseded"
        assert events[1].status == "completed"
    finally:
        finish_db.close()


def test_partial_unique_index_rejects_two_active_outbox_events(
    prepared_database, seeded_db
):
    from app.db import engine
    from sqlalchemy.exc import IntegrityError

    SessionFactory = sessionmaker(
        bind=engine, autoflush=False, autocommit=False, future=True
    )
    db = SessionFactory()
    try:
        release = _create_queued_release(db, seeded_db)
        first = _outbox_for(db, release.id)
        assert first.status == "pending"
        second = OutboxEvent(
            id=uuid.uuid4(),
            org_id=release.org_id,
            topic=first.topic,
            aggregate_id=release.id,
            delivery_key=release_delivery_key(release.id, 99),
            payload={"generation": 99},
            status="pending",
            attempts=0,
            available_at=datetime.now(timezone.utc),
        )
        db.add(second)
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()
    finally:
        db.close()


def test_manager_can_retry_viewer_denied_and_cross_org_hidden(client, db_session, seeded_db):
    release = _create_queued_release(db_session, seeded_db)
    release.status = "failed"
    db_session.commit()

    denied = client.post(
        f"/api/v1/sites/worldcashbox/releases/{release.id}/retry",
        headers=auth_header(make_token(role="viewer")),
    )
    assert denied.status_code == 403

    foreign = client.post(
        f"/api/v1/sites/worldcashbox/releases/{release.id}/retry",
        headers=auth_header(make_token(org_id="other-org")),
    )
    assert foreign.status_code == 404

    queued = client.post(
        f"/api/v1/sites/worldcashbox/releases/{release.id}/retry",
        headers=auth_header(make_token(role="manager")),
    )
    assert queued.status_code == 200
    again = client.post(
        f"/api/v1/sites/worldcashbox/releases/{release.id}/retry",
        headers=auth_header(make_token()),
    )
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "release_retry_not_allowed"


def test_late_success_after_reclaim_cannot_corrupt_failure_path(
    prepared_database, seeded_db
):
    from app.db import engine
    from app.integrations.release_delivery import ReleaseAcknowledgement

    SessionFactory = sessionmaker(
        bind=engine, autoflush=False, autocommit=False, future=True
    )
    clock = FakeClock()
    settings = _worker_settings()

    setup = SessionFactory()
    try:
        release = _create_queued_release(setup, seeded_db)
        release_id = release.id
        checksum = release.manifest_checksum
    finally:
        setup.close()

    session_a = SessionFactory()
    session_b = SessionFactory()
    try:
        worker_a = ReleaseWorker(
            session_a,
            settings,
            ReleaseDeliveryClient(settings, transport=_success_transport_by_id(session_a, release_id)),
            clock=clock,
        )
        claimed_a = worker_a.claim_next()
        assert claimed_a is not None
        event_a, release_a, attempt_a, _ = claimed_a
        attempt_a_id = attempt_a.id
        lease_expires = event_a.lease_expires_at
        assert lease_expires is not None

        clock.now = lease_expires + timedelta(seconds=1)

        def fail_handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(500, json={"error": "nope"})

        worker_b = ReleaseWorker(
            session_b,
            settings,
            ReleaseDeliveryClient(settings, transport=httpx.MockTransport(fail_handler)),
            clock=clock,
        )
        claimed_b = worker_b.claim_next()
        assert claimed_b is not None
        event_b, release_b, attempt_b, _ = claimed_b
        assert attempt_b.attempt == 2

        worker_a._mark_success(
            event_a,
            release_a,
            attempt_a,
            ReleaseAcknowledgement(
                release_id=release_id,
                manifest_checksum=checksum,
                applied_at="2026-09-20T12:00:01Z",
                replay=False,
            ),
        )
        worker_b._mark_failed_or_retry(
            event_b, release_b, attempt_b, "release_delivery_failed"
        )
    finally:
        session_a.close()
        session_b.close()

    verify = SessionFactory()
    try:
        release = verify.get(Release, release_id)
        event = verify.scalar(
            select(OutboxEvent).where(OutboxEvent.aggregate_id == release_id)
        )
        attempt1 = verify.get(DeliveryAttempt, attempt_a_id)
        attempt2 = verify.scalar(
            select(DeliveryAttempt).where(
                DeliveryAttempt.outbox_event_id == event.id,
                DeliveryAttempt.attempt == 2,
            )
        )
        observed = verify.get(
            ObservedDeployment, (release.org_id, release.site_id, release.environment, "content")
        )
        success_audits = verify.scalar(
            select(func.count())
            .select_from(AuditEvent)
            .where(AuditEvent.action == "release.deliver")
        )
        assert release.status == "delivering"
        assert event.status == "pending"
        assert event.attempts == 2
        assert attempt1.status == "unknown"
        assert attempt1.error_code == "lease_expired"
        assert attempt2.status == "failed"
        assert attempt2.error_code == "release_delivery_failed"
        assert observed is None
        assert success_audits == 0
    finally:
        verify.close()


def test_late_failure_after_reclaim_success_is_ignored(prepared_database, seeded_db):
    from app.db import engine
    from app.integrations.release_delivery import ReleaseAcknowledgement

    SessionFactory = sessionmaker(
        bind=engine, autoflush=False, autocommit=False, future=True
    )
    clock = FakeClock()
    settings = _worker_settings()

    setup = SessionFactory()
    try:
        release = _create_queued_release(setup, seeded_db)
        release_id = release.id
        checksum = release.manifest_checksum
        site_id = release.site_id
        org_id = release.org_id
        environment = release.environment
    finally:
        setup.close()

    session_a = SessionFactory()
    session_b = SessionFactory()
    try:
        worker_a = ReleaseWorker(
            session_a,
            settings,
            ReleaseDeliveryClient(settings, transport=_success_transport_by_id(session_a, release_id)),
            clock=clock,
        )
        claimed_a = worker_a.claim_next()
        assert claimed_a is not None
        event_a, release_a, attempt_a, _ = claimed_a
        attempt_a_id = attempt_a.id
        clock.now = event_a.lease_expires_at + timedelta(seconds=1)

        worker_b = ReleaseWorker(
            session_b,
            settings,
            ReleaseDeliveryClient(settings, transport=_success_transport_by_id(session_b, release_id)),
            clock=clock,
        )
        claimed_b = worker_b.claim_next()
        assert claimed_b is not None
        event_b, release_b, attempt_b, _ = claimed_b
        attempt_b_id = attempt_b.id

        worker_b._mark_success(
            event_b,
            release_b,
            attempt_b,
            ReleaseAcknowledgement(
                release_id=release_id,
                manifest_checksum=checksum,
                applied_at="2026-09-20T12:00:01Z",
                replay=False,
            ),
        )
        worker_a._mark_failed_or_retry(
            event_a, release_a, attempt_a, "release_delivery_failed"
        )
        worker_a._mark_unknown(event_a, release_a, attempt_a, "release_delivery_unknown")
    finally:
        session_a.close()
        session_b.close()

    verify = SessionFactory()
    try:
        release = verify.get(Release, release_id)
        event = verify.scalar(
            select(OutboxEvent).where(OutboxEvent.aggregate_id == release_id)
        )
        attempt1 = verify.get(DeliveryAttempt, attempt_a_id)
        attempt2 = verify.get(DeliveryAttempt, attempt_b_id)
        observed = verify.get(ObservedDeployment, (org_id, site_id, environment, "content"))
        assert release.status == "succeeded"
        assert event.status == "completed"
        assert event.attempts == 2
        assert attempt1.status == "unknown"
        assert attempt1.error_code == "lease_expired"
        assert attempt2.status == "succeeded"
        assert observed is not None
        assert observed.release_id == release_id
        assert observed.manifest_checksum == checksum
        assert (
            verify.scalar(
                select(func.count())
                .select_from(AuditEvent)
                .where(AuditEvent.action == "release.deliver")
            )
            == 1
        )
        assert (
            verify.scalar(
                select(func.count())
                .select_from(AuditEvent)
                .where(AuditEvent.action == "release.fail")
            )
            == 0
        )
    finally:
        verify.close()


def test_stale_result_does_not_mutate_current_owner_rows(prepared_database, seeded_db):
    from app.db import engine
    from app.integrations.release_delivery import ReleaseAcknowledgement

    SessionFactory = sessionmaker(
        bind=engine, autoflush=False, autocommit=False, future=True
    )
    clock = FakeClock()
    settings = _worker_settings()

    setup = SessionFactory()
    try:
        release = _create_queued_release(setup, seeded_db)
        release_id = release.id
        checksum = release.manifest_checksum
    finally:
        setup.close()

    session_a = SessionFactory()
    session_b = SessionFactory()
    try:
        worker_a = ReleaseWorker(
            session_a,
            settings,
            ReleaseDeliveryClient(settings, transport=_success_transport_by_id(session_a, release_id)),
            clock=clock,
        )
        claimed_a = worker_a.claim_next()
        event_a, release_a, attempt_a, _ = claimed_a
        clock.now = event_a.lease_expires_at + timedelta(seconds=1)

        worker_b = ReleaseWorker(
            session_b,
            settings,
            ReleaseDeliveryClient(settings, transport=_success_transport_by_id(session_b, release_id)),
            clock=clock,
        )
        claimed_b = worker_b.claim_next()
        event_b, release_b, attempt_b, _ = claimed_b

        # Snapshot current owner state before stale finalizers run.
        owner_before = {
            "event_status": event_b.status,
            "event_attempts": event_b.attempts,
            "attempt_status": attempt_b.status,
            "release_status": release_b.status,
        }

        worker_a._mark_success(
            event_a,
            release_a,
            attempt_a,
            ReleaseAcknowledgement(
                release_id=release_id,
                manifest_checksum=checksum,
                applied_at="2026-09-20T12:00:01Z",
                replay=False,
            ),
        )
        session_b.refresh(event_b)
        session_b.refresh(attempt_b)
        session_b.refresh(release_b)
        assert event_b.status == owner_before["event_status"] == "claimed"
        assert event_b.attempts == owner_before["event_attempts"] == 2
        assert attempt_b.status == owner_before["attempt_status"] == "delivering"
        assert release_b.status == owner_before["release_status"]

        worker_b._mark_success(
            event_b,
            release_b,
            attempt_b,
            ReleaseAcknowledgement(
                release_id=release_id,
                manifest_checksum=checksum,
                applied_at="2026-09-20T12:00:01Z",
                replay=False,
            ),
        )
    finally:
        session_a.close()
        session_b.close()

    verify = SessionFactory()
    try:
        release = verify.get(Release, release_id)
        event = verify.scalar(
            select(OutboxEvent).where(OutboxEvent.aggregate_id == release_id)
        )
        assert release.status == "succeeded"
        assert event.status == "completed"
        assert event.attempts == 2
    finally:
        verify.close()
