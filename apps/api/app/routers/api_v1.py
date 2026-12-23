from __future__ import annotations

import uuid

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.config import Settings
from app.integrations import office_requests
from app.routers.catalog_control import router as control_router
from app.routers.leads import router as leads_router
from app.routers.chatbots import router as chatbots_router
from app.deps import (
    db_dep,
    office_registry_client,
    preview_delivery_client,
    require_admin,
    require_catalog_edit,
    require_catalog_read,
    require_edit,
    require_publish,
    require_read,
    require_rollback,
    require_sbis_sync_edit,
    assert_sbis_machine_scope,
    require_article_sync_edit,
    require_article_sync_read,
    assert_article_machine_scope,
    request_id_dep,
    media_service,
    sites_service,
)
from app.schemas import (
    AuthMeOut,
    AuditEventOut,
    ArchiveEntryRequest,
    ArchiveArticleRequest,
    ArticleUpsertOut,
    ArticleUpsertRequest,
    ContentTypeOut,
    CatalogMediaUploadOut,
    CreateBlogReleaseRequest,
    CreateCatalogReleaseRequest,
    CreateCatalogTaxonomyRevisionRequest,
    CreateOptionalBaseRevisionRequest,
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
    ReleaseItemOut,
    ReleaseOut,
    RollbackReleaseRequest,
    RevisionOut,
    PreviewOut,
    SbisSyncOut,
    BulkUpsertProductsOut,
    BulkUpsertProductsRequest,
    SetProductsVisibilityOut,
    ProductOrderRequest,
    SetProductsVisibilityRequest,
    SbisSyncRequest,
    SiteOut,
    HubIntegrationOut,
    CreateMediaUploadRequest,
    MediaAssetOut,
    MediaUploadIntentOut,
    MediaVariantOut,
    MediaVersionOut,
)
from app.deps import settings_dep
from app.routers.catalog_directory import router as catalog_directory_router
from app.integrations.office_registry import OfficeRegistryClient, OfficeRegistryError
from app.integrations.preview_delivery import PreviewDeliveryClient, PreviewDeliveryError
from app.integrations.preview_url import signed_preview_url
from app.security import Principal, extract_access_token
from app.services.registry import RegistryReconcileError, RegistryReconciler
from app.services.sites import ServiceError, SitesService
from app.services.media import MediaService

router = APIRouter(prefix="/api/v1")
router.include_router(control_router)
router.include_router(leads_router)
router.include_router(chatbots_router)
router.include_router(catalog_directory_router)


def _clear_office_cookies(response: JSONResponse, settings: Settings) -> None:
    """Drop Office SSO cookies. Domain must match how Office set them."""
    names = (settings.office_access_cookie, settings.office_refresh_cookie)
    domain = (settings.office_cookie_domain or "").strip() or None
    for name in names:
        if not name:
            continue
        response.delete_cookie(name, path="/")
        if domain:
            response.delete_cookie(name, path="/", domain=domain)


@router.get("/auth/me", response_model=AuthMeOut)
def auth_me(principal: Principal = Depends(require_read)) -> AuthMeOut:
    if principal.is_machine:
        raise HTTPException(
            status_code=403,
            detail={"code": "machine_forbidden"},
        )
    return AuthMeOut(
        sub=principal.sub,
        org_id=principal.org_id,
        email=principal.email,
        name=principal.name,
        role=principal.role,
    )


@router.post("/auth/logout")
async def auth_logout(
    request: Request,
    settings: Settings = Depends(settings_dep),
) -> JSONResponse:
    """Revoke the Office session before clearing shared browser cookies."""
    cookies = {
        name: request.cookies[name]
        for name in (settings.office_access_cookie, settings.office_refresh_cookie)
        if request.cookies.get(name)
    }
    if cookies:
        try:
            async with httpx.AsyncClient(timeout=5.0, follow_redirects=False) as client:
                office_response = await client.post(
                    settings.office_url.rstrip("/") + "/api/v1/auth/logout",
                    cookies=cookies,
                    headers={
                        "Accept": "application/json",
                        "Origin": settings.sites_web_origin,
                    },
                )
        except httpx.HTTPError as exc:
            raise HTTPException(
                status_code=503,
                detail={"code": "office_logout_unavailable"},
            ) from exc
        if not office_response.is_success:
            status_code = 403 if office_response.status_code == 403 else 503
            raise HTTPException(
                status_code=status_code,
                detail={"code": "office_logout_failed"},
            )

    response = JSONResponse({"ok": True})
    _clear_office_cookies(response, settings)
    return response


def _entry_out(
    site,
    content_type,
    entry,
    head,
    *,
    release_id=None,
    release_status=None,
) -> EntryOut:
    return EntryOut(
        id=entry.id, site_key=site.site_key, content_type=content_type.key,
        schema_version=content_type.schema_version, entry_key=entry.entry_key,
        website_visible=entry.website_visible,
        current_revision=RevisionOut.model_validate(head) if head else None,
        release_id=release_id,
        release_status=release_status,
    )


def _media_version_out(version, service: MediaService) -> MediaVersionOut:
    return MediaVersionOut(
        id=version.id, sha256=version.sha256, byte_size=version.byte_size,
        media_type=version.media_type, width=version.width, height=version.height,
        created_by=version.created_by, created_at=version.created_at,
        variants=[
            MediaVariantOut(
                id=item.id, name=item.name, sha256=item.sha256,
                byte_size=item.byte_size, media_type=item.media_type,
                width=item.width, height=item.height,
                url=service.variant_url(item),
            )
            for item in sorted(version.variants, key=lambda value: value.name)
        ],
    )


