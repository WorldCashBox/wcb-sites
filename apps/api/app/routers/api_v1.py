from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.config import Settings
from app.deps import (
    db_dep,
    office_registry_client,
    preview_delivery_client,
    require_admin,
    require_edit,
    require_publish,
    require_read,
    require_rollback,
    request_id_dep,
    sites_service,
)
from app.schemas import (
    AuditEventOut,
    ContentTypeOut,
    CreateReleaseRequest,
    CreateRevisionRequest,
    CreatePreviewRequest,
    DeploymentOut,
    DesiredReleaseOut,
    EntryOut,
    ErrorBody,
    ErrorDetails,
    ErrorResponse,
    ObservedDeploymentOut,
    RegistryReconcileOut,
    ReleaseOut,
    RollbackReleaseRequest,
    RevisionOut,
    PreviewOut,
    SiteOut,
)
from app.deps import settings_dep
from app.integrations.office_registry import OfficeRegistryClient, OfficeRegistryError
from app.integrations.preview_delivery import PreviewDeliveryClient, PreviewDeliveryError
from app.integrations.preview_url import signed_preview_url
from app.security import Principal, extract_access_token
from app.services.registry import RegistryReconcileError, RegistryReconciler
from app.services.sites import ServiceError, SitesService

router = APIRouter(prefix="/api/v1")


def _error_response(
    *,
    status_code: int,
    code: str,
    message: str,
    request_id: str,
    details: dict | None = None,
) -> JSONResponse:
    detail_obj = None
    if details:
        detail_obj = ErrorDetails(
            expected=details.get("expected"),
            actual=details.get("actual"),
            fields=details.get("fields"),
        )
    body = ErrorResponse(
        error=ErrorBody(
            code=code,
            message=message,
            request_id=request_id,
            details=detail_obj,
        )
    )
    return JSONResponse(status_code=status_code, content=body.model_dump())


@router.get("/sites", response_model=list[SiteOut])
def list_sites(
    principal: Principal = Depends(require_read),
    service: SitesService = Depends(sites_service),
):
    return service.list_sites(principal.org_id)


@router.post("/registry/reconcile", response_model=RegistryReconcileOut)
def reconcile_registry(
    request: Request,
    principal: Principal = Depends(require_admin),
    db: Session = Depends(db_dep),
    client: OfficeRegistryClient = Depends(office_registry_client),
    settings: Settings = Depends(settings_dep),
    request_id: str = Depends(request_id_dep),
) -> RegistryReconcileOut | JSONResponse:
    access_token = extract_access_token(request, settings)
    try:
        remote_sites = client.fetch_sites(
            access_token=access_token,
            org_id=principal.org_id,
            request_id=request_id,
        )
        result = RegistryReconciler(db).reconcile(
            org_id=principal.org_id,
            actor_sub=principal.sub,
            request_id=request_id,
            remote_sites=remote_sites,
        )
    except (OfficeRegistryError, RegistryReconcileError) as exc:
        return _error_response(
            status_code=exc.status_code,
            code=exc.code,
            message=exc.message,
            request_id=request_id,
        )
    return RegistryReconcileOut(
        remote_count=result.remote_count,
        created=result.created,
        adopted=result.adopted,
        updated=result.updated,
        unchanged=result.unchanged,
        unmanaged=result.unmanaged,
    )


@router.get("/sites/{site_key}/content-types", response_model=list[ContentTypeOut])
def list_content_types(
    site_key: str,
    principal: Principal = Depends(require_read),
    service: SitesService = Depends(sites_service),
    request_id: str = Depends(request_id_dep),
):
    try:
        return service.list_content_types(principal.org_id, site_key)
    except ServiceError as exc:
        return _error_response(
            status_code=exc.status_code,
            code=exc.code,
            message=exc.message,
            request_id=request_id,
            details=exc.details,
        )


@router.get("/sites/{site_key}/entries/site-settings", response_model=EntryOut)
def get_site_settings(
    site_key: str,
    principal: Principal = Depends(require_read),
    service: SitesService = Depends(sites_service),
    request_id: str = Depends(request_id_dep),
):
    try:
        site, content_type, entry, head = service.get_site_settings_entry(
            principal.org_id, site_key
        )
    except ServiceError as exc:
        return _error_response(
            status_code=exc.status_code,
            code=exc.code,
            message=exc.message,
            request_id=request_id,
            details=exc.details,
        )

    return EntryOut(
        id=entry.id,
        site_key=site.site_key,
        content_type=content_type.key,
        schema_version=content_type.schema_version,
        entry_key=entry.entry_key,
        current_revision=RevisionOut.model_validate(head) if head else None,
    )


