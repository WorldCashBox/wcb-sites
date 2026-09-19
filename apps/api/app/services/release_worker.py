from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.integrations.release_delivery import (
    ReleaseAcknowledgement,
    ReleaseDeliveryClient,
    ReleaseDeliveryError,
    parse_applied_at,
)
from app.models import (
    OUTBOX_TOPIC_RELEASE_DELIVER,
    RELEASE_MAX_ATTEMPTS_PER_EVENT,
    RELEASE_RETRY_DELAYS_SECONDS,
    DeliveryAttempt,
    ObservedDeployment,
    OutboxEvent,
    Release,
)
from app.repositories import AuditRepository

logger = logging.getLogger(__name__)

Clock = Callable[[], datetime]


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class ReleaseWorker:
    def __init__(
        self,
        db: Session,
        settings: Settings,
        client: ReleaseDeliveryClient,
        *,
        clock: Clock | None = None,
    ) -> None:
        self.db = db
        self.settings = settings
        self.client = client
        self.clock = clock or utc_now
        self.audit = AuditRepository(db)

    def process_one(self) -> bool:
        claimed = self.claim_next()
        if claimed is None:
            return False
        event, release, attempt, prior_release_status = claimed
        try:
            self._deliver_claimed(event, release, attempt, prior_release_status)
        except Exception:
            self.db.rollback()
            logger.exception(
                "release worker failed for outbox_event_id=%s release_id=%s",
                event.id,
                release.id,
            )
            raise
        return True

    def claim_next(
        self,
    ) -> tuple[OutboxEvent, Release, DeliveryAttempt, str] | None:
        now = self.clock()
        stmt = (
            select(OutboxEvent)
            .where(
                OutboxEvent.topic == OUTBOX_TOPIC_RELEASE_DELIVER,
                or_(
                    and_(
                        OutboxEvent.status == "pending",
                        OutboxEvent.available_at <= now,
                    ),
                    and_(
                        OutboxEvent.status == "claimed",
                        OutboxEvent.lease_expires_at.is_not(None),
                        OutboxEvent.lease_expires_at <= now,
                    ),
                ),
            )
            .order_by(OutboxEvent.available_at.asc())
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        event = self.db.scalars(stmt).first()
        if event is None:
            return None

        release = self.db.scalars(
            select(Release)
            .where(Release.org_id == event.org_id, Release.id == event.aggregate_id)
            .with_for_update()
        ).first()
        if release is None:
            event.status = "failed"
            event.completed_at = now
            event.claimed_at = None
            event.lease_expires_at = None
            self.db.commit()
            return None

        if event.status == "claimed":
            self._finalize_stale_attempts(event, now)

        prior_status = release.status
        needs_reconcile = prior_status == "unknown" or bool(
            (event.payload or {}).get("requires_reconcile")
        )
        lease = timedelta(seconds=self.settings.release_worker_lease_seconds)
        event.status = "claimed"
        event.claimed_at = now
        event.lease_expires_at = now + lease
        event.attempts = int(event.attempts or 0) + 1
        attempt_number = event.attempts
        request_id = str(uuid.uuid4())
        attempt = DeliveryAttempt(
            id=uuid.uuid4(),
            org_id=event.org_id,
            release_id=release.id,
            outbox_event_id=event.id,
            attempt=attempt_number,
            request_id=request_id,
            status="delivering",
            started_at=now,
        )
        self.db.add(attempt)
        if not needs_reconcile:
            release.status = "delivering"
        self.db.commit()
        self.db.refresh(event)
        self.db.refresh(release)
        self.db.refresh(attempt)
        return event, release, attempt, prior_status

    def _finalize_stale_attempts(self, event: OutboxEvent, now: datetime) -> None:
        stale = list(
            self.db.scalars(
                select(DeliveryAttempt).where(
                    DeliveryAttempt.outbox_event_id == event.id,
                    DeliveryAttempt.status == "delivering",
                )
            ).all()
        )
        for item in stale:
            item.status = "unknown"
            item.error_code = "lease_expired"
            item.finished_at = now

    def _deliver_claimed(
        self,
        event: OutboxEvent,
        release: Release,
        attempt: DeliveryAttempt,
        prior_release_status: str,
    ) -> None:
        if prior_release_status == "unknown" or bool(
            (event.payload or {}).get("requires_reconcile")
        ):
            if self._reconcile_unknown(event, release, attempt):
                return

        try:
            ack = self.client.deliver(release.snapshot)
        except ReleaseDeliveryError as exc:
            if exc.code == "release_delivery_unknown":
                self._mark_unknown(event, release, attempt, exc.code)
                return
            if exc.code in {
                "release_delivery_failed",
                "release_bad_acknowledgement",
                "release_not_configured",
            }:
                self._mark_failed_or_retry(event, release, attempt, exc.code)
                return
            self._mark_failed_or_retry(event, release, attempt, exc.code)
            return

        self._mark_success(event, release, attempt, ack)

    def _reconcile_unknown(
        self,
        event: OutboxEvent,
        release: Release,
        attempt: DeliveryAttempt,
    ) -> bool:
        """Return True when the claim is fully resolved without POST."""
        try:
            status = self.client.get_deployment()
        except ReleaseDeliveryError as exc:
            if exc.code == "release_status_unavailable":
                self._mark_unknown(event, release, attempt, exc.code)
                return True
            self._mark_unknown(event, release, attempt, exc.code)
            return True

        if (
            status.release_id == release.id
            and status.manifest_checksum == release.manifest_checksum
        ):
            applied_at = status.observed_at or self.clock().isoformat().replace(
                "+00:00", "Z"
            )
            ack = ReleaseAcknowledgement(
                release_id=release.id,
                manifest_checksum=release.manifest_checksum,
                applied_at=applied_at,
                replay=True,
            )
            self._mark_success(
                event, release, attempt, ack, action="release.reconcile"
            )
            return True
        # Receiver confirms absence or a different release: allow idempotent POST.
        release.status = "delivering"
        self.db.flush()
        return False

    def _mark_success(
        self,
        event: OutboxEvent,
        release: Release,
        attempt: DeliveryAttempt,
        ack: ReleaseAcknowledgement,
        *,
        action: str = "release.deliver",
    ) -> None:
        now = self.clock()
        if (
            ack.release_id != release.id
            or ack.manifest_checksum != release.manifest_checksum
        ):
            self._mark_failed_or_retry(
                event, release, attempt, "release_bad_acknowledgement"
            )
            return
        try:
            observed_at = parse_applied_at(ack.applied_at)
        except ValueError:
            self._mark_failed_or_retry(
                event, release, attempt, "release_bad_acknowledgement"
            )
            return
        if observed_at.tzinfo is None:
            observed_at = observed_at.replace(tzinfo=timezone.utc)

        attempt.status = "succeeded"
        attempt.error_code = None
        attempt.finished_at = now
        release.status = "succeeded"
        release.observed_at = observed_at
        event.status = "completed"
        event.completed_at = now
        event.claimed_at = None
        event.lease_expires_at = None
        self._upsert_observed(
            org_id=release.org_id,
            site_id=release.site_id,
            environment=release.environment,
            release_id=release.id,
            manifest_checksum=release.manifest_checksum,
            observed_at=observed_at,
        )
        self.audit.create(
            org_id=release.org_id,
            site_id=release.site_id,
            actor_sub="worker",
            action=action,
            entity_type="release",
            entity_id=str(release.id),
            result="success",
            request_id=attempt.request_id,
            metadata={
                "release_number": release.number,
                "manifest_checksum": release.manifest_checksum,
                "outbox_event_id": str(event.id),
                "attempt": attempt.attempt,
                "replay": ack.replay,
            },
        )
        self.db.commit()

    def _mark_unknown(
        self,
        event: OutboxEvent,
        release: Release,
        attempt: DeliveryAttempt,
        error_code: str,
    ) -> None:
        now = self.clock()
        attempt.status = "unknown"
        attempt.error_code = error_code
        attempt.finished_at = now
        release.status = "unknown"
        self._schedule_or_fail(event, release, attempt, now, terminal_action="release.fail")
        self.db.commit()

    def _mark_failed_or_retry(
        self,
        event: OutboxEvent,
        release: Release,
        attempt: DeliveryAttempt,
        error_code: str,
    ) -> None:
        now = self.clock()
        attempt.status = "failed"
        attempt.error_code = error_code
        attempt.finished_at = now
        self._schedule_or_fail(event, release, attempt, now, terminal_action="release.fail")
        self.db.commit()

    def _schedule_or_fail(
        self,
        event: OutboxEvent,
        release: Release,
        attempt: DeliveryAttempt,
        now: datetime,
        *,
        terminal_action: str,
    ) -> None:
        if attempt.attempt < RELEASE_MAX_ATTEMPTS_PER_EVENT:
            delay_index = attempt.attempt - 1
            delay = RELEASE_RETRY_DELAYS_SECONDS[delay_index]
            event.status = "pending"
            event.available_at = now + timedelta(seconds=delay)
            event.claimed_at = None
            event.lease_expires_at = None
            event.completed_at = None
            if attempt.status != "unknown":
                release.status = "delivering"
            return

        event.status = "failed"
        event.completed_at = now
        event.claimed_at = None
        event.lease_expires_at = None
        release.status = "failed"
        self.audit.create(
            org_id=release.org_id,
            site_id=release.site_id,
            actor_sub="worker",
            action=terminal_action,
            entity_type="release",
            entity_id=str(release.id),
            result="failed",
            request_id=attempt.request_id,
            metadata={
                "release_number": release.number,
                "manifest_checksum": release.manifest_checksum,
                "outbox_event_id": str(event.id),
                "attempt": attempt.attempt,
                "error_code": attempt.error_code,
            },
        )

    def _upsert_observed(
        self,
        *,
        org_id: str,
        site_id: uuid.UUID,
        environment: str,
        release_id: uuid.UUID,
        manifest_checksum: str,
        observed_at: datetime,
    ) -> ObservedDeployment:
        existing = self.db.get(ObservedDeployment, (org_id, site_id, environment))
        if existing is None:
            existing = ObservedDeployment(
                org_id=org_id,
                site_id=site_id,
                environment=environment,
                release_id=release_id,
                manifest_checksum=manifest_checksum,
                observed_at=observed_at,
            )
            self.db.add(existing)
        else:
            existing.release_id = release_id
            existing.manifest_checksum = manifest_checksum
            existing.observed_at = observed_at
        self.db.flush()
        return existing


def count_outbox_generations(db: Session, org_id: str, release_id: uuid.UUID) -> int:
    return int(
        db.scalar(
            select(func.count())
            .select_from(OutboxEvent)
            .where(
                OutboxEvent.org_id == org_id,
                OutboxEvent.aggregate_id == release_id,
                OutboxEvent.topic == OUTBOX_TOPIC_RELEASE_DELIVER,
            )
        )
        or 0
    )