def _media_asset_out(asset, service: MediaService) -> MediaAssetOut:
    return MediaAssetOut(
        id=asset.id, title=asset.title, created_by=asset.created_by,
        created_at=asset.created_at, archived_at=asset.archived_at,
        versions=[
            _media_version_out(version, service)
            for version in sorted(asset.versions, key=lambda value: value.created_at)
        ],
    )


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
            count=details.get("count"),
            products=details.get("products"),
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
    settings: Settings = Depends(settings_dep),
):
    return [
        SiteOut.model_validate(site).model_copy(update={
            "office_requests": office_requests.enabled(settings, principal.org_id, site.site_key)
        })
        for site in service.list_sites(principal.org_id)
    ]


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


@router.get("/sites/{site_key}/entries/home-v2", response_model=EntryOut)
def get_page_home_v2(
    site_key: str,
    principal: Principal = Depends(require_read),
    service: SitesService = Depends(sites_service),
    request_id: str = Depends(request_id_dep),
):
    try:
        site, content_type, entry, head = service.get_page_home_v2_entry(
            principal.org_id, site_key
        )
    except ServiceError as exc:
        return _error_response(
            status_code=exc.status_code, code=exc.code, message=exc.message,
            request_id=request_id, details=exc.details,
        )
    return _entry_out(site, content_type, entry, head)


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


@router.post("/sites/{site_key}/entries/home-v2/revisions", response_model=RevisionOut)
def create_page_home_v2_revision(
    site_key: str, body: CreateOptionalBaseRevisionRequest,
    principal: Principal = Depends(require_edit),
    service: SitesService = Depends(sites_service),
    request_id: str = Depends(request_id_dep),
):
    try:
        _, _, _, revision = service.create_page_home_v2_revision(
            org_id=principal.org_id, site_key=site_key, actor_sub=principal.sub,
            base_revision_id=body.base_revision_id, payload=body.payload,
            request_id=request_id,
        )
    except ServiceError as exc:
        return _error_response(
            status_code=exc.status_code, code=exc.code, message=exc.message,
            request_id=request_id, details=exc.details,
        )
    return RevisionOut.model_validate(revision)


@router.get("/sites/{site_key}/promotions", response_model=list[EntryOut])
def list_promotions(
    site_key: str,
    principal: Principal = Depends(require_read),
    service: SitesService = Depends(sites_service),
    request_id: str = Depends(request_id_dep),
):
    try:
        site, content_type, rows = service.list_promotions(
            principal.org_id, site_key
        )
    except ServiceError as exc:
        return _error_response(
            status_code=exc.status_code, code=exc.code, message=exc.message,
            request_id=request_id, details=exc.details,
        )
    return [_entry_out(site, content_type, entry, head) for entry, head in rows]


@router.post("/sites/{site_key}/promotions", response_model=RevisionOut)
def create_promotion(
    site_key: str, body: CreateOptionalBaseRevisionRequest,
    principal: Principal = Depends(require_edit),
    service: SitesService = Depends(sites_service),
    request_id: str = Depends(request_id_dep),
):
    legacy_id = body.payload.get("id")
    if isinstance(legacy_id, bool) or not isinstance(legacy_id, int):
        return _error_response(
            status_code=422, code="promotion_id_invalid",
            message="Promotion payload requires an integer legacy id",
            request_id=request_id,
        )
    try:
        _, _, _, revision = service.create_promotion_revision(
            org_id=principal.org_id, site_key=site_key, actor_sub=principal.sub,
            legacy_id=legacy_id, base_revision_id=body.base_revision_id,
            payload=body.payload, request_id=request_id,
        )
    except ServiceError as exc:
        return _error_response(
            status_code=exc.status_code, code=exc.code, message=exc.message,
            request_id=request_id, details=exc.details,
        )
    return RevisionOut.model_validate(revision)


@router.get("/sites/{site_key}/promotions/{legacy_id}", response_model=EntryOut)
def get_promotion(
    site_key: str, legacy_id: int,
    principal: Principal = Depends(require_read),
    service: SitesService = Depends(sites_service),
    request_id: str = Depends(request_id_dep),
):
    try:
        site, content_type, entry, head = service.get_promotion_entry(
            principal.org_id, site_key, legacy_id
        )
    except ServiceError as exc:
        return _error_response(
            status_code=exc.status_code, code=exc.code, message=exc.message,
            request_id=request_id, details=exc.details,
        )
    return _entry_out(site, content_type, entry, head)


@router.post("/sites/{site_key}/promotions/{legacy_id}/revisions", response_model=RevisionOut)
def create_promotion_revision(
    site_key: str, legacy_id: int, body: CreateOptionalBaseRevisionRequest,
    principal: Principal = Depends(require_edit),
    service: SitesService = Depends(sites_service),
    request_id: str = Depends(request_id_dep),
):
    try:
        _, _, _, revision = service.create_promotion_revision(
            org_id=principal.org_id, site_key=site_key, actor_sub=principal.sub,
            legacy_id=legacy_id, base_revision_id=body.base_revision_id,
            payload=body.payload, request_id=request_id,
        )
    except ServiceError as exc:
        return _error_response(
            status_code=exc.status_code, code=exc.code, message=exc.message,
            request_id=request_id, details=exc.details,
        )
    return RevisionOut.model_validate(revision)


@router.post("/sites/{site_key}/promotions/{legacy_id}/archive", response_model=EntryOut)
def archive_promotion(
    site_key: str, legacy_id: int, body: ArchiveEntryRequest,
    principal: Principal = Depends(require_edit),
    service: SitesService = Depends(sites_service),
    request_id: str = Depends(request_id_dep),
):
    try:
        site, entry, head = service.archive_promotion(
            org_id=principal.org_id, site_key=site_key, actor_sub=principal.sub,
            legacy_id=legacy_id, expected_revision_id=body.expected_revision_id,
            request_id=request_id,
        )
        content_type = service.content_types.get(
            principal.org_id, site.id, "promotion", 1
        )
        if content_type is None:
            raise ServiceError(404, "content_type_not_found", "promotion@1 not found")
    except ServiceError as exc:
        return _error_response(
            status_code=exc.status_code, code=exc.code, message=exc.message,
            request_id=request_id, details=exc.details,
        )
    return _entry_out(site, content_type, entry, head)


