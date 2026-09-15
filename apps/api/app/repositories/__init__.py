from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AuditEvent, ContentType, Entry, Revision, SiteRef


class SiteRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def list_sites(self, org_id: str) -> list[SiteRef]:
        stmt = (
            select(SiteRef)
            .where(SiteRef.org_id == org_id, SiteRef.active.is_(True))
            .order_by(SiteRef.site_key.asc())
        )
        return list(self.db.scalars(stmt).all())

    def get_by_key(self, org_id: str, site_key: str) -> SiteRef | None:
        stmt = select(SiteRef).where(
            SiteRef.org_id == org_id,
            SiteRef.site_key == site_key,
            SiteRef.active.is_(True),
        )
        return self.db.scalars(stmt).first()

    def get_by_id(self, org_id: str, site_id: uuid.UUID) -> SiteRef | None:
        stmt = select(SiteRef).where(SiteRef.org_id == org_id, SiteRef.id == site_id)
        return self.db.scalars(stmt).first()


class ContentTypeRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def list_for_site(self, org_id: str, site_id: uuid.UUID) -> list[ContentType]:
        stmt = (
            select(ContentType)
            .where(
                ContentType.org_id == org_id,
                ContentType.site_id == site_id,
                ContentType.active.is_(True),
            )
            .order_by(ContentType.key.asc(), ContentType.schema_version.asc())
        )
        return list(self.db.scalars(stmt).all())

    def get(
        self, org_id: str, site_id: uuid.UUID, key: str, schema_version: int
    ) -> ContentType | None:
        stmt = select(ContentType).where(
            ContentType.org_id == org_id,
            ContentType.site_id == site_id,
            ContentType.key == key,
            ContentType.schema_version == schema_version,
        )
        return self.db.scalars(stmt).first()


class EntryRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def get_by_key(
        self,
        org_id: str,
        site_id: uuid.UUID,
        content_type_id: uuid.UUID,
        entry_key: str,
        *,
        for_update: bool = False,
    ) -> Entry | None:
        stmt = select(Entry).where(
            Entry.org_id == org_id,
            Entry.site_id == site_id,
            Entry.content_type_id == content_type_id,
            Entry.entry_key == entry_key,
            Entry.archived_at.is_(None),
        )
        if for_update:
            stmt = stmt.with_for_update()
        return self.db.scalars(stmt).first()

    def lock_by_id(self, org_id: str, entry_id: uuid.UUID) -> Entry | None:
        stmt = (
            select(Entry)
            .where(Entry.org_id == org_id, Entry.id == entry_id)
            .with_for_update()
        )
        return self.db.scalars(stmt).first()

    def get_by_id(self, org_id: str, entry_id: uuid.UUID) -> Entry | None:
        stmt = select(Entry).where(Entry.org_id == org_id, Entry.id == entry_id)
        return self.db.scalars(stmt).first()


class RevisionRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def get_head(self, org_id: str, entry_id: uuid.UUID) -> Revision | None:
        stmt = (
            select(Revision)
            .where(Revision.org_id == org_id, Revision.entry_id == entry_id)
            .order_by(Revision.number.desc())
            .limit(1)
        )
        return self.db.scalars(stmt).first()

    def get_by_id(self, org_id: str, revision_id: uuid.UUID) -> Revision | None:
        stmt = select(Revision).where(
            Revision.org_id == org_id, Revision.id == revision_id
        )
        return self.db.scalars(stmt).first()

    def create(
        self,
        *,
        org_id: str,
        entry_id: uuid.UUID,
        number: int,
        payload: dict[str, Any],
        payload_checksum: str,
        base_revision_id: uuid.UUID | None,
        created_by: str,
    ) -> Revision:
        revision = Revision(
            org_id=org_id,
            entry_id=entry_id,
            number=number,
            payload=payload,
            payload_checksum=payload_checksum,
            base_revision_id=base_revision_id,
            created_by=created_by,
        )
        self.db.add(revision)
        self.db.flush()
        return revision


class AuditRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def create(
        self,
        *,
        org_id: str,
        site_id: uuid.UUID | None,
        actor_sub: str,
        action: str,
        entity_type: str,
        entity_id: str,
        result: str,
        request_id: str,
        metadata: dict[str, Any] | None = None,
    ) -> AuditEvent:
        event = AuditEvent(
            org_id=org_id,
            site_id=site_id,
            actor_sub=actor_sub,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            result=result,
            request_id=request_id,
            metadata_json=metadata or {},
        )
        self.db.add(event)
        self.db.flush()
        return event

    def list_for_site(
        self, org_id: str, site_id: uuid.UUID, *, limit: int = 50
    ) -> list[AuditEvent]:
        stmt = (
            select(AuditEvent)
            .where(AuditEvent.org_id == org_id, AuditEvent.site_id == site_id)
            .order_by(AuditEvent.created_at.desc())
            .limit(limit)
        )
        return list(self.db.scalars(stmt).all())
