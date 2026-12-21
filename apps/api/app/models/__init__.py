from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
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
    import_mode: Mapped[str] = mapped_column(String(12), nullable=False, server_default="stock")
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
            "uq_entries_active_catalog_source", "org_id", text("(catalog_control->>'source')"),
            "site_id", unique=True,
            postgresql_where=text("archived_at IS NULL AND catalog_control->>'source' IS NOT NULL"),
        ),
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
        UniqueConstraint("org_id", "site_id", "id", name="uq_entries_org_site_id"),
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
    catalog_control: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    website_position: Mapped[int | None] = mapped_column(Integer, nullable=True)
    website_visible: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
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


class MediaAsset(Base):
    __tablename__ = "media_assets"
    __table_args__ = (
        UniqueConstraint("org_id", "id", name="uq_media_assets_org_id"),
        UniqueConstraint("org_id", "site_id", "id", name="uq_media_assets_org_site_id"),
        ForeignKeyConstraint(
            ["org_id", "site_id"], ["site_refs.org_id", "site_refs.id"],
            name="fk_media_assets_site_org", ondelete="RESTRICT",
        ),
        Index("ix_media_assets_org_site_created", "org_id", "site_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    org_id: Mapped[str] = mapped_column(String(128), nullable=False)
    site_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    created_by: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    versions: Mapped[list[MediaVersion]] = relationship(back_populates="asset")


class MediaVersion(Base):
    __tablename__ = "media_versions"
    __table_args__ = (
        CheckConstraint("byte_size > 0", name="ck_media_versions_size_positive"),
        CheckConstraint("width > 0 AND height > 0", name="ck_media_versions_dimensions_positive"),
        UniqueConstraint("org_id", "site_id", "asset_id", "sha256", name="uq_media_versions_asset_sha"),
        UniqueConstraint("org_id", "site_id", "id", name="uq_media_versions_org_site_id"),
        ForeignKeyConstraint(
            ["org_id", "site_id", "asset_id"],
            ["media_assets.org_id", "media_assets.site_id", "media_assets.id"],
            name="fk_media_versions_asset_org_site", ondelete="RESTRICT",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    org_id: Mapped[str] = mapped_column(String(128), nullable=False)
    site_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    asset_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    byte_size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    media_type: Mapped[str] = mapped_column(String(128), nullable=False)
    width: Mapped[int] = mapped_column(Integer, nullable=False)
    height: Mapped[int] = mapped_column(Integer, nullable=False)
    original_key: Mapped[str] = mapped_column(String(1024), nullable=False)
    created_by: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())

    asset: Mapped[MediaAsset] = relationship(back_populates="versions")
    variants: Mapped[list[MediaVariant]] = relationship(back_populates="version")


class MediaVariant(Base):
    __tablename__ = "media_variants"
    __table_args__ = (
        CheckConstraint("byte_size > 0", name="ck_media_variants_size_positive"),
        CheckConstraint("width > 0 AND height > 0", name="ck_media_variants_dimensions_positive"),
        UniqueConstraint("org_id", "site_id", "version_id", "name", name="uq_media_variants_version_name"),
        UniqueConstraint("org_id", "site_id", "object_key", name="uq_media_variants_object_key"),
        ForeignKeyConstraint(
            ["org_id", "site_id", "version_id"],
            ["media_versions.org_id", "media_versions.site_id", "media_versions.id"],
            name="fk_media_variants_version_org_site", ondelete="RESTRICT",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    org_id: Mapped[str] = mapped_column(String(128), nullable=False)
    site_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    version_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    byte_size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    media_type: Mapped[str] = mapped_column(String(128), nullable=False)
    width: Mapped[int] = mapped_column(Integer, nullable=False)
    height: Mapped[int] = mapped_column(Integer, nullable=False)
    object_key: Mapped[str] = mapped_column(String(1024), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())

    version: Mapped[MediaVersion] = relationship(back_populates="variants")


class MediaUploadSession(Base):
    __tablename__ = "media_upload_sessions"
    __table_args__ = (
        CheckConstraint("declared_byte_size > 0", name="ck_media_upload_sessions_size_positive"),
        CheckConstraint("status IN ('pending', 'completed', 'failed')", name="ck_media_upload_sessions_status"),
        CheckConstraint(
            "(status = 'completed' AND version_id IS NOT NULL AND completed_at IS NOT NULL AND failure_code IS NULL) OR "
            "(status = 'failed' AND version_id IS NULL AND failure_code IS NOT NULL) OR "
            "(status = 'pending' AND version_id IS NULL AND completed_at IS NULL AND failure_code IS NULL)",
            name="ck_media_upload_sessions_state",
        ),
        UniqueConstraint(
            "org_id", "site_id", "asset_id", "declared_sha256",
            name="uq_media_upload_sessions_asset_sha",
        ),
        ForeignKeyConstraint(
            ["org_id", "site_id", "asset_id"],
            ["media_assets.org_id", "media_assets.site_id", "media_assets.id"],
            name="fk_media_upload_sessions_asset_org_site", ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["org_id", "site_id", "version_id"],
            ["media_versions.org_id", "media_versions.site_id", "media_versions.id"],
            name="fk_media_upload_sessions_version_org_site", ondelete="RESTRICT",
        ),
        Index("ix_media_upload_sessions_expiry", "status", "expires_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    org_id: Mapped[str] = mapped_column(String(128), nullable=False)
    site_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    asset_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    declared_media_type: Mapped[str] = mapped_column(String(128), nullable=False)
    declared_byte_size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    declared_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    object_key: Mapped[str] = mapped_column(String(1024), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    version_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    failure_code: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_by: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


RELEASE_STATUSES = ("queued", "delivering", "succeeded", "failed", "unknown")
OUTBOX_STATUSES = ("pending", "claimed", "completed", "failed", "superseded")
DELIVERY_ATTEMPT_STATUSES = ("delivering", "succeeded", "failed", "unknown")
RELEASE_ENVIRONMENT_PRODUCTION = "production"
RELEASE_STREAM_CONTENT = "content"
RELEASE_STREAM_CATALOG = "catalog"
RELEASE_STREAM_BLOG = "blog"
OUTBOX_TOPIC_RELEASE_DELIVER = "release.deliver"
# Initial delivery plus at most three automatic retries per outbox event.
RELEASE_RETRY_DELAYS_SECONDS = (30, 120, 600)
RELEASE_MAX_ATTEMPTS_PER_EVENT = 1 + len(RELEASE_RETRY_DELAYS_SECONDS)


def release_delivery_key(release_id: uuid.UUID, generation: int) -> str:
    if generation <= 1:
        return f"{OUTBOX_TOPIC_RELEASE_DELIVER}:{release_id}"
    return f"{OUTBOX_TOPIC_RELEASE_DELIVER}:{release_id}:retry:{generation}"



class Release(Base):
    __tablename__ = "releases"
    __table_args__ = (
        CheckConstraint(
            "status IN ('queued', 'delivering', 'succeeded', 'failed', 'unknown')",
            name="ck_releases_status",
        ),
        CheckConstraint("number >= 1", name="ck_releases_number_positive"),
        CheckConstraint(
            "stream IN ('content', 'catalog', 'blog')",
            name="ck_releases_stream",
        ),
        UniqueConstraint("org_id", "id", name="uq_releases_org_id"),
        UniqueConstraint("org_id", "site_id", "id", name="uq_releases_org_site_id"),
        UniqueConstraint(
            "org_id",
            "site_id",
            "environment",
            "stream",
            "id",
            name="uq_releases_org_site_env_stream_id",
        ),
        UniqueConstraint(
            "org_id",
            "site_id",
            "environment",
            "stream",
            "number",
            name="uq_releases_org_site_env_stream_number",
        ),
        ForeignKeyConstraint(
            ["org_id", "site_id"],
            ["site_refs.org_id", "site_refs.id"],
            name="fk_releases_site_org",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["org_id", "site_id", "environment", "stream", "rollback_of_id"],
            [
                "releases.org_id",
                "releases.site_id",
                "releases.environment",
                "releases.stream",
                "releases.id",
            ],
            name="fk_releases_rollback_of",
            ondelete="RESTRICT",
        ),
        Index(
            "ix_releases_org_site_env_stream_created",
            "org_id",
            "site_id",
            "environment",
            "stream",
            "created_at",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    org_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    site_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    environment: Mapped[str] = mapped_column(String(64), nullable=False)
    stream: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default=text("'content'")
    )
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    snapshot: Mapped[dict] = mapped_column(JSONB, nullable=False)
    manifest_checksum: Mapped[str] = mapped_column(String(71), nullable=False)
    rollback_of_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    created_by: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    observed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    items: Mapped[list[ReleaseItem]] = relationship(back_populates="release")


class ReleaseItem(Base):
    __tablename__ = "release_items"
    __table_args__ = (
        UniqueConstraint(
            "org_id",
            "release_id",
            "entry_id",
            name="uq_release_items_org_release_entry",
        ),
        ForeignKeyConstraint(
            ["org_id", "site_id", "release_id"],
            ["releases.org_id", "releases.site_id", "releases.id"],
            name="fk_release_items_release_org_site",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["org_id", "site_id", "entry_id"],
            ["entries.org_id", "entries.site_id", "entries.id"],
            name="fk_release_items_entry_org_site",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["org_id", "entry_id", "revision_id"],
            ["revisions.org_id", "revisions.entry_id", "revisions.id"],
            name="fk_release_items_revision_org_entry",
            ondelete="RESTRICT",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    org_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    site_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    release_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    entry_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    revision_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)

    release: Mapped[Release] = relationship(back_populates="items")


class OutboxEvent(Base):
    __tablename__ = "outbox_events"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'claimed', 'completed', 'failed', 'superseded')",
            name="ck_outbox_events_status",
        ),
        CheckConstraint("attempts >= 0", name="ck_outbox_events_attempts_nonneg"),
        UniqueConstraint("delivery_key", name="uq_outbox_events_delivery_key"),
        ForeignKeyConstraint(
            ["org_id", "aggregate_id"],
            ["releases.org_id", "releases.id"],
            name="fk_outbox_events_release_org",
            ondelete="CASCADE",
        ),
        Index("ix_outbox_events_available", "status", "available_at"),
        Index(
            "uq_outbox_events_active_org_aggregate_topic",
            "org_id",
            "aggregate_id",
            "topic",
            unique=True,
            postgresql_where=text("status IN ('pending', 'claimed')"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    org_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    topic: Mapped[str] = mapped_column(String(128), nullable=False)
    aggregate_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    delivery_key: Mapped[str] = mapped_column(String(255), nullable=False)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    claimed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class DeliveryAttempt(Base):
    __tablename__ = "delivery_attempts"
    __table_args__ = (
        CheckConstraint("attempt >= 1", name="ck_delivery_attempts_attempt_positive"),
        CheckConstraint(
            "status IN ('delivering', 'succeeded', 'failed', 'unknown')",
            name="ck_delivery_attempts_status",
        ),
        UniqueConstraint(
            "outbox_event_id",
            "attempt",
            name="uq_delivery_attempts_event_attempt",
        ),
        ForeignKeyConstraint(
            ["org_id", "release_id"],
            ["releases.org_id", "releases.id"],
            name="fk_delivery_attempts_release_org",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["outbox_event_id"],
            ["outbox_events.id"],
            name="fk_delivery_attempts_outbox",
            ondelete="CASCADE",
        ),
        Index("ix_delivery_attempts_release", "org_id", "release_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    org_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    release_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    outbox_event_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    attempt: Mapped[int] = mapped_column(Integer, nullable=False)
    request_id: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(128), nullable=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class ObservedDeployment(Base):
    __tablename__ = "observed_deployments"
    __table_args__ = (
        CheckConstraint(
            "stream IN ('content', 'catalog', 'blog')",
            name="ck_observed_deployments_stream",
        ),
        ForeignKeyConstraint(
            ["org_id", "site_id"],
            ["site_refs.org_id", "site_refs.id"],
            name="fk_observed_deployments_site_org",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["org_id", "site_id", "environment", "stream", "release_id"],
            [
                "releases.org_id",
                "releases.site_id",
                "releases.environment",
                "releases.stream",
                "releases.id",
            ],
            name="fk_observed_deployments_release_org_site_env_stream",
            ondelete="RESTRICT",
        ),
    )

    org_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    site_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    environment: Mapped[str] = mapped_column(String(64), primary_key=True)
    stream: Mapped[str] = mapped_column(
        String(32), primary_key=True, server_default=text("'content'")
    )
    release_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    manifest_checksum: Mapped[str] = mapped_column(String(71), nullable=False)
    observed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