@router.get("/sites/{site_key}/catalog/taxonomy", response_model=EntryOut)
def get_catalog_taxonomy(
    site_key: str,
    principal: Principal = Depends(require_catalog_read),
    service: SitesService = Depends(sites_service),
    request_id: str = Depends(request_id_dep),
):
    try:
        site, content_type, entry, head = service.get_catalog_taxonomy(
            principal.org_id, site_key
        )
        return _entry_out(site, content_type, entry, head)
    except ServiceError as exc:
        return _error_response(
            status_code=exc.status_code, code=exc.code, message=exc.message,
            request_id=request_id, details=exc.details,
        )


@router.post("/sites/{site_key}/catalog/taxonomy/revisions", response_model=RevisionOut)
def create_catalog_taxonomy_revision(
    site_key: str,
    body: CreateCatalogTaxonomyRevisionRequest,
    principal: Principal = Depends(require_catalog_edit),
    service: SitesService = Depends(sites_service),
    request_id: str = Depends(request_id_dep),
):
    try:
        _, _, _, revision = service.create_catalog_taxonomy_revision(
            org_id=principal.org_id,
            site_key=site_key,
            actor_sub=principal.sub,
            base_revision_id=body.base_revision_id,
            payload=body.payload,
            request_id=request_id,
            product_changes=[change.model_dump() for change in body.product_changes],
        )
        return RevisionOut.model_validate(revision)
    except ServiceError as exc:
        return _error_response(
            status_code=exc.status_code, code=exc.code, message=exc.message,
            request_id=request_id, details=exc.details,
        )


@router.get("/sites/{site_key}/products", response_model=list[EntryOut])
def list_products(
    site_key: str,
    principal: Principal = Depends(require_catalog_read),
    service: SitesService = Depends(sites_service),
    request_id: str = Depends(request_id_dep),
):
    try:
        site, content_type, rows = service.list_products(principal.org_id, site_key)
        return [_entry_out(site, content_type, entry, head) for entry, head in rows]
    except ServiceError as exc:
        return _error_response(
            status_code=exc.status_code, code=exc.code, message=exc.message,
            request_id=request_id, details=exc.details,
        )


async def _request_sbis_import(
    *,
    method: str,
    settings: Settings,
    request_id: str,
) -> dict | JSONResponse:
    secret = settings.sbis_site_import_secret.strip()
    if len(secret) < 32:
        return _error_response(
            status_code=503,
            code="sbis_import_not_configured",
            message="SBIS product import is not configured",
            request_id=request_id,
        )

    try:
        async with httpx.AsyncClient(timeout=10.0, follow_redirects=False) as client:
            response = await client.request(
                method,
                settings.sbis_site_import_url,
                headers={"Authorization": f"Bearer {secret}", "Accept": "application/json"},
                json={"force": False} if method == "POST" else None,
            )
    except httpx.TimeoutException:
        return _error_response(
            status_code=504,
            code="sbis_import_timeout",
            message="WorldCashBox did not respond to the import request",
            request_id=request_id,
        )
    except httpx.RequestError:
        return _error_response(
            status_code=502,
            code="sbis_import_unavailable",
            message="WorldCashBox import endpoint is unavailable",
            request_id=request_id,
        )

    try:
        payload = response.json()
    except ValueError:
        payload = None
    if not isinstance(payload, dict):
        return _error_response(
            status_code=502,
            code="sbis_import_invalid_response",
            message="WorldCashBox returned an invalid import response",
            request_id=request_id,
        )

    if method == "POST" and response.status_code == 409:
        status = payload.get("status")
        if isinstance(status, dict) and status.get("status") == "running":
            return {"started": False, "status": status}
    if not response.is_success:
        return _error_response(
            status_code=502,
            code="sbis_import_upstream_error",
            message="WorldCashBox rejected the import request",
            request_id=request_id,
        )
    return payload


@router.get("/sites/{site_key}/products/taxonomy-summary")
def product_taxonomy_summary(
    site_key: str,
    principal: Principal = Depends(require_catalog_read),
    service: SitesService = Depends(sites_service),
    request_id: str = Depends(request_id_dep),
):
    try:
        rows = service.list_product_taxonomy(principal.org_id, site_key)
        return [
            {
                "id": row[0], "entry_key": row[1], "website_visible": row[2],
                "current_revision": {
                    "id": row[3], "number": row[4],
                    "payload": {"id": row[5], "name": row[6], "category": row[7], "subcategory": row[8]},
                } if row[3] else None,
            }
            for row in rows
        ]
    except ServiceError as exc:
        return _error_response(status_code=exc.status_code, code=exc.code,
                               message=exc.message, request_id=request_id, details=exc.details)


@router.get("/sites/{site_key}/products/sbis-import")
async def get_sbis_import_status(
    site_key: str,
    principal: Principal = Depends(require_catalog_edit),
    settings: Settings = Depends(settings_dep),
    request_id: str = Depends(request_id_dep),
):
    if site_key != "worldcashbox" or principal.org_id != "wcb":
        return _error_response(
            status_code=404,
            code="site_not_found",
            message="Site not found",
            request_id=request_id,
        )
    result = await _request_sbis_import(
        method="GET", settings=settings, request_id=request_id
    )
    if isinstance(result, JSONResponse):
        return result
    return {"status": result}


@router.post("/sites/{site_key}/products/sbis-import")
async def start_sbis_import(
    site_key: str,
    principal: Principal = Depends(require_catalog_edit),
    settings: Settings = Depends(settings_dep),
    request_id: str = Depends(request_id_dep),
):
    if site_key != "worldcashbox" or principal.org_id != "wcb":
        return _error_response(
            status_code=404,
            code="site_not_found",
            message="Site not found",
            request_id=request_id,
        )
    return await _request_sbis_import(
        method="POST", settings=settings, request_id=request_id
    )


