from __future__ import annotations

import copy
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed

from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app.models import AuditEvent, Revision
from app.services.sites import ServiceError, SitesService
from tests.conftest import VALID_PAYLOAD, make_token


def test_concurrent_revisions_one_success_one_conflict(prepared_database, seeded_db):
    """Two independent DB sessions race from the same base revision."""
    from app.db import engine

    SessionFactory = sessionmaker(
        bind=engine, autoflush=False, autocommit=False, future=True
    )
    base_revision_id = seeded_db["revision_id"]
    barrier = threading.Barrier(2)
    outcomes: list[tuple[str, int, str | None]] = []
    lock = threading.Lock()

    def worker(label: str) -> None:
        db = SessionFactory()
        try:
            service = SitesService(db)
            payload = copy.deepcopy(VALID_PAYLOAD)
            payload["brand_name"] = f"Concurrent {label}"
            barrier.wait(timeout=10)
            try:
                _, _, _, revision = service.create_site_settings_revision(
                    org_id="wcb",
                    site_key="worldcashbox",
                    actor_sub=f"user-{label}",
                    base_revision_id=__import__("uuid").UUID(base_revision_id),
                    payload=payload,
                    request_id=f"req-{label}",
                )
                with lock:
                    outcomes.append((label, 200, str(revision.id)))
            except ServiceError as exc:
                with lock:
                    outcomes.append((label, exc.status_code, exc.code))
        finally:
            db.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(worker, "A"), pool.submit(worker, "B")]
        for future in as_completed(futures):
            future.result(timeout=30)

    statuses = sorted(status for _, status, _ in outcomes)
    assert statuses == [200, 409], outcomes

    success = [item for item in outcomes if item[1] == 200]
    conflict = [item for item in outcomes if item[1] == 409]
    assert len(success) == 1
    assert len(conflict) == 1
    assert conflict[0][2] == "revision_conflict"

    verify = SessionFactory()
    try:
        revisions = verify.scalar(
            select(func.count())
            .select_from(Revision)
            .where(Revision.entry_id == uuid.UUID(seeded_db["entry_id"]))
        )
        audits = verify.scalar(
            select(func.count())
            .select_from(AuditEvent)
            .where(AuditEvent.result == "success")
        )
        # site_settings seed revision #1 + exactly one new revision
        assert revisions == 2
        assert audits == 1
    finally:
        verify.close()


def test_cookie_auth_loads_sites(client):
    token = make_token()
    response = client.get("/api/v1/sites", cookies={"wcb_access": token})
    assert response.status_code == 200
    assert response.json()[0]["site_key"] == "worldcashbox"


def test_missing_cookie_and_bearer_is_unauthorized(client):
    response = client.get("/api/v1/sites")
    assert response.status_code == 401
