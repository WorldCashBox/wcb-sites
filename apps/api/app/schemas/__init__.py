from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ErrorDetails(BaseModel):
    expected: str | None = None
    actual: str | None = None
    fields: list[dict[str, str]] | None = None


class ErrorBody(BaseModel):
    code: str
    message: str
    request_id: str
    details: ErrorDetails | None = None


class ErrorResponse(BaseModel):
    error: ErrorBody


class SiteOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    org_id: str
    site_key: str
    name: str
    origins: dict[str, Any]
    active: bool
    registry_id: uuid.UUID | None = None
    registry_version: int | None = None
    registry_synced_at: datetime | None = None


class RegistryReconcileOut(BaseModel):
    remote_count: int
    created: int
    adopted: int
    updated: int
    unchanged: int
    unmanaged: int


class ContentTypeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    key: str
    schema_version: int
    active: bool


class RevisionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    number: int
    payload: dict[str, Any]
    payload_checksum: str
    base_revision_id: uuid.UUID | None
    created_by: str
    created_at: datetime


class EntryOut(BaseModel):
    id: uuid.UUID
    site_key: str
    content_type: str
    schema_version: int
    entry_key: str
    current_revision: RevisionOut | None


class CreateRevisionRequest(BaseModel):
    base_revision_id: uuid.UUID
    payload: dict[str, Any] = Field(default_factory=dict)


class CreatePreviewRequest(BaseModel):
    revision_id: uuid.UUID


class PreviewOut(BaseModel):
    id: uuid.UUID
    revision_id: uuid.UUID
    expires_at: datetime
    delivery_status: str
    preview_url: str | None = None
    error_code: str | None = None


class AuditEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: uuid.UUID
    actor_sub: str
    action: str
    entity_type: str
    entity_id: str
    result: str
    request_id: str
    metadata: dict[str, Any] = Field(
        validation_alias="metadata_json",
        serialization_alias="metadata",
    )
    created_at: datetime


class CreateReleaseRequest(BaseModel):
    revision_id: uuid.UUID
    expected_observed_release_id: uuid.UUID | None = None


class RollbackReleaseRequest(BaseModel):
    expected_observed_release_id: uuid.UUID | None = None


class ReleaseOut(BaseModel):
    id: uuid.UUID
    number: int
    status: str
    environment: str
    manifest_checksum: str
    rollback_of_id: uuid.UUID | None
    revision_id: uuid.UUID
    created_by: str
    created_at: datetime
    observed_at: datetime | None = None


class DesiredReleaseOut(BaseModel):
    id: uuid.UUID
    number: int
    status: str
    manifest_checksum: str
    created_at: datetime


class ObservedDeploymentOut(BaseModel):
    release_id: uuid.UUID
    manifest_checksum: str
    observed_at: datetime


class DeploymentOut(BaseModel):
    desired: DesiredReleaseOut | None
    observed: ObservedDeploymentOut | None
    sync_state: str
    environment: str