@router.get(
    "/sites/{site_key}/products/sbis-sync-source",
    response_model=list[EntryOut],
)
def list_products_for_sbis_sync(
    site_key: str,
    principal: Principal = Depends(require_sbis_sync_edit),
    settings: Settings = Depends(settings_dep),
    service: SitesService = Depends(sites_service),
    request_id: str = Depends(request_id_dep),
):
    """Expose the current active CMS inventory to the scoped SBIS integration."""
    assert_sbis_machine_scope(principal, site_key, settings)
    try:
        site, content_type, rows = service.list_products(principal.org_id, site_key)
        return [_entry_out(site, content_type, entry, head) for entry, head in rows]
    except ServiceError as exc:
        return _error_response(
            status_code=exc.status_code, code=exc.code, message=exc.message,
            request_id=request_id, details=exc.details,
        )


@router.post("/sites/{site_key}/products", response_model=RevisionOut)
def create_product(
    site_key: str,
    body: CreateOptionalBaseRevisionRequest,
    principal: Principal = Depends(require_catalog_edit),
    service: SitesService = Depends(sites_service),
    request_id: str = Depends(request_id_dep),
):
    product_id = body.payload.get("id")
    if not isinstance(product_id, str):
        return _error_response(
            status_code=422, code="product_id_invalid",
            message="Product payload must include a string id", request_id=request_id,
        )
    try:
        _, _, _, revision = service.create_product_revision(
            org_id=principal.org_id,
            site_key=site_key,
            actor_sub=principal.sub,
            product_id=product_id,
            base_revision_id=body.base_revision_id,
            payload=body.payload,
            request_id=request_id,
        )
        return RevisionOut.model_validate(revision)
    except ServiceError as exc:
        return _error_response(
            status_code=exc.status_code, code=exc.code, message=exc.message,
            request_id=request_id, details=exc.details,
        )


@router.post("/sites/{site_key}/products/sbis-sync", response_model=SbisSyncOut)
def sbis_sync_products(
    site_key: str,
    body: SbisSyncRequest,
    principal: Principal = Depends(require_sbis_sync_edit),
    settings: Settings = Depends(settings_dep),
    service: SitesService = Depends(sites_service),
    request_id: str = Depends(request_id_dep),
):
    assert_sbis_machine_scope(principal, site_key, settings)
    try:
        result = service.sbis_sync_products(
            org_id=principal.org_id,
            site_key=site_key,
            actor_sub=principal.sub,
            items=body.items,
            request_id=request_id,
        )
        return SbisSyncOut(**result)
    except ServiceError as exc:
        return _error_response(
            status_code=exc.status_code, code=exc.code, message=exc.message,
            request_id=request_id, details=exc.details,
        )


@router.post("/sites/{site_key}/products/bulk-upsert", response_model=BulkUpsertProductsOut)
def bulk_upsert_products(
    site_key: str,
    body: BulkUpsertProductsRequest,
    principal: Principal = Depends(require_sbis_sync_edit),
    settings: Settings = Depends(settings_dep),
    service: SitesService = Depends(sites_service),
    request_id: str = Depends(request_id_dep),
):
    assert_sbis_machine_scope(principal, site_key, settings)
    try:
        result = service.bulk_upsert_products(
            org_id=principal.org_id,
            site_key=site_key,
            actor_sub=principal.sub,
            items=body.items,
            request_id=request_id,
        )
        return BulkUpsertProductsOut(**result)
    except ServiceError as exc:
        return _error_response(
            status_code=exc.status_code, code=exc.code, message=exc.message,
            request_id=request_id, details=exc.details,
        )


@router.post("/sites/{site_key}/products/order")
def set_product_order(
    site_key: str,
    body: ProductOrderRequest,
    principal: Principal = Depends(require_edit),
    service: SitesService = Depends(sites_service),
    request_id: str = Depends(request_id_dep),
):
    try:
        return service.set_product_order(
            org_id=principal.org_id, site_key=site_key, actor_sub=principal.sub,
            expected_ids=body.expected_ids, ordered_ids=body.ordered_ids,
            request_id=request_id,
        )
    except ServiceError as exc:
        return _error_response(
            status_code=exc.status_code, code=exc.code, message=exc.message,
            request_id=request_id, details=exc.details,
        )


@router.post(
    "/sites/{site_key}/products/visibility",
    response_model=SetProductsVisibilityOut,
)
def set_products_visibility(
    site_key: str,
    body: SetProductsVisibilityRequest,
    principal: Principal = Depends(require_edit),
    service: SitesService = Depends(sites_service),
    request_id: str = Depends(request_id_dep),
):
    try:
        result = service.set_products_visibility(
            org_id=principal.org_id,
            site_key=site_key,
            actor_sub=principal.sub,
            items=[item.model_dump() for item in body.items],
            request_id=request_id,
        )
        return SetProductsVisibilityOut(**result)
    except ServiceError as exc:
        return _error_response(
            status_code=exc.status_code,
            code=exc.code,
            message=exc.message,
            request_id=request_id,
            details=exc.details,
        )


@router.get("/sites/{site_key}/products/{product_id}", response_model=EntryOut)
def get_product(
    site_key: str,
    product_id: str,
    principal: Principal = Depends(require_catalog_read),
    service: SitesService = Depends(sites_service),
    request_id: str = Depends(request_id_dep),
):
    try:
        site, content_type, entry, head = service.get_product_entry(
            principal.org_id, site_key, product_id
        )
        return _entry_out(site, content_type, entry, head)
    except ServiceError as exc:
        return _error_response(
            status_code=exc.status_code, code=exc.code, message=exc.message,
            request_id=request_id, details=exc.details,
        )


