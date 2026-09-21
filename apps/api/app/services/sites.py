from __future__ import annotations

import copy
import uuid
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.checksum import payload_checksum
from app.models import (
    DeliveryAttempt,
    ObservedDeployment,
    OutboxEvent,
    OUTBOX_TOPIC_RELEASE_DELIVER,
    PreviewSnapshot,
    RELEASE_ENVIRONMENT_PRODUCTION,
    Release,
    ReleaseItem,
    release_delivery_key,
)
from app.repositories import (
    AuditRepository,
    ContentTypeRepository,
    EntryRepository,
    ObservedDeploymentRepository,
    OutboxRepository,
    ReleaseItemRepository,
    ReleaseRepository,
    RevisionRepository,
    SiteRepository,
)
from app.security import validate_payload
from app.services.release_worker import count_outbox_generations


SITE_SETTINGS_SLUG = "site-settings"
SITE_SETTINGS_CONTENT_TYPE = "site_settings"
SITE_SETTINGS_ENTRY_KEY = "site:global"
SITE_SETTINGS_SCHEMA_VERSION = 1
PAGE_HOME_SLUG = "home"
PAGE_HOME_CONTENT_TYPE = "page.home"
PAGE_HOME_ENTRY_KEY = "route:/"
PAGE_HOME_SCHEMA_VERSION = 1


class ServiceError(Exception):
    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        *,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(code)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details or {}


