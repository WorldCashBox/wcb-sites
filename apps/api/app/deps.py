from __future__ import annotations

import uuid

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import get_db
from app.integrations.office_registry import OfficeRegistryClient
from app.integrations.preview_delivery import PreviewDeliveryClient
from app.integrations.media_storage import MediaStorage, S3MediaStorage
from app.security import (
    AuthError,
    Permission,
    Principal,
    authenticate_article_machine_token,
    authenticate_office_token,
    authenticate_sbis_machine_token,
    extract_access_token,
)
from app.services.sites import SitesService
from app.services.media import MediaService


def settings_dep() -> Settings:
    return get_settings()


def db_dep(db: Session = Depends(get_db)) -> Session:
    return db


def request_id_dep(request: Request) -> str:
    existing = getattr(request.state, "request_id", None)
    if isinstance(existing, str) and existing:
        return existing
    request_id = request.headers.get("x-request-id") or str(uuid.uuid4())
    request.state.request_id = request_id
    return request_id


def current_principal(
    request: Request,
    settings: Settings = Depends(settings_dep),
) -> Principal:
    try:
        token = extract_access_token(request, settings)
        return authenticate_office_token(token, settings)
    except AuthError as exc:
        from fastapi import HTTPException

        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code}) from exc


def require_read(principal: Principal = Depends(current_principal)) -> Principal:
    try:
        principal.require(Permission.READ)
    except AuthError as exc:
        from fastapi import HTTPException

        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code}) from exc
    return principal


def require_edit(principal: Principal = Depends(current_principal)) -> Principal:
    try:
        principal.require(Permission.EDIT)
    except AuthError as exc:
        from fastapi import HTTPException

        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code}) from exc
    return principal


def _catalog_principal(permission: Permission):
    def authorize(
        site_key: str,
        request: Request,
        settings: Settings = Depends(settings_dep),
    ) -> Principal:
        from fastapi import HTTPException

        try:
            token = extract_access_token(request, settings)
            principal = authenticate_office_token(
                token, settings, allow_catalog_editor=site_key == "worldcashbox"
            )
            principal.require(permission)
            return principal
        except AuthError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code}) from exc

    return authorize


require_catalog_read = _catalog_principal(Permission.READ)
require_catalog_edit = _catalog_principal(Permission.EDIT)


def require_sbis_sync_edit(
    request: Request,
    settings: Settings = Depends(settings_dep),
) -> Principal:
    """Office editor JWT or scoped SBIS machine secret (edit only, no publish)."""
    from fastapi import HTTPException

    authorization = request.headers.get("authorization")
    if authorization is not None:
        scheme, _, value = authorization.partition(" ")
        if scheme.lower() == "bearer" and value.strip():
            machine = authenticate_sbis_machine_token(value.strip(), settings)
            if machine is not None:
                return machine
    try:
        token = extract_access_token(request, settings)
        principal = authenticate_office_token(token, settings)
        principal.require(Permission.EDIT)
        return principal
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code}) from exc


def assert_sbis_machine_scope(principal: Principal, site_key: str, settings: Settings) -> None:
    if not principal.is_sbis_machine:
        return
    from fastapi import HTTPException

    if (
        principal.org_id != settings.sbis_sync_org_id.strip()
        or site_key != settings.sbis_sync_site_key.strip()
    ):
        raise HTTPException(status_code=403, detail={"code": "machine_scope_forbidden"})


def require_article_sync_edit(
    request: Request,
    settings: Settings = Depends(settings_dep),
) -> Principal:
    """Office editor JWT or scoped article machine secret (edit only, no publish)."""
    from fastapi import HTTPException

    authorization = request.headers.get("authorization")
    if authorization is not None:
        scheme, _, value = authorization.partition(" ")
        if scheme.lower() == "bearer" and value.strip():
            machine = authenticate_article_machine_token(value.strip(), settings)
            if machine is not None:
                return machine
    try:
        token = extract_access_token(request, settings)
        principal = authenticate_office_token(token, settings)
        principal.require(Permission.EDIT)
        return principal
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code}) from exc


def require_article_sync_read(
    request: Request,
    settings: Settings = Depends(settings_dep),
) -> Principal:
    """Office reader JWT or scoped article machine secret (read blog release status)."""
    from fastapi import HTTPException

    authorization = request.headers.get("authorization")
    if authorization is not None:
        scheme, _, value = authorization.partition(" ")
        if scheme.lower() == "bearer" and value.strip():
            machine = authenticate_article_machine_token(value.strip(), settings)
            if machine is not None:
                return machine
    try:
        token = extract_access_token(request, settings)
        principal = authenticate_office_token(token, settings)
        principal.require(Permission.READ)
        return principal
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code}) from exc


def assert_article_machine_scope(
    principal: Principal, site_key: str, settings: Settings
) -> None:
    if not principal.is_article_machine:
        return
    from fastapi import HTTPException

    if (
        principal.org_id != settings.article_sync_org_id.strip()
        or site_key != settings.article_sync_site_key.strip()
    ):
        raise HTTPException(status_code=403, detail={"code": "machine_scope_forbidden"})


def require_publish(principal: Principal = Depends(current_principal)) -> Principal:
    try:
        principal.require(Permission.PUBLISH)
    except AuthError as exc:
        from fastapi import HTTPException

        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code}) from exc
    return principal


def require_rollback(principal: Principal = Depends(current_principal)) -> Principal:
    try:
        principal.require(Permission.ROLLBACK)
    except AuthError as exc:
        from fastapi import HTTPException

        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code}) from exc
    return principal


def require_admin(principal: Principal = Depends(current_principal)) -> Principal:
    if principal.role != "admin":
        from fastapi import HTTPException

        raise HTTPException(
            status_code=403, detail={"code": "permission_forbidden"}
        )
    return principal


def sites_service(
    db: Session = Depends(db_dep),
    settings: Settings = Depends(settings_dep),
) -> SitesService:
    return SitesService(db, settings)


def office_registry_client(
    settings: Settings = Depends(settings_dep),
) -> OfficeRegistryClient:
    return OfficeRegistryClient(settings)


def preview_delivery_client(
    settings: Settings = Depends(settings_dep),
) -> PreviewDeliveryClient:
    return PreviewDeliveryClient(settings)


def media_storage(settings: Settings = Depends(settings_dep)) -> MediaStorage:
    return S3MediaStorage(settings)


def media_service(
    db: Session = Depends(db_dep),
    storage: MediaStorage = Depends(media_storage),
    settings: Settings = Depends(settings_dep),
) -> MediaService:
    return MediaService(db, storage, settings)