@router.post("/sites/{site_key}/products/{product_id}/revisions", response_model=RevisionOut)
def create_product_revision(
    site_key: str,
    product_id: str,
    body: CreateOptionalBaseRevisionRequest,
    principal: Principal = Depends(require_catalog_edit),
    service: SitesService = Depends(sites_service),
    request_id: str = Depends(request_id_dep),
):
    try:
        _, _, _, revision = service.create_product_revision(
            org_id=principal.org_id,
            site_key=site_key,
            actor_sub=principal.sub,
            product_id=product_id,
            base_revision_id=body.base_revision_id,
            payload=body.payload,
            request_id=request_id,
        )
        return RevisionOut.model_validate(revision)
    except ServiceError as exc:
        return _error_response(
            status_code=exc.status_code, code=exc.code, message=exc.message,
            request_id=request_id, details=exc.details,
        )


@router.post("/sites/{site_key}/products/{product_id}/archive", response_model=EntryOut)
def archive_product(
    site_key: str,
    product_id: str,
    body: ArchiveEntryRequest,
    principal: Principal = Depends(require_catalog_edit),
    service: SitesService = Depends(sites_service),
    request_id: str = Depends(request_id_dep),
):
    try:
        site, entry, head = service.archive_product(
            org_id=principal.org_id,
            site_key=site_key,
            actor_sub=principal.sub,
            product_id=product_id,
            expected_revision_id=body.expected_revision_id,
            request_id=request_id,
        )
        content_type = service.content_types.get(
            principal.org_id, site.id, "product", 1
        )
        if content_type is None:
            raise ServiceError(404, "content_type_not_found", "product@1 not found")
        return _entry_out(site, content_type, entry, head)
    except ServiceError as exc:
        return _error_response(
            status_code=exc.status_code, code=exc.code, message=exc.message,
            request_id=request_id, details=exc.details,
        )


@router.get("/sites/{site_key}/articles", response_model=list[EntryOut])
def list_articles(
    site_key: str,
    principal: Principal = Depends(require_article_sync_read),
    settings: Settings = Depends(settings_dep),
    service: SitesService = Depends(sites_service),
    request_id: str = Depends(request_id_dep),
):
    assert_article_machine_scope(principal, site_key, settings)
    try:
        site, content_type, rows = service.list_articles(principal.org_id, site_key)
        return [_entry_out(site, content_type, entry, head) for entry, head in rows]
    except ServiceError as exc:
        return _error_response(
            status_code=exc.status_code, code=exc.code, message=exc.message,
            request_id=request_id, details=exc.details,
        )


@router.get("/sites/{site_key}/integrations/hub", response_model=HubIntegrationOut)
def get_hub_integration(
    site_key: str,
    principal: Principal = Depends(require_read),
    service: SitesService = Depends(sites_service),
    request_id: str = Depends(request_id_dep),
):
    try:
        return HubIntegrationOut(**service.get_hub_integration(principal.org_id, site_key))
    except ServiceError as exc:
        return _error_response(
            status_code=exc.status_code, code=exc.code, message=exc.message,
            request_id=request_id, details=exc.details,
        )


@router.get("/sites/{site_key}/articles/{slug}", response_model=EntryOut)
def get_article(
    site_key: str,
    slug: str,
    principal: Principal = Depends(require_read),
    service: SitesService = Depends(sites_service),
    request_id: str = Depends(request_id_dep),
):
    try:
        site, content_type, entry, head = service.get_article(
            principal.org_id, site_key, slug
        )
        return _entry_out(site, content_type, entry, head)
    except ServiceError as exc:
        return _error_response(
            status_code=exc.status_code, code=exc.code, message=exc.message,
            request_id=request_id, details=exc.details,
        )


@router.post("/sites/{site_key}/articles/upsert", response_model=ArticleUpsertOut)
def upsert_article(
    site_key: str,
    body: ArticleUpsertRequest,
    principal: Principal = Depends(require_article_sync_edit),
    settings: Settings = Depends(settings_dep),
    service: SitesService = Depends(sites_service),
    request_id: str = Depends(request_id_dep),
):
    assert_article_machine_scope(principal, site_key, settings)
    try:
        result = service.upsert_article(
            org_id=principal.org_id,
            site_key=site_key,
            actor_sub=principal.sub,
            payload=body.article,
            request_id=request_id,
        )
        if principal.is_article_machine:
            release, _items = service.request_blog_release_after_article_sync(
                org_id=principal.org_id,
                site_key=site_key,
                actor_sub=principal.sub,
                request_id=request_id,
                allow_empty=False,
            )
            result["release_id"] = release.id
            result["release_status"] = release.status
        return ArticleUpsertOut(**result)
    except ServiceError as exc:
        return _error_response(
            status_code=exc.status_code, code=exc.code, message=exc.message,
            request_id=request_id, details=exc.details,
        )


@router.post("/sites/{site_key}/articles/{slug}/archive", response_model=EntryOut)
def archive_article(
    site_key: str,
    slug: str,
    body: ArchiveArticleRequest,
    principal: Principal = Depends(require_article_sync_edit),
    settings: Settings = Depends(settings_dep),
    service: SitesService = Depends(sites_service),
    request_id: str = Depends(request_id_dep),
):
    assert_article_machine_scope(principal, site_key, settings)
    try:
        site, entry, head = service.archive_article(
            org_id=principal.org_id,
            site_key=site_key,
            actor_sub=principal.sub,
            slug=slug,
            expected_revision_id=body.expected_revision_id,
            request_id=request_id,
        )
        content_type = service.content_types.get(
            principal.org_id, site.id, "article", 1
        )
        if content_type is None:
            raise ServiceError(404, "content_type_not_found", "article@1 not found")
        release_id = None
        release_status = None
        if principal.is_article_machine:
            release, _items = service.request_blog_release_after_article_sync(
                org_id=principal.org_id,
                site_key=site_key,
                actor_sub=principal.sub,
                request_id=request_id,
                allow_empty=True,
            )
            release_id = release.id
            release_status = release.status
        return _entry_out(
            site,
            content_type,
            entry,
            head,
            release_id=release_id,
            release_status=release_status,
        )
    except ServiceError as exc:
        return _error_response(
            status_code=exc.status_code, code=exc.code, message=exc.message,
            request_id=request_id, details=exc.details,
        )


