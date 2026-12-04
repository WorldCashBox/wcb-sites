"""Read-only contract for the Office product lookup projection."""

from urllib.parse import urljoin, urlsplit
from uuid import UUID

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request

from app.config import Settings
from app.deps import settings_dep, sites_service
from app.models import Entry, Revision, SiteRef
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


def _image_url(value: object, origin: object = None) -> str | None:
    if (
        not isinstance(value, str)
        or not value
        or "\\" in value
        or any(ord(char) <= 32 or ord(char) == 127 for char in value)
    ):
        return None
    try:
        if value.startswith("/") and not value.startswith("//") and isinstance(origin, str):
            value = urljoin(origin, value)
        url = urlsplit(value)
        if (
            url.scheme in ("https", "http")
            and url.hostname
            and url.port != 0
            and not url.username
            and not url.password
            and len(value) <= 2048
        ):
            return value
    except ValueError:
        pass
    return None


def _primary_image_urls(
    service: SitesService,
    site: SiteRef,
    rows: list[tuple[Entry, Revision]],
    media_base: str,
) -> dict[UUID, str | None]:
    references = {}
    for entry, head in rows:
        gallery = head.payload.get("gallery")
        if not isinstance(gallery, list) or not gallery or not isinstance(gallery[0], dict):
            continue
        photo = gallery[0]
        if not all(isinstance(photo.get(field), str) for field in ("asset_id", "version_id", "variant")):
            continue
        try:
            references[entry.id] = (UUID(photo["asset_id"]), UUID(photo["version_id"]), photo["variant"])
        except ValueError:
            continue
    versions = {ref[1] for ref in references.values()}
    asset_keys = service.media_variant_keys(site, versions) if media_base and versions else {}
    urls = {}
    origin = site.origins.get("production")
    for entry, head in rows:
        object_key = asset_keys.get(references.get(entry.id))
        legacy = head.payload.get("images")
        legacy_first = legacy[0] if isinstance(legacy, list) and legacy else None
        urls[entry.id] = (
            _image_url(f"{media_base}/{object_key}") if object_key else None
        ) or _image_url(head.payload.get("image"), origin) or _image_url(legacy_first, origin)
    return urls


@router.get("/sites/{site_key}/catalog/office-directory")
def office_directory(
    site_key: str,
    request: Request,
    settings: Settings = Depends(settings_dep),
    service: SitesService = Depends(sites_service),
):
    org_id = authorize_directory(request, site_key, settings)
    try:
        site, _, rows = service.list_products(org_id, site_key)
    except ServiceError as exc:
        raise HTTPException(exc.status_code, "Catalog unavailable") from None
    if any(head is None for _, head in rows):
        raise HTTPException(503, "Catalog entry has no revision")
    image_urls = _primary_image_urls(service, site, rows, settings.media_public_base_url.rstrip("/"))
    return [
        {
            "id": entry.id,
            "entry_key": entry.entry_key,
            "site_key": site_key,
            "content_type": "product",
            "schema_version": 1,
            "image_url": image_urls[entry.id],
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