@router.get("/sites/{site_key}/entries/home", response_model=EntryOut)
def get_page_home(
    site_key: str,
    principal: Principal = Depends(require_read),
    service: SitesService = Depends(sites_service),
    request_id: str = Depends(request_id_dep),
):
    try:
        site, content_type, entry, head = service.get_page_home_entry(
            principal.org_id, site_key
        )
    except ServiceError as exc:
        return _error_response(status_code=exc.status_code, code=exc.code,
            message=exc.message, request_id=request_id, details=exc.details)
    return EntryOut(id=entry.id, site_key=site.site_key, content_type=content_type.key,
        schema_version=content_type.schema_version, entry_key=entry.entry_key,
        current_revision=RevisionOut.model_validate(head) if head else None)


@router.post(
    "/sites/{site_key}/entries/site-settings/revisions",
    response_model=RevisionOut,
)
def create_site_settings_revision(
    site_key: str,
    body: CreateRevisionRequest,
    principal: Principal = Depends(require_edit),
    service: SitesService = Depends(sites_service),
    request_id: str = Depends(request_id_dep),
):
    try:
        _, _, _, revision = service.create_site_settings_revision(
            org_id=principal.org_id,
            site_key=site_key,
            actor_sub=principal.sub,
            base_revision_id=body.base_revision_id,
            payload=body.payload,
            request_id=request_id,
        )
    except ServiceError as exc:
        return _error_response(
            status_code=exc.status_code,
            code=exc.code,
            message=exc.message,
            request_id=request_id,
            details=exc.details,
        )
    return RevisionOut.model_validate(revision)


@router.post("/sites/{site_key}/entries/home/revisions", response_model=RevisionOut)
def create_page_home_revision(
    site_key: str, body: CreateRevisionRequest,
    principal: Principal = Depends(require_edit),
    service: SitesService = Depends(sites_service),
    request_id: str = Depends(request_id_dep),
):
    try:
        _, _, _, revision = service.create_page_home_revision(
            org_id=principal.org_id, site_key=site_key, actor_sub=principal.sub,
            base_revision_id=body.base_revision_id, payload=body.payload,
            request_id=request_id,
        )
    except ServiceError as exc:
        return _error_response(status_code=exc.status_code, code=exc.code,
            message=exc.message, request_id=request_id, details=exc.details)
    return RevisionOut.model_validate(revision)


def _deliver_preview(preview, client: PreviewDeliveryClient, settings: Settings) -> JSONResponse:
    try:
        client.deliver(preview.snapshot)
        result = PreviewOut(
            id=preview.id, revision_id=preview.revision_id,
            expires_at=preview.expires_at, delivery_status="delivered",
            preview_url=signed_preview_url(
                preview=preview, origin=settings.preview_site_origin,
                delivery_secret=settings.preview_delivery_secret,
            ),
        )
        status = 200
    except PreviewDeliveryError as exc:
        result = PreviewOut(
            id=preview.id, revision_id=preview.revision_id,
            expires_at=preview.expires_at,
            delivery_status="unknown" if exc.code == "preview_delivery_unknown" else "failed",
            error_code=exc.code,
        )
        status = 202
    return JSONResponse(status_code=status, content=result.model_dump(mode="json"),
                        headers={"Cache-Control": "private, no-store"})


@router.post("/sites/{site_key}/previews", response_model=PreviewOut)
def create_page_home_preview(
    site_key: str, body: CreatePreviewRequest,
    principal: Principal = Depends(require_edit),
    service: SitesService = Depends(sites_service),
    client: PreviewDeliveryClient = Depends(preview_delivery_client),
    settings: Settings = Depends(settings_dep),
    request_id: str = Depends(request_id_dep),
):
    try:
        service.get_page_home_entry(principal.org_id, site_key)
        renderer_build = client.renderer_build()
        preview = service.create_page_home_preview(
            org_id=principal.org_id, site_key=site_key, actor_sub=principal.sub,
            revision_id=body.revision_id, renderer_build=renderer_build,
            request_id=request_id,
        )
    except ServiceError as exc:
        return _error_response(status_code=exc.status_code, code=exc.code,
                               message=exc.message, request_id=request_id, details=exc.details)
    except PreviewDeliveryError as exc:
        return _error_response(status_code=503, code=exc.code,
                               message=exc.message, request_id=request_id)
    return _deliver_preview(preview, client, settings)


@router.post("/sites/{site_key}/previews/{preview_id}/deliver", response_model=PreviewOut)
def retry_page_home_preview(
    site_key: str, preview_id: uuid.UUID,
    principal: Principal = Depends(require_edit),
    service: SitesService = Depends(sites_service),
    client: PreviewDeliveryClient = Depends(preview_delivery_client),
    settings: Settings = Depends(settings_dep),
    request_id: str = Depends(request_id_dep),
):
    try:
        preview = service.get_page_home_preview(
            org_id=principal.org_id, site_key=site_key, preview_id=preview_id,
        )
    except ServiceError as exc:
        return _error_response(status_code=exc.status_code, code=exc.code,
                               message=exc.message, request_id=request_id, details=exc.details)
    return _deliver_preview(preview, client, settings)


