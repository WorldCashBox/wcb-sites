from __future__ import annotations

import uuid
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.checksum import payload_checksum
from app.repositories import (
    AuditRepository,
    ContentTypeRepository,
    EntryRepository,
    RevisionRepository,
    SiteRepository,
)
from app.security import validate_payload
from app.models import PreviewSnapshot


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
