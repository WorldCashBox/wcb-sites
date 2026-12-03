"""Read-only contract for the Office product lookup projection."""

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request

from app.config import Settings
from app.deps import settings_dep, sites_service
from app.security import OFFICE_ALGORITHM
from app.services.sites import ServiceError, SitesService

router = APIRouter()
DIRECTORY_AUDIENCE = "wcb-sites-catalog-directory"


def authorize_directory(request: Request, site_key: str, settings: Settings) -> str:
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if not settings.auth_configured():
        raise HTTPException(503, "Catalog authorization unavailable")
    if scheme.lower() != "bearer" or not token.strip():
        raise HTTPException(401, "Catalog authorization required")
    try:
        claims = jwt.decode(
            token.strip(),
            settings.office_jwt_secret,
            algorithms=[OFFICE_ALGORITHM],
            audience=DIRECTORY_AUDIENCE,
            issuer=settings.office_jwt_issuer,
            options={"require": ["sub", "org_id", "site_key", "type", "exp", "iat"]},
        )
    except jwt.PyJWTError:
        raise HTTPException(401, "Invalid catalog authorization") from None
    if (
        claims["sub"] != "office-product-directory"
        or claims["type"] != "catalog-directory"
        or claims["org_id"] != settings.sbis_sync_org_id
        or claims["site_key"] != site_key
        or site_key != settings.sbis_sync_site_key
    ):
        raise HTTPException(403, "Catalog access denied")
    return claims["org_id"]


@router.get("/sites/{site_key}/catalog/office-directory")
def office_directory(
    site_key: str,
    request: Request,
    settings: Settings = Depends(settings_dep),
    service: SitesService = Depends(sites_service),
):
    org_id = authorize_directory(request, site_key, settings)
    try:
        _, _, rows = service.list_products(org_id, site_key)
    except ServiceError as exc:
        raise HTTPException(exc.status_code, "Catalog unavailable") from None
    if any(head is None for _, head in rows):
        raise HTTPException(503, "Catalog entry has no revision")
    return [
        {
            "id": entry.id,
            "entry_key": entry.entry_key,
            "site_key": site_key,
            "content_type": "product",
            "schema_version": 1,
            "current_revision": {
                "number": head.number,
                "payload": {
                    key: head.payload[key]
                    for key in ("name", "sbisId", "variantLabel")
                    if key in head.payload
                },
            },
        }
        for entry, head in rows
    ]
