from __future__ import annotations

import uuid

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import get_db
from app.security import (
    AuthError,
    Permission,
    Principal,
    authenticate_office_token,
    extract_access_token,
)
from app.services.sites import SitesService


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


def sites_service(db: Session = Depends(db_dep)) -> SitesService:
    return SitesService(db)
