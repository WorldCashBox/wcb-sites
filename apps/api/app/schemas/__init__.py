from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class ErrorDetails(BaseModel):
    expected: str | None = None
    actual: str | None = None
    fields: list[dict[str, str]] | None = None
    count: int | None = None
    products: list[dict[str, Any]] | None = None


class ErrorBody(BaseModel):
    code: str
    message: str
    request_id: str
    details: ErrorDetails | None = None


class ErrorResponse(BaseModel):
    error: ErrorBody


class AuthMeOut(BaseModel):
    sub: str
    org_id: str
    email: str
    name: str
    role: str


class SiteOut(BaseModel):
    office_requests: bool = False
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
    website_visible: bool = True
    current_revision: RevisionOut | None
    release_id: uuid.UUID | None = None
    release_status: str | None = None


class CreateRevisionRequest(BaseModel):
    base_revision_id: uuid.UUID
    payload: dict[str, Any] = Field(default_factory=dict)


class CreateOptionalBaseRevisionRequest(BaseModel):
    base_revision_id: uuid.UUID | None = None
    payload: dict[str, Any] = Field(default_factory=dict)


class CatalogProductTaxonomyChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: str
    expected_revision_id: uuid.UUID
    action: Literal["reassign", "archive"]
    category: str | None = None
    subcategory: str | None = None


class CreateCatalogTaxonomyRevisionRequest(BaseModel):
    base_revision_id: uuid.UUID | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    product_changes: list[CatalogProductTaxonomyChange] = Field(
        default_factory=list, max_length=10000
    )


class ArchiveEntryRequest(BaseModel):
    expected_revision_id: uuid.UUID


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
    revision_id: uuid.UUID | None = None
    home_revision_id: uuid.UUID | None = None
    promotion_revision_ids: list[uuid.UUID] | None = None
    expected_observed_release_id: uuid.UUID | None = None


class RollbackReleaseRequest(BaseModel):
    expected_observed_release_id: uuid.UUID | None = None


class ReleaseItemOut(BaseModel):
    content_type: str
    schema_version: int
    entry_key: str
    revision_id: uuid.UUID


class ReleaseOut(BaseModel):
    id: uuid.UUID
    number: int
    status: str
    environment: str
    stream: str = "content"
    manifest_checksum: str
    rollback_of_id: uuid.UUID | None
    revision_id: uuid.UUID | None = None
    items: list[ReleaseItemOut] = Field(default_factory=list)
    created_by: str
    created_at: datetime
    observed_at: datetime | None = None


class CreateCatalogReleaseRequest(BaseModel):
    expected_observed_release_id: uuid.UUID | None = None


class SbisSyncItem(BaseModel):
    id: str
    name: str | None = None
    price: float | None = None
    stock: int | None = None
    inStock: bool | None = None
    priceUpdatedAt: str | None = None
    stockUpdatedAt: str | None = None
    sbisId: str | int | None = None
    sbisPriceListId: int | None = None
    sbisWarehouseId: str | int | None = None

    model_config = ConfigDict(extra="allow")


class SbisSyncRequest(BaseModel):
    items: list[dict[str, Any]] = Field(default_factory=list)


class SbisSyncOut(BaseModel):
    updated: int
    unchanged: int
    missing: int
    revision_ids: list[str] = Field(default_factory=list)


class BulkUpsertProductsRequest(BaseModel):
    items: list[dict[str, Any]] = Field(default_factory=list)


class BulkUpsertProductsOut(BaseModel):
    skipped: list[dict[str, str]] = Field(default_factory=list)
    created: int
    updated: int
    unchanged: int
    revision_ids: list[str] = Field(default_factory=list)


class ProductVisibilityChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: str
    expected_revision_id: uuid.UUID
    expected_website_visible: bool
    website_visible: bool


class ProductOrderRequest(BaseModel):
    expected_ids: list[uuid.UUID] = Field(min_length=1)
    ordered_ids: list[uuid.UUID] = Field(min_length=1)


class SetProductsVisibilityRequest(BaseModel):
    items: list[ProductVisibilityChange] = Field(min_length=1, max_length=10000)


class SetProductsVisibilityOut(BaseModel):
    updated: int
    unchanged: int


class CreateBlogReleaseRequest(BaseModel):
    expected_observed_release_id: uuid.UUID | None = None


class ArticleUpsertRequest(BaseModel):
    article: dict[str, Any]


class ArticleUpsertOut(BaseModel):
    status: str
    slug: str
    entry_id: str
    revision_id: str
    revision_number: int
    release_id: uuid.UUID | None = None
    release_status: str | None = None


class ArchiveArticleRequest(BaseModel):
    expected_revision_id: uuid.UUID | None = None


class HubIntegrationOut(BaseModel):
    status: str
    site_key: str
    hub_url: str
    deep_link: str
    last_success_at: datetime | None = None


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


class CreateMediaUploadRequest(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    media_type: str = Field(min_length=1, max_length=128)
    byte_size: int = Field(gt=0)
    sha256: str = Field(min_length=64, max_length=64)
    title: str | None = Field(default=None, max_length=255)


class MediaUploadIntentOut(BaseModel):
    session_id: uuid.UUID
    asset_id: uuid.UUID
    expires_at: datetime
    upload_url: str
    upload_headers: dict[str, str]


class MediaVariantOut(BaseModel):
    id: uuid.UUID
    name: str
    sha256: str
    byte_size: int
    media_type: str
    width: int
    height: int
    url: str


class MediaVersionOut(BaseModel):
    id: uuid.UUID
    sha256: str
    byte_size: int
    media_type: str
    width: int
    height: int
    created_by: str
    created_at: datetime
    variants: list[MediaVariantOut]


class CatalogMediaUploadOut(MediaVersionOut):
    asset_id: uuid.UUID


class MediaAssetOut(BaseModel):
    id: uuid.UUID
    title: str
    created_by: str
    created_at: datetime
    archived_at: datetime | None
    versions: list[MediaVersionOut]