@router.get("/sites/{site_key}/audit", response_model=list[AuditEventOut])
def list_audit(
    site_key: str,
    principal: Principal = Depends(require_read),
    service: SitesService = Depends(sites_service),
    request_id: str = Depends(request_id_dep),
):
    try:
        events = service.list_audit(principal.org_id, site_key)
    except ServiceError as exc:
        return _error_response(
            status_code=exc.status_code,
            code=exc.code,
            message=exc.message,
            request_id=request_id,
            details=exc.details,
        )
    return [AuditEventOut.model_validate(event) for event in events]


def _release_out(release, item) -> ReleaseOut:
    return ReleaseOut(
        id=release.id,
        number=release.number,
        status=release.status,
        environment=release.environment,
        manifest_checksum=release.manifest_checksum,
        rollback_of_id=release.rollback_of_id,
        revision_id=item.revision_id,
        created_by=release.created_by,
        created_at=release.created_at,
        observed_at=release.observed_at,
    )


@router.get("/sites/{site_key}/releases", response_model=list[ReleaseOut])
def list_releases(
    site_key: str,
    principal: Principal = Depends(require_read),
    service: SitesService = Depends(sites_service),
    request_id: str = Depends(request_id_dep),
):
    try:
        rows = service.list_releases(principal.org_id, site_key)
    except ServiceError as exc:
        return _error_response(
            status_code=exc.status_code,
            code=exc.code,
            message=exc.message,
            request_id=request_id,
            details=exc.details,
        )
    return [_release_out(release, item) for release, item in rows]


@router.post("/sites/{site_key}/releases", response_model=ReleaseOut)
def create_release(
    site_key: str,
    body: CreateReleaseRequest,
    principal: Principal = Depends(require_publish),
    service: SitesService = Depends(sites_service),
    request_id: str = Depends(request_id_dep),
):
    try:
        release, item = service.create_page_home_release(
            org_id=principal.org_id,
            site_key=site_key,
            actor_sub=principal.sub,
            revision_id=body.revision_id,
            expected_observed_release_id=body.expected_observed_release_id,
            request_id=request_id,
        )
    except ServiceError as exc:
        return _error_response(
            status_code=exc.status_code,
            code=exc.code,
            message=exc.message,
            request_id=request_id,
            details=exc.details,
        )
    return _release_out(release, item)


@router.post(
    "/sites/{site_key}/releases/{release_id}/rollback",
    response_model=ReleaseOut,
)
def rollback_release(
    site_key: str,
    release_id: uuid.UUID,
    body: RollbackReleaseRequest,
    principal: Principal = Depends(require_rollback),
    service: SitesService = Depends(sites_service),
    request_id: str = Depends(request_id_dep),
):
    try:
        release, item = service.rollback_release(
            org_id=principal.org_id,
            site_key=site_key,
            actor_sub=principal.sub,
            target_release_id=release_id,
            expected_observed_release_id=body.expected_observed_release_id,
            request_id=request_id,
        )
    except ServiceError as exc:
        return _error_response(
            status_code=exc.status_code,
            code=exc.code,
            message=exc.message,
            request_id=request_id,
            details=exc.details,
        )
    return _release_out(release, item)


@router.post(
    "/sites/{site_key}/releases/{release_id}/retry",
    response_model=ReleaseOut,
)
def retry_release(
    site_key: str,
    release_id: uuid.UUID,
    principal: Principal = Depends(require_publish),
    service: SitesService = Depends(sites_service),
    request_id: str = Depends(request_id_dep),
):
    try:
        release, item = service.retry_release(
            org_id=principal.org_id,
            site_key=site_key,
            actor_sub=principal.sub,
            release_id=release_id,
            request_id=request_id,
        )
    except ServiceError as exc:
        return _error_response(
            status_code=exc.status_code,
            code=exc.code,
            message=exc.message,
            request_id=request_id,
            details=exc.details,
        )
    return _release_out(release, item)


@router.get("/sites/{site_key}/deployment", response_model=DeploymentOut)
def get_deployment(
    site_key: str,
    principal: Principal = Depends(require_read),
    service: SitesService = Depends(sites_service),
    request_id: str = Depends(request_id_dep),
):
    try:
        _, environment, desired, observed, sync_state = service.get_deployment(
            principal.org_id, site_key
        )
    except ServiceError as exc:
        return _error_response(
            status_code=exc.status_code,
            code=exc.code,
            message=exc.message,
            request_id=request_id,
            details=exc.details,
        )
    return DeploymentOut(
        desired=(
            DesiredReleaseOut(
                id=desired.id,
                number=desired.number,
                status=desired.status,
                manifest_checksum=desired.manifest_checksum,
                created_at=desired.created_at,
            )
            if desired is not None
            else None
        ),
        observed=(
            ObservedDeploymentOut(
                release_id=observed.release_id,
                manifest_checksum=observed.manifest_checksum,
                observed_at=observed.observed_at,
            )
            if observed is not None
            else None
        ),
        sync_state=sync_state,
        environment=environment,
    )