class SitesService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.sites = SiteRepository(db)
        self.content_types = ContentTypeRepository(db)
        self.entries = EntryRepository(db)
        self.revisions = RevisionRepository(db)
        self.audit = AuditRepository(db)
        self.releases = ReleaseRepository(db)
        self.release_items = ReleaseItemRepository(db)
        self.outbox = OutboxRepository(db)
        self.observed = ObservedDeploymentRepository(db)

    def list_sites(self, org_id: str):
        return self.sites.list_sites(org_id)

    def list_content_types(self, org_id: str, site_key: str):
        site = self._require_site(org_id, site_key)
        return self.content_types.list_for_site(org_id, site.id)

    def get_site_settings_entry(self, org_id: str, site_key: str):
        site, content_type, entry = self._resolve_entry(
            org_id, site_key, SITE_SETTINGS_CONTENT_TYPE, SITE_SETTINGS_SCHEMA_VERSION,
            SITE_SETTINGS_ENTRY_KEY, "site_settings"
        )
        head = self.revisions.get_head(org_id, entry.id)
        return site, content_type, entry, head

    def get_page_home_entry(self, org_id: str, site_key: str):
        site, content_type, entry = self._resolve_entry(
            org_id, site_key, PAGE_HOME_CONTENT_TYPE, PAGE_HOME_SCHEMA_VERSION,
            PAGE_HOME_ENTRY_KEY, "page.home"
        )
        return site, content_type, entry, self.revisions.get_head(org_id, entry.id)

    def create_site_settings_revision(
        self,
        *,
        org_id: str,
        site_key: str,
        actor_sub: str,
        base_revision_id: uuid.UUID,
        payload: dict[str, Any],
        request_id: str,
    ):
        return self._create_revision(
            org_id=org_id, site_key=site_key, actor_sub=actor_sub,
            base_revision_id=base_revision_id, payload=payload, request_id=request_id,
            content_type_key=SITE_SETTINGS_CONTENT_TYPE,
            schema_version=SITE_SETTINGS_SCHEMA_VERSION,
            entry_key=SITE_SETTINGS_ENTRY_KEY, label="site_settings",
        )

    def create_page_home_revision(
        self, *, org_id: str, site_key: str, actor_sub: str,
        base_revision_id: uuid.UUID, payload: dict[str, Any], request_id: str,
    ):
        return self._create_revision(
            org_id=org_id, site_key=site_key, actor_sub=actor_sub,
            base_revision_id=base_revision_id, payload=payload, request_id=request_id,
            content_type_key=PAGE_HOME_CONTENT_TYPE, schema_version=PAGE_HOME_SCHEMA_VERSION,
            entry_key=PAGE_HOME_ENTRY_KEY, label="page.home",
        )

    def create_page_home_preview(
        self, *, org_id: str, site_key: str, actor_sub: str,
        revision_id: uuid.UUID, renderer_build: str, request_id: str,
    ) -> PreviewSnapshot:
        if org_id != "wcb" or site_key != "worldcashbox":
            raise ServiceError(404, "site_not_found", "Preview target not configured")
        if not re.fullmatch(r"[0-9a-fA-F]{40}", renderer_build):
            raise ServiceError(503, "preview_unavailable", "Site renderer is not configured")
        site, content_type, entry = self._resolve_entry(
            org_id, site_key, PAGE_HOME_CONTENT_TYPE, PAGE_HOME_SCHEMA_VERSION,
            PAGE_HOME_ENTRY_KEY, "page.home",
        )
        revision = self.revisions.get_by_id(org_id, revision_id)
        if revision is None or revision.entry_id != entry.id:
            raise ServiceError(404, "revision_not_found", "Revision not found")
        if payload_checksum(revision.payload) != revision.payload_checksum:
            raise ServiceError(409, "revision_checksum_mismatch", "Revision integrity check failed")
        if validate_payload(content_type.json_schema, revision.payload):
            raise ServiceError(409, "revision_schema_mismatch", "Revision no longer matches schema")

        now = datetime.now(timezone.utc)
        preview_id = uuid.uuid4()
        expires_at = now + timedelta(minutes=10)
        baseline = {
            "renderer_build": renderer_build.lower(),
            "non_editorial_slots": "site-local-live",
        }
        snapshot = {
            "preview_id": str(preview_id),
            "org_id": org_id,
            "site_key": site_key,
            "environment": "preview",
            "renderer_contract": "worldcashbox@1",
            "route": "/",
            "revision_id": str(revision.id),
            "baseline": baseline,
            "baseline_checksum": payload_checksum(baseline),
            "payload": revision.payload,
            "payload_checksum": revision.payload_checksum,
            "expires_at": expires_at.isoformat().replace("+00:00", "Z"),
        }
        snapshot["snapshot_checksum"] = payload_checksum(snapshot)
        preview = PreviewSnapshot(
            id=preview_id, org_id=org_id, site_id=site.id, entry_id=entry.id,
            revision_id=revision.id, snapshot=snapshot,
            snapshot_checksum=payload_checksum(snapshot), created_by=actor_sub,
            expires_at=expires_at,
        )
        self.db.add(preview)
        self.audit.create(
            org_id=org_id, site_id=site.id, actor_sub=actor_sub,
            action="preview.create", entity_type="preview_snapshot",
            entity_id=str(preview_id), result="success", request_id=request_id,
            metadata={"revision_id": str(revision.id), "snapshot_checksum": preview.snapshot_checksum},
        )
        try:
            self.db.commit()
            self.db.refresh(preview)
        except Exception:
            self.db.rollback()
            raise
        return preview

    def get_page_home_preview(
        self, *, org_id: str, site_key: str, preview_id: uuid.UUID,
    ) -> PreviewSnapshot:
        site, _, entry = self._resolve_entry(
            org_id, site_key, PAGE_HOME_CONTENT_TYPE, PAGE_HOME_SCHEMA_VERSION,
            PAGE_HOME_ENTRY_KEY, "page.home",
        )
        preview = self.db.scalar(select(PreviewSnapshot).where(
            PreviewSnapshot.id == preview_id,
            PreviewSnapshot.org_id == org_id,
            PreviewSnapshot.site_id == site.id,
            PreviewSnapshot.entry_id == entry.id,
        ))
        if preview is None:
            raise ServiceError(404, "preview_not_found", "Preview not found")
        if preview.expires_at <= datetime.now(timezone.utc):
            raise ServiceError(410, "preview_expired", "Preview has expired")
        if payload_checksum(preview.snapshot) != preview.snapshot_checksum:
            raise ServiceError(409, "preview_checksum_mismatch", "Preview integrity check failed")
        return preview

    def _create_revision(
        self, *, org_id: str, site_key: str, actor_sub: str,
        base_revision_id: uuid.UUID, payload: dict[str, Any], request_id: str,
        content_type_key: str, schema_version: int, entry_key: str, label: str,
    ):
        site, content_type, entry = self._resolve_entry(
            org_id, site_key, content_type_key, schema_version, entry_key, label
        )
        errors = validate_payload(content_type.json_schema, payload)
        if errors:
            raise ServiceError(
                422,
                "schema_validation_failed",
                "Payload failed schema validation",
                details={"fields": errors},
            )

        # Serialize writers on the entry row; uniqueness remains the final guard.
        locked_entry = self.entries.lock_by_id(org_id, entry.id)
        if locked_entry is None:
            raise ServiceError(404, "entry_not_found", f"{label} entry not found")

        head = self.revisions.get_head(org_id, locked_entry.id)
        if head is None:
            raise ServiceError(404, "revision_not_found", "Entry has no revisions")

        if head.id != base_revision_id:
            raise ServiceError(
                409,
                "revision_conflict",
                "Entry was already changed",
                details={
                    "expected": str(base_revision_id),
                    "actual": str(head.id),
                },
            )

        previous_payload = dict(head.payload)
        previous_checksum = head.payload_checksum
        previous_id = head.id
        checksum = payload_checksum(payload)

        try:
            revision = self.revisions.create(
                org_id=org_id,
                entry_id=locked_entry.id,
                number=head.number + 1,
                payload=payload,
                payload_checksum=checksum,
                base_revision_id=base_revision_id,
                created_by=actor_sub,
            )
            self.audit.create(
                org_id=org_id,
                site_id=site.id,
                actor_sub=actor_sub,
                action="revision.create",
                entity_type="revision",
                entity_id=str(revision.id),
                result="success",
                request_id=request_id,
                metadata={
                    "entry_id": str(locked_entry.id),
                    "content_type": content_type.key,
                    "schema_version": content_type.schema_version,
                    "revision_number": revision.number,
                    "base_revision_id": str(base_revision_id),
                    "payload_checksum": checksum,
                },
            )
            self.db.commit()
            self.db.refresh(revision)
        except IntegrityError:
            self.db.rollback()
            actual = self.revisions.get_head(org_id, locked_entry.id)
            raise ServiceError(
                409,
                "revision_conflict",
                "Entry was already changed",
                details={
                    "expected": str(base_revision_id),
                    "actual": str(actual.id) if actual else str(base_revision_id),
                },
            ) from None
        except Exception:
            self.db.rollback()
            raise

        refreshed_previous = self.revisions.get_by_id(org_id, previous_id)
        if (
            refreshed_previous is None
            or refreshed_previous.payload != previous_payload
            or refreshed_previous.payload_checksum != previous_checksum
        ):
            raise RuntimeError("previous revision mutated unexpectedly")

        return site, content_type, locked_entry, revision

    def list_audit(self, org_id: str, site_key: str, *, limit: int = 50):
        site = self._require_site(org_id, site_key)
        return self.audit.list_for_site(org_id, site.id, limit=limit)

    def list_releases(self, org_id: str, site_key: str, *, limit: int = 50):
        site = self._require_release_site(org_id, site_key)
        releases = self.releases.list_for_site_env(
            org_id, site.id, RELEASE_ENVIRONMENT_PRODUCTION, limit=limit
        )
        results: list[tuple[Release, ReleaseItem]] = []
        for release in releases:
            item = self.release_items.get_for_release(org_id, release.id)
            if item is None:
                raise RuntimeError(f"release {release.id} is missing release_items")
            results.append((release, item))
        return results

    def get_deployment(self, org_id: str, site_key: str):
        site = self._require_release_site(org_id, site_key)
        environment = RELEASE_ENVIRONMENT_PRODUCTION
        desired = self.releases.get_latest(org_id, site.id, environment)
        observed = self.observed.get(org_id, site.id, environment)
        sync_state = self._deployment_sync_state(desired, observed)
        return site, environment, desired, observed, sync_state

    def create_page_home_release(
        self,
        *,
        org_id: str,
        site_key: str,
        actor_sub: str,
        revision_id: uuid.UUID,
        expected_observed_release_id: uuid.UUID | None,
        request_id: str,
    ) -> tuple[Release, ReleaseItem]:
        self._require_release_site(org_id, site_key)
        site, content_type, entry = self._resolve_entry(
            org_id,
            site_key,
            PAGE_HOME_CONTENT_TYPE,
            PAGE_HOME_SCHEMA_VERSION,
            PAGE_HOME_ENTRY_KEY,
            "page.home",
        )
        revision = self.revisions.get_by_id(org_id, revision_id)
        if revision is None or revision.entry_id != entry.id:
            raise ServiceError(404, "revision_not_found", "Revision not found")
        self._assert_revision_integrity(content_type.json_schema, revision)
        return self._create_release_transaction(
            org_id=org_id,
            site=site,
            entry=entry,
            revision=revision,
            content_type_key=content_type.key,
            schema_version=content_type.schema_version,
            actor_sub=actor_sub,
            expected_observed_release_id=expected_observed_release_id,
            request_id=request_id,
            audit_action="release.create",
            rollback_of_id=None,
            snapshot_entries=None,
        )

    def rollback_release(
        self,
        *,
        org_id: str,
        site_key: str,
        actor_sub: str,
        target_release_id: uuid.UUID,
        expected_observed_release_id: uuid.UUID | None,
        request_id: str,
    ) -> tuple[Release, ReleaseItem]:
        site = self._require_release_site(org_id, site_key)
        target = self.releases.get_by_id(org_id, site.id, target_release_id)
        if (
            target is None
            or target.environment != RELEASE_ENVIRONMENT_PRODUCTION
            or target.status != "succeeded"
        ):
            raise ServiceError(404, "release_not_found", "Release not found")

        target_item = self.release_items.get_for_release(org_id, target.id)
        if target_item is None:
            raise ServiceError(404, "release_not_found", "Release not found")

        content_type = self.content_types.get(
            org_id, site.id, PAGE_HOME_CONTENT_TYPE, PAGE_HOME_SCHEMA_VERSION
        )
        if content_type is None:
            raise ServiceError(
                404,
                "content_type_not_found",
                "page.home@1 is not configured for this site",
            )
        entry = self.entries.get_by_id(org_id, target_item.entry_id)
        if entry is None or entry.site_id != site.id:
            raise ServiceError(404, "entry_not_found", "page.home entry not found")
        revision = self.revisions.get_by_id(org_id, target_item.revision_id)
        if revision is None or revision.entry_id != entry.id:
            raise ServiceError(404, "revision_not_found", "Revision not found")

        snapshot_entries = self._assert_rollback_target_snapshot(
            org_id=org_id,
            site=site,
            target=target,
            target_item=target_item,
            revision=revision,
            json_schema=content_type.json_schema,
        )

        return self._create_release_transaction(
            org_id=org_id,
            site=site,
            entry=entry,
            revision=revision,
            content_type_key=content_type.key,
            schema_version=content_type.schema_version,
            actor_sub=actor_sub,
            expected_observed_release_id=expected_observed_release_id,
            request_id=request_id,
            audit_action="release.rollback",
            rollback_of_id=target.id,
            snapshot_entries=snapshot_entries,
        )

    def retry_release(
        self,
        *,
        org_id: str,
        site_key: str,
        actor_sub: str,
        release_id: uuid.UUID,
        request_id: str,
    ) -> tuple[Release, ReleaseItem]:
        site = self._require_release_site(org_id, site_key)

        # Lock order must match the worker: active outbox event(s) -> release.
        active_events = list(
            self.db.scalars(
                select(OutboxEvent)
                .where(
                    OutboxEvent.org_id == org_id,
                    OutboxEvent.aggregate_id == release_id,
                    OutboxEvent.topic == OUTBOX_TOPIC_RELEASE_DELIVER,
                    OutboxEvent.status.in_(("pending", "claimed")),
                )
                .order_by(OutboxEvent.id.asc())
                .with_for_update()
            ).all()
        )

        release = self.db.scalars(
            select(Release)
            .where(
                Release.org_id == org_id,
                Release.site_id == site.id,
                Release.id == release_id,
            )
            .with_for_update()
        ).first()
        if release is None or release.environment != RELEASE_ENVIRONMENT_PRODUCTION:
            raise ServiceError(404, "release_not_found", "Release not found")
        if release.status not in {"failed", "unknown"}:
            raise ServiceError(
                409,
                "release_retry_not_allowed",
                "Release cannot be retried in its current state",
            )

        item = self.release_items.get_for_release(org_id, release.id)
        if item is None:
            raise ServiceError(404, "release_not_found", "Release not found")

        now = datetime.now(timezone.utc)
        for event in active_events:
            if event.status == "claimed":
                delivering = list(
                    self.db.scalars(
                        select(DeliveryAttempt)
                        .where(
                            DeliveryAttempt.outbox_event_id == event.id,
                            DeliveryAttempt.status == "delivering",
                        )
                        .with_for_update()
                    ).all()
                )
                for attempt in delivering:
                    attempt.status = "unknown"
                    attempt.error_code = "manual_retry_superseded"
                    attempt.finished_at = now
            event.status = "superseded"
            event.completed_at = now
            event.claimed_at = None
            event.lease_expires_at = None

        generation = count_outbox_generations(self.db, org_id, release.id) + 1
        delivery_key = release_delivery_key(release.id, generation)
        requires_reconcile = release.status == "unknown"
        try:
            release.status = "queued"
            release.observed_at = None
            self.outbox.create(
                org_id=org_id,
                topic=OUTBOX_TOPIC_RELEASE_DELIVER,
                aggregate_id=release.id,
                delivery_key=delivery_key,
                payload={
                    "release_id": str(release.id),
                    "site_key": site.site_key,
                    "environment": release.environment,
                    "manifest_checksum": release.manifest_checksum,
                    "generation": generation,
                    "requires_reconcile": requires_reconcile,
                },
            )
            self.audit.create(
                org_id=org_id,
                site_id=site.id,
                actor_sub=actor_sub,
                action="release.retry",
                entity_type="release",
                entity_id=str(release.id),
                result="success",
                request_id=request_id,
                metadata={
                    "revision_id": str(item.revision_id),
                    "release_number": release.number,
                    "manifest_checksum": release.manifest_checksum,
                    "generation": generation,
                },
            )
            self.db.commit()
            self.db.refresh(release)
            self.db.refresh(item)
        except IntegrityError:
            self.db.rollback()
            raise ServiceError(
                409,
                "release_retry_conflict",
                "Concurrent retry conflicted",
            ) from None
        except Exception:
            self.db.rollback()
            raise
        return release, item

    def _create_release_transaction(
        self,
        *,
        org_id: str,
        site,
        entry,
        revision,
        content_type_key: str,
        schema_version: int,
        actor_sub: str,
        expected_observed_release_id: uuid.UUID | None,
        request_id: str,
        audit_action: str,
        rollback_of_id: uuid.UUID | None,
        snapshot_entries: list[dict[str, Any]] | None,
    ) -> tuple[Release, ReleaseItem]:
        environment = RELEASE_ENVIRONMENT_PRODUCTION
        locked_site = self.sites.lock_by_id(org_id, site.id)
        if locked_site is None:
            raise ServiceError(404, "site_not_found", f"Site '{site.site_key}' not found")

        observed = self.observed.get(org_id, site.id, environment)
        self._assert_observed_expectation(expected_observed_release_id, observed)

        release_id = uuid.uuid4()
        number = self.releases.next_number(org_id, site.id, environment)
        created_at = datetime.now(timezone.utc)
        created_at_iso = created_at.isoformat().replace("+00:00", "Z")

        if snapshot_entries is None:
            entries_payload = [
                {
                    "content_type": content_type_key,
                    "entry_key": entry.entry_key,
                    "schema_version": schema_version,
                    "revision_id": str(revision.id),
                    "payload_checksum": revision.payload_checksum,
                    "payload": revision.payload,
                }
            ]
        else:
            entries_payload = copy.deepcopy(snapshot_entries)

        envelope = {
            "release_id": str(release_id),
            "org_id": org_id,
            "site_key": site.site_key,
            "environment": environment,
            "release_number": number,
            "renderer_contract": "worldcashbox@1",
            "entries": entries_payload,
            "assets": [],
            "created_at": created_at_iso,
        }
        manifest_checksum = payload_checksum(envelope)
        snapshot = {**envelope, "manifest_checksum": manifest_checksum}

        try:
            release = self.releases.create(
                release_id=release_id,
                org_id=org_id,
                site_id=site.id,
                environment=environment,
                number=number,
                status="queued",
                snapshot=snapshot,
                manifest_checksum=manifest_checksum,
                rollback_of_id=rollback_of_id,
                created_by=actor_sub,
            )
            item = self.release_items.create(
                org_id=org_id,
                site_id=site.id,
                release_id=release.id,
                entry_id=entry.id,
                revision_id=revision.id,
            )
            delivery_key = release_delivery_key(release.id, 1)
            self.outbox.create(
                org_id=org_id,
                topic=OUTBOX_TOPIC_RELEASE_DELIVER,
                aggregate_id=release.id,
                delivery_key=delivery_key,
                payload={
                    "release_id": str(release.id),
                    "site_key": site.site_key,
                    "environment": environment,
                    "manifest_checksum": manifest_checksum,
                    "generation": 1,
                },
            )
            audit_metadata: dict[str, Any] = {
                "revision_id": str(revision.id),
                "release_number": number,
                "manifest_checksum": manifest_checksum,
            }
            if rollback_of_id is not None:
                audit_metadata["rollback_of_id"] = str(rollback_of_id)
            self.audit.create(
                org_id=org_id,
                site_id=site.id,
                actor_sub=actor_sub,
                action=audit_action,
                entity_type="release",
                entity_id=str(release.id),
                result="success",
                request_id=request_id,
                metadata=audit_metadata,
            )
            self.db.commit()
            self.db.refresh(release)
            self.db.refresh(item)
        except IntegrityError:
            self.db.rollback()
            raise ServiceError(
                409,
                "release_conflict",
                "Concurrent release creation conflicted",
            ) from None
        except Exception:
            self.db.rollback()
            raise
        return release, item

    def _assert_revision_integrity(self, json_schema: dict[str, Any], revision) -> None:
        if payload_checksum(revision.payload) != revision.payload_checksum:
            raise ServiceError(
                409,
                "revision_checksum_mismatch",
                "Revision integrity check failed",
            )
        if validate_payload(json_schema, revision.payload):
            raise ServiceError(
                409,
                "revision_schema_mismatch",
                "Revision no longer matches schema",
            )

    def _assert_rollback_target_snapshot(
        self,
        *,
        org_id: str,
        site,
        target: Release,
        target_item: ReleaseItem,
        revision,
        json_schema: dict[str, Any],
    ) -> list[dict[str, Any]]:
        snapshot = target.snapshot
        if not isinstance(snapshot, dict):
            raise ServiceError(
                409, "release_snapshot_invalid", "Target snapshot is invalid"
            )

        without_checksum = {
            key: value for key, value in snapshot.items() if key != "manifest_checksum"
        }
        recomputed = payload_checksum(without_checksum)
        embedded = snapshot.get("manifest_checksum")
        if (
            recomputed != target.manifest_checksum
            or embedded != target.manifest_checksum
            or recomputed != embedded
        ):
            raise ServiceError(
                409, "release_snapshot_invalid", "Target snapshot is invalid"
            )

        entries = snapshot.get("entries")
        if (
            snapshot.get("org_id") != org_id
            or snapshot.get("site_key") != site.site_key
            or snapshot.get("environment") != RELEASE_ENVIRONMENT_PRODUCTION
            or snapshot.get("renderer_contract") != "worldcashbox@1"
            or not isinstance(entries, list)
            or len(entries) != 1
        ):
            raise ServiceError(
                409, "release_snapshot_invalid", "Target snapshot is invalid"
            )

        entry_payload = entries[0]
        if not isinstance(entry_payload, dict):
            raise ServiceError(
                409, "release_snapshot_invalid", "Target snapshot is invalid"
            )

        payload = entry_payload.get("payload")
        if (
            entry_payload.get("content_type") != PAGE_HOME_CONTENT_TYPE
            or entry_payload.get("entry_key") != PAGE_HOME_ENTRY_KEY
            or entry_payload.get("schema_version") != PAGE_HOME_SCHEMA_VERSION
            or entry_payload.get("revision_id") != str(target_item.revision_id)
            or not isinstance(payload, dict)
        ):
            raise ServiceError(
                409, "release_snapshot_invalid", "Target snapshot is invalid"
            )

        expected_payload_checksum = payload_checksum(payload)
        if entry_payload.get("payload_checksum") != expected_payload_checksum:
            raise ServiceError(
                409, "release_snapshot_invalid", "Target snapshot is invalid"
            )
        if validate_payload(json_schema, payload):
            raise ServiceError(
                409, "release_snapshot_invalid", "Target snapshot is invalid"
            )

        if (
            target_item.entry_id != revision.entry_id
            or target_item.revision_id != revision.id
            or revision.payload != payload
            or revision.payload_checksum != expected_payload_checksum
            or payload_checksum(revision.payload) != revision.payload_checksum
        ):
            raise ServiceError(
                409, "release_snapshot_invalid", "Target snapshot is invalid"
            )

        return copy.deepcopy(entries)

    def _assert_observed_expectation(
        self,
        expected_observed_release_id: uuid.UUID | None,
        observed: ObservedDeployment | None,
    ) -> None:
        actual = observed.release_id if observed is not None else None
        if expected_observed_release_id != actual:
            raise ServiceError(
                409,
                "deployment_conflict",
                "Observed deployment does not match expectation",
                details={
                    "expected": (
                        str(expected_observed_release_id)
                        if expected_observed_release_id is not None
                        else None
                    ),
                    "actual": str(actual) if actual is not None else None,
                },
            )

    @staticmethod
    def _deployment_sync_state(
        desired: Release | None, observed: ObservedDeployment | None
    ) -> str:
        if desired is None:
            return "pending"
        if (
            observed is not None
            and observed.release_id == desired.id
            and observed.manifest_checksum == desired.manifest_checksum
        ):
            return "in_sync"
        if observed is None or desired.status in ("queued", "delivering", "unknown"):
            return "pending"
        return "drift"

    def _require_release_site(self, org_id: str, site_key: str):
        if org_id != "wcb" or site_key != "worldcashbox":
            raise ServiceError(404, "site_not_found", "Release target not configured")
        return self._require_site(org_id, site_key)

    def _require_site(self, org_id: str, site_key: str):
        site = self.sites.get_by_key(org_id, site_key)
        if site is None:
            raise ServiceError(404, "site_not_found", f"Site '{site_key}' not found")
        return site

    def _resolve_entry(
        self, org_id: str, site_key: str, content_type_key: str,
        schema_version: int, entry_key: str, label: str,
    ):
        site = self._require_site(org_id, site_key)
        content_type = self.content_types.get(
            org_id, site.id, content_type_key, schema_version
        )
        if content_type is None:
            raise ServiceError(
                404,
                "content_type_not_found",
                f"{label}@{schema_version} is not configured for this site",
            )
        entry = self.entries.get_by_key(
            org_id, site.id, content_type.id, entry_key
        )
        if entry is None:
            raise ServiceError(
                404,
                "entry_not_found",
                f"{label} entry not found",
            )
        return site, content_type, entry