@router.get("/sites/{site_key}/blog/releases", response_model=list[ReleaseOut])
def list_blog_releases(
    site_key: str,
    principal: Principal = Depends(require_read),
    service: SitesService = Depends(sites_service),
    request_id: str = Depends(request_id_dep),
):
    try:
        rows = service.list_releases(principal.org_id, site_key, stream="blog")
    except ServiceError as exc:
        return _error_response(
            status_code=exc.status_code, code=exc.code, message=exc.message,
            request_id=request_id, details=exc.details,
        )
    return [_release_out(release, items) for release, items in rows]


@router.get(
    "/sites/{site_key}/blog/releases/{release_id}",
    response_model=ReleaseOut,
)
def get_blog_release(
    site_key: str,
    release_id: uuid.UUID,
    principal: Principal = Depends(require_article_sync_read),
    settings: Settings = Depends(settings_dep),
    service: SitesService = Depends(sites_service),
    request_id: str = Depends(request_id_dep),
):
    assert_article_machine_scope(principal, site_key, settings)
    try:
        release, items = service.get_blog_release(
            principal.org_id, site_key, release_id
        )
    except ServiceError as exc:
        return _error_response(
            status_code=exc.status_code, code=exc.code, message=exc.message,
            request_id=request_id, details=exc.details,
        )
    return _release_out(release, items)


@router.post("/sites/{site_key}/blog/releases", response_model=ReleaseOut)
def create_blog_release(
    site_key: str,
    body: CreateBlogReleaseRequest,
    principal: Principal = Depends(require_publish),
    service: SitesService = Depends(sites_service),
    request_id: str = Depends(request_id_dep),
):
    try:
        release, items = service.create_blog_release(
            org_id=principal.org_id,
            site_key=site_key,
            actor_sub=principal.sub,
            expected_observed_release_id=body.expected_observed_release_id,
            request_id=request_id,
        )
    except ServiceError as exc:
        return _error_response(
            status_code=exc.status_code, code=exc.code, message=exc.message,
            request_id=request_id, details=exc.details,
        )
    return _release_out(release, items)


@router.post(
    "/sites/{site_key}/blog/releases/{release_id}/rollback",
    response_model=ReleaseOut,
)
def rollback_blog_release(
    site_key: str,
    release_id: uuid.UUID,
    body: RollbackReleaseRequest,
    principal: Principal = Depends(require_rollback),
    service: SitesService = Depends(sites_service),
    request_id: str = Depends(request_id_dep),
):
    try:
        target = service.releases.get_by_id(
            principal.org_id,
            service._require_release_site(principal.org_id, site_key).id,
            release_id,
        )
        if target is None or getattr(target, "stream", "content") != "blog":
            raise ServiceError(404, "release_not_found", "Blog release not found")
        release, items = service.rollback_release(
            org_id=principal.org_id,
            site_key=site_key,
            actor_sub=principal.sub,
            target_release_id=release_id,
            expected_observed_release_id=body.expected_observed_release_id,
            request_id=request_id,
        )
    except ServiceError as exc:
        return _error_response(
            status_code=exc.status_code, code=exc.code, message=exc.message,
            request_id=request_id, details=exc.details,
        )
    return _release_out(release, items)


@router.post(
    "/sites/{site_key}/blog/releases/{release_id}/retry",
    response_model=ReleaseOut,
)
def retry_blog_release(
    site_key: str,
    release_id: uuid.UUID,
    principal: Principal = Depends(require_publish),
    service: SitesService = Depends(sites_service),
    request_id: str = Depends(request_id_dep),
):
    try:
        target = service.releases.get_by_id(
            principal.org_id,
            service._require_release_site(principal.org_id, site_key).id,
            release_id,
        )
        if target is None or getattr(target, "stream", "content") != "blog":
            raise ServiceError(404, "release_not_found", "Blog release not found")
        release, items = service.retry_release(
            org_id=principal.org_id,
            site_key=site_key,
            actor_sub=principal.sub,
            release_id=release_id,
            request_id=request_id,
        )
    except ServiceError as exc:
        return _error_response(
            status_code=exc.status_code, code=exc.code, message=exc.message,
            request_id=request_id, details=exc.details,
        )
    return _release_out(release, items)


