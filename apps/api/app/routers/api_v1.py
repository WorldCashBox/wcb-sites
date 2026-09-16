from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.config import Settings
from app.deps import (
    db_dep,
    office_registry_client,
    require_admin,
    require_edit,
    require_read,
    request_id_dep,
    sites_service,
)
from app.schemas import (
    AuditEventOut,
    ContentTypeOut,
    CreateRevisionRequest,
    EntryOut,
    ErrorBody,
    ErrorDetails,
    ErrorResponse,
    RegistryReconcileOut,
    RevisionOut,
    SiteOut,
)
from app.deps import settings_dep
from app.integrations.office_registry import OfficeRegistryClient, OfficeRegistryError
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
