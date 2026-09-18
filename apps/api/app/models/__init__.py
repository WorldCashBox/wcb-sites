from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


class SiteRef(Base):
    __tablename__ = "site_refs"
    __table_args__ = (
        UniqueConstraint("org_id", "site_key", name="uq_site_refs_org_site_key"),
        UniqueConstraint("org_id", "id", name="uq_site_refs_org_id"),
        UniqueConstraint(
            "org_id", "registry_id", name="uq_site_refs_org_registry_id"
        ),
        CheckConstraint(
            "(registry_id IS NULL AND registry_version IS NULL AND "
            "registry_synced_at IS NULL) OR "
            "(registry_id IS NOT NULL AND registry_version >= 1 AND "
            "registry_synced_at IS NOT NULL)",
            name="ck_site_refs_registry_binding",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    org_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    site_key: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    origins: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("true")
    )
    registry_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    registry_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    registry_synced_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    content_types: Mapped[list[ContentType]] = relationship(
        back_populates="site", overlaps="entries,site,content_type"
    )
    entries: Mapped[list[Entry]] = relationship(
        back_populates="site", overlaps="content_type,content_types"
    )


class ContentType(Base):
    __tablename__ = "content_types"
    __table_args__ = (
        UniqueConstraint(
            "org_id",
            "site_id",
            "key",
            "schema_version",
            name="uq_content_types_org_site_key_version",
        ),
        UniqueConstraint("org_id", "id", name="uq_content_types_org_id"),
        ForeignKeyConstraint(
            ["org_id", "site_id"],
            ["site_refs.org_id", "site_refs.id"],
            name="fk_content_types_site_org",
            ondelete="CASCADE",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    org_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    site_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    key: Mapped[str] = mapped_column(String(128), nullable=False)
    schema_version: Mapped[int] = mapped_column(Integer, nullable=False)
    json_schema: Mapped[dict] = mapped_column(JSONB, nullable=False)
    ui_schema: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("true")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    site: Mapped[SiteRef] = relationship(
        back_populates="content_types", overlaps="entries"
    )
    entries: Mapped[list[Entry]] = relationship(
        back_populates="content_type", overlaps="entries,site"
    )


class Entry(Base):
    __tablename__ = "entries"
    __table_args__ = (
        Index(
            "uq_entries_active_org_site_type_key",
            "org_id",
            "site_id",
            "content_type_id",
            "entry_key",
            unique=True,
            postgresql_where=text("archived_at IS NULL"),
        ),
        UniqueConstraint("org_id", "id", name="uq_entries_org_id"),
        ForeignKeyConstraint(
            ["org_id", "site_id"],
            ["site_refs.org_id", "site_refs.id"],
            name="fk_entries_site_org",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["org_id", "content_type_id"],
            ["content_types.org_id", "content_types.id"],
            name="fk_entries_content_type_org",
            ondelete="CASCADE",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    org_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    site_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    content_type_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    entry_key: Mapped[str] = mapped_column(String(255), nullable=False)
    archived_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    site: Mapped[SiteRef] = relationship(
        back_populates="entries", overlaps="content_type,content_types"
    )
    content_type: Mapped[ContentType] = relationship(
        back_populates="entries", overlaps="site,content_types,entries"
    )
    revisions: Mapped[list[Revision]] = relationship(back_populates="entry")


class Revision(Base):
    __tablename__ = "revisions"
    __table_args__ = (
        UniqueConstraint(
            "org_id", "entry_id", "number", name="uq_revisions_org_entry_number"
        ),
        ForeignKeyConstraint(
            ["org_id", "entry_id"],
            ["entries.org_id", "entries.id"],
            name="fk_revisions_entry_org",
            ondelete="CASCADE",
        ),
        UniqueConstraint("org_id", "entry_id", "id", name="uq_revisions_org_entry_id"),
        ForeignKeyConstraint(
            ["org_id", "entry_id", "base_revision_id"],
            ["revisions.org_id", "revisions.entry_id", "revisions.id"],
            name="fk_revisions_base_org_entry",
            ondelete="RESTRICT",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    org_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    entry_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False)
    payload_checksum: Mapped[str] = mapped_column(String(128), nullable=False)
    base_revision_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    created_by: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    entry: Mapped[Entry] = relationship(back_populates="revisions")


class PreviewSnapshot(Base):
    __tablename__ = "preview_snapshots"
    __table_args__ = (
        ForeignKeyConstraint(
            ["org_id", "site_id"], ["site_refs.org_id", "site_refs.id"],
            name="fk_preview_snapshots_site_org", ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["org_id", "entry_id", "revision_id"],
            ["revisions.org_id", "revisions.entry_id", "revisions.id"],
            name="fk_preview_snapshots_revision_org_entry", ondelete="RESTRICT",
        ),
        Index("ix_preview_snapshots_org_site_created", "org_id", "site_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    org_id: Mapped[str] = mapped_column(String(128), nullable=False)
    site_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    entry_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    revision_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    snapshot: Mapped[dict] = mapped_column(JSONB, nullable=False)
    snapshot_checksum: Mapped[str] = mapped_column(String(71), nullable=False)
    created_by: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class AuditEvent(Base):
    __tablename__ = "audit_events"
    __table_args__ = (
        ForeignKeyConstraint(
            ["org_id", "site_id"],
            ["site_refs.org_id", "site_refs.id"],
            name="fk_audit_events_site_org",
            ondelete="RESTRICT",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    org_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    site_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    actor_sub: Mapped[str] = mapped_column(String(128), nullable=False)
    action: Mapped[str] = mapped_column(String(128), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(128), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(128), nullable=False)
    result: Mapped[str] = mapped_column(String(64), nullable=False)
    request_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    metadata_json: Mapped[dict] = mapped_column(
        "metadata", JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