@router.get("/sites/{site_key}/blog/deployment", response_model=DeploymentOut)
def get_blog_deployment(
    site_key: str,
    principal: Principal = Depends(require_read),
    service: SitesService = Depends(sites_service),
    request_id: str = Depends(request_id_dep),
):
    try:
        _, environment, desired, observed, sync_state = service.get_deployment(
            principal.org_id, site_key, stream="blog"
        )
    except ServiceError as exc:
        return _error_response(
            status_code=exc.status_code, code=exc.code, message=exc.message,
            request_id=request_id, details=exc.details,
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


@router.get("/sites/{site_key}/catalog/releases", response_model=list[ReleaseOut])
def list_catalog_releases(
    site_key: str,
    limit: int = Query(default=50, ge=1, le=50),
    principal: Principal = Depends(require_read),
    service: SitesService = Depends(sites_service),
    request_id: str = Depends(request_id_dep),
):
    try:
        rows = service.list_releases(
            principal.org_id, site_key, stream="catalog", limit=limit
        )
    except ServiceError as exc:
        return _error_response(
            status_code=exc.status_code, code=exc.code, message=exc.message,
            request_id=request_id, details=exc.details,
        )
    return [_release_out(release, items) for release, items in rows]


@router.post("/sites/{site_key}/catalog/releases", response_model=ReleaseOut)
def create_catalog_release(
    site_key: str,
    body: CreateCatalogReleaseRequest,
    principal: Principal = Depends(require_publish),
    service: SitesService = Depends(sites_service),
    request_id: str = Depends(request_id_dep),
):
    try:
        release, items = service.create_catalog_release(
            org_id=principal.org_id,
            site_key=site_key,
            actor_sub=principal.sub,
            expected_observed_release_id=body.expected_observed_release_id,
            request_id=request_id,
        )
    except ServiceError as exc:
        return _error_response(
            status_code=exc.status_code, code=exc.code, message=exc.message,
            request_id=request_id, details=exc.details,
        )
    return _release_out(release, items)


@router.post(
    "/sites/{site_key}/catalog/releases/{release_id}/rollback",
    response_model=ReleaseOut,
)
def rollback_catalog_release(
    site_key: str,
    release_id: uuid.UUID,
    body: RollbackReleaseRequest,
    principal: Principal = Depends(require_rollback),
    service: SitesService = Depends(sites_service),
    request_id: str = Depends(request_id_dep),
):
    try:
        target = service.releases.get_by_id(
            principal.org_id,
            service._require_release_site(principal.org_id, site_key, stream="catalog").id,
            release_id,
        )
        if target is None or getattr(target, "stream", "content") != "catalog":
            raise ServiceError(404, "release_not_found", "Catalog release not found")
        release, items = service.rollback_release(
            org_id=principal.org_id,
            site_key=site_key,
            actor_sub=principal.sub,
            target_release_id=release_id,
            expected_observed_release_id=body.expected_observed_release_id,
            request_id=request_id,
        )
    except ServiceError as exc:
        return _error_response(
            status_code=exc.status_code, code=exc.code, message=exc.message,
            request_id=request_id, details=exc.details,
        )
    return _release_out(release, items)


@router.post(
    "/sites/{site_key}/catalog/releases/{release_id}/retry",
    response_model=ReleaseOut,
)
def retry_catalog_release(
    site_key: str,
    release_id: uuid.UUID,
    principal: Principal = Depends(require_publish),
    service: SitesService = Depends(sites_service),
    request_id: str = Depends(request_id_dep),
):
    try:
        target = service.releases.get_by_id(
            principal.org_id,
            service._require_release_site(principal.org_id, site_key, stream="catalog").id,
            release_id,
        )
        if target is None or getattr(target, "stream", "content") != "catalog":
            raise ServiceError(404, "release_not_found", "Catalog release not found")
        release, items = service.retry_release(
            org_id=principal.org_id,
            site_key=site_key,
            actor_sub=principal.sub,
            release_id=release_id,
            request_id=request_id,
        )
    except ServiceError as exc:
        return _error_response(
            status_code=exc.status_code, code=exc.code, message=exc.message,
            request_id=request_id, details=exc.details,
        )
    return _release_out(release, items)


@router.get("/sites/{site_key}/catalog/deployment", response_model=DeploymentOut)
def get_catalog_deployment(
    site_key: str,
    principal: Principal = Depends(require_read),
    service: SitesService = Depends(sites_service),
    request_id: str = Depends(request_id_dep),
):
    try:
        _, environment, desired, observed, sync_state = service.get_deployment(
            principal.org_id, site_key, stream="catalog"
        )
    except ServiceError as exc:
        return _error_response(
            status_code=exc.status_code, code=exc.code, message=exc.message,
            request_id=request_id, details=exc.details,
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
        service.get_page_home_v2_entry(principal.org_id, site_key)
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


@router.post(
    "/sites/{site_key}/articles/{slug}/previews",
    response_model=PreviewOut,
)
def create_article_preview(
    site_key: str,
    slug: str,
    body: CreatePreviewRequest,
    principal: Principal = Depends(require_edit),
    service: SitesService = Depends(sites_service),
    client: PreviewDeliveryClient = Depends(preview_delivery_client),
    settings: Settings = Depends(settings_dep),
    request_id: str = Depends(request_id_dep),
):
    try:
        renderer_build = client.renderer_build()
        preview = service.create_article_preview(
            org_id=principal.org_id,
            site_key=site_key,
            slug=slug,
            actor_sub=principal.sub,
            revision_id=body.revision_id,
            renderer_build=renderer_build,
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
    except PreviewDeliveryError as exc:
        return _error_response(
            status_code=503,
            code=exc.code,
            message=exc.message,
            request_id=request_id,
        )
    return _deliver_preview(preview, client, settings)


@router.post("/sites/{site_key}/previews/{preview_id}/deliver", response_model=PreviewOut)
def retry_preview_delivery(
    site_key: str, preview_id: uuid.UUID,
    principal: Principal = Depends(require_edit),
    service: SitesService = Depends(sites_service),
    client: PreviewDeliveryClient = Depends(preview_delivery_client),
    settings: Settings = Depends(settings_dep),
    request_id: str = Depends(request_id_dep),
):
    try:
        preview = service.get_preview(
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


@router.post("/sites/{site_key}/media/uploads", response_model=MediaUploadIntentOut)
def create_media_upload(
    site_key: str,
    body: CreateMediaUploadRequest,
    principal: Principal = Depends(require_edit),
    service: MediaService = Depends(media_service),
    request_id: str = Depends(request_id_dep),
):
    try:
        session, upload_url, upload_headers = service.create_upload_intent(
            org_id=principal.org_id, site_key=site_key, actor_sub=principal.sub,
            request_id=request_id, filename=body.filename, media_type=body.media_type,
            byte_size=body.byte_size, sha256=body.sha256, title=body.title,
        )
    except ServiceError as exc:
        return _error_response(status_code=exc.status_code, code=exc.code,
                               message=exc.message, request_id=request_id, details=exc.details)
    return MediaUploadIntentOut(
        session_id=session.id, asset_id=session.asset_id, expires_at=session.expires_at,
        upload_url=upload_url, upload_headers=upload_headers,
    )


@router.post("/sites/{site_key}/media/uploads/{session_id}/complete", response_model=MediaVersionOut)
def complete_media_upload(
    site_key: str,
    session_id: uuid.UUID,
    principal: Principal = Depends(require_edit),
    service: MediaService = Depends(media_service),
    request_id: str = Depends(request_id_dep),
):
    try:
        version = service.complete_upload(
            org_id=principal.org_id, site_key=site_key, session_id=session_id,
            actor_sub=principal.sub, request_id=request_id,
        )
    except ServiceError as exc:
        return _error_response(status_code=exc.status_code, code=exc.code,
                               message=exc.message, request_id=request_id, details=exc.details)
    return _media_version_out(version, service)


@router.post("/sites/{site_key}/media/catalog-upload", response_model=CatalogMediaUploadOut)
async def upload_catalog_image(
    site_key: str,
    request: Request,
    filename: str = Query(min_length=1, max_length=255),
    principal: Principal = Depends(require_catalog_edit),
    service: MediaService = Depends(media_service),
    settings: Settings = Depends(settings_dep),
    request_id: str = Depends(request_id_dep),
):
    body = bytearray()
    try:
        async for chunk in request.stream():
            if len(body) + len(chunk) > settings.media_max_upload_bytes:
                raise ServiceError(413, "media_size_invalid", "Image exceeds the upload limit")
            body.extend(chunk)
        version = await run_in_threadpool(
            service.upload_catalog_image,
            org_id=principal.org_id, site_key=site_key, actor_sub=principal.sub,
            request_id=request_id, filename=filename,
            media_type=request.headers.get("content-type", ""), body=bytes(body),
        )
        return CatalogMediaUploadOut(asset_id=version.asset_id, **_media_version_out(version, service).model_dump())
    except ServiceError as exc:
        return _error_response(status_code=exc.status_code, code=exc.code,
                               message=exc.message, request_id=request_id, details=exc.details)


@router.get("/sites/{site_key}/media", response_model=list[MediaAssetOut])
def list_media(
    site_key: str,
    principal: Principal = Depends(require_catalog_read),
    service: MediaService = Depends(media_service),
    request_id: str = Depends(request_id_dep),
):
    try:
        assets = service.list_assets(org_id=principal.org_id, site_key=site_key)
    except ServiceError as exc:
        return _error_response(status_code=exc.status_code, code=exc.code,
                               message=exc.message, request_id=request_id, details=exc.details)
    return [_media_asset_out(asset, service) for asset in assets]


@router.get("/sites/{site_key}/media/{asset_id}", response_model=MediaAssetOut)
def get_media(
    site_key: str,
    asset_id: uuid.UUID,
    principal: Principal = Depends(require_read),
    service: MediaService = Depends(media_service),
    request_id: str = Depends(request_id_dep),
):
    try:
        asset = service.get_asset(org_id=principal.org_id, site_key=site_key, asset_id=asset_id)
    except ServiceError as exc:
        return _error_response(status_code=exc.status_code, code=exc.code,
                               message=exc.message, request_id=request_id, details=exc.details)
    return _media_asset_out(asset, service)


@router.post("/sites/{site_key}/media/{asset_id}/archive", response_model=MediaAssetOut)
def archive_media(
    site_key: str,
    asset_id: uuid.UUID,
    principal: Principal = Depends(require_admin),
    service: MediaService = Depends(media_service),
    request_id: str = Depends(request_id_dep),
):
    try:
        asset = service.archive_asset(
            org_id=principal.org_id, site_key=site_key, asset_id=asset_id,
            actor_sub=principal.sub, request_id=request_id,
        )
    except ServiceError as exc:
        return _error_response(status_code=exc.status_code, code=exc.code,
                               message=exc.message, request_id=request_id, details=exc.details)
    return _media_asset_out(asset, service)


def _release_out(release, items) -> ReleaseOut:
    if not isinstance(items, list):
        items = [items]
    revision_ids = {item.revision_id for item in items}
    output_items = [
        ReleaseItemOut(
            content_type=entry["content_type"],
            schema_version=entry["schema_version"],
            entry_key=entry["entry_key"],
            revision_id=uuid.UUID(entry["revision_id"]),
        )
        for entry in release.snapshot.get("entries", [])
        if uuid.UUID(entry["revision_id"]) in revision_ids
    ]
    if not output_items and items:
        raise RuntimeError(f"release {release.id} has no valid response items")
    return ReleaseOut(
        id=release.id,
        number=release.number,
        status=release.status,
        environment=release.environment,
        stream=getattr(release, "stream", "content") or "content",
        manifest_checksum=release.manifest_checksum,
        rollback_of_id=release.rollback_of_id,
        revision_id=output_items[0].revision_id if output_items else None,
        items=output_items,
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
    return [_release_out(release, items) for release, items in rows]


@router.post("/sites/{site_key}/releases", response_model=ReleaseOut)
def create_release(
    site_key: str,
    body: CreateReleaseRequest,
    principal: Principal = Depends(require_publish),
    service: SitesService = Depends(sites_service),
    request_id: str = Depends(request_id_dep),
):
    try:
        if body.revision_id is not None:
            if body.home_revision_id is not None or body.promotion_revision_ids is not None:
                raise ServiceError(
                    422, "release_request_invalid",
                    "Use either revision_id or the Slice 05 bundle fields",
                )
            release, items = service.create_page_home_release(
                org_id=principal.org_id,
                site_key=site_key,
                actor_sub=principal.sub,
                revision_id=body.revision_id,
                expected_observed_release_id=body.expected_observed_release_id,
                request_id=request_id,
            )
        else:
            if body.home_revision_id is None or body.promotion_revision_ids is None:
                raise ServiceError(
                    422, "release_request_invalid",
                    "Bundle releases require home_revision_id and promotion_revision_ids",
                )
            release, items = service.create_bundle_release(
                org_id=principal.org_id,
                site_key=site_key,
                actor_sub=principal.sub,
                home_revision_id=body.home_revision_id,
                promotion_revision_ids=body.promotion_revision_ids,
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
    return _release_out(release, items)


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
        release, items = service.rollback_release(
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
    return _release_out(release, items)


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
        release, items = service.retry_release(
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
    return _release_out(release, items)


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
