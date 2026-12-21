"""Private catalog operations. No machine access or implicit publication."""
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.checksum import payload_checksum
from app.deps import require_catalog_edit, require_catalog_read, request_id_dep, sites_service
from app.models import ContentType, Entry, PreviewSnapshot, ReleaseItem, Revision
from app.services.catalog_control import shared_payload
from app.services.sites import ServiceError, SitesService

router = APIRouter(prefix="/sites/{site_key}/catalog/control")


class Change(BaseModel):
    action: Literal["restore", "purge", "mode", "accept", "reject", "link", "unlink", "inherit"]
    version: str
    revision: UUID
    mode: Literal["off", "stock", "review"] | None = None
    source: UUID | None = None
    source_revision: UUID | None = None
    field: Literal["price", "name", "stock", "inStock"] | None = None


def version(entry, default_mode):
    return payload_checksum(dict(control=entry.catalog_control, default=default_mode,
                                 archived=str(entry.archived_at)))


def fail(message, status=409):
    raise ServiceError(status, "catalog_control", message)


def evotor(payload):
    name = payload["name"].casefold()
    return "эвотор" in name or "evotor" in name


class Defaults(BaseModel):
    expected: Literal["off", "stock", "review"]
    mode: Literal["off", "stock", "review"]


@router.post("/defaults")
def set_defaults(site_key: str, body: Defaults, principal=Depends(require_catalog_edit),
                 service: SitesService = Depends(sites_service), request_id=Depends(request_id_dep)):
    if principal.role != "admin" or site_key != "worldcashbox" or principal.org_id != "wcb":
        return JSONResponse({"error": {"message": "Требуются права администратора."}}, status_code=403)
    site = service.sites.get_by_key(principal.org_id, site_key)
    schema = site and service.db.scalar(select(ContentType).where(
        ContentType.org_id == principal.org_id, ContentType.site_id == site.id,
        ContentType.key == "product", ContentType.schema_version == 1).with_for_update())
    if not schema or schema.import_mode != body.expected:
        return JSONResponse({"error": {"message": "Настройки изменились. Обновите страницу."}}, status_code=409)
    schema.import_mode = body.mode
    service.audit.create(org_id=principal.org_id, site_id=site.id, actor_sub=principal.sub,
                         action="catalog.defaults", entity_type="content_type",
                         entity_id=str(schema.id), result="success", request_id=request_id,
                         metadata=body.model_dump())
    service.db.commit()
    return {"ok": True}


@router.get("/sources")
def sources(site_key: str, principal=Depends(require_catalog_read),
            service: SitesService = Depends(sites_service)):
    if site_key != "evobox" or principal.org_id != "wcb":
        return JSONResponse({"error": {"message": "Нет доступа"}}, status_code=403)
    try:
        service._require_site("wcb", site_key)
        _, _, rows = service.list_products("wcb", "worldcashbox")
        return [dict(id=e.id, revision=r.id, key=r.payload["id"], name=r.payload["name"],
                     price=r.payload.get("price")) for e, r in rows if r and evotor(r.payload)]
    except ServiceError as exc:
        return JSONResponse({"error": {"message": exc.message, "code": exc.code}}, status_code=exc.status_code)


@router.get("")
def controls(site_key: str, principal=Depends(require_catalog_read),
             service: SitesService = Depends(sites_service)):
    org = principal.org_id
    try:
        site, schema, rows = service.list_products(org, site_key)
    except ServiceError as exc:
        return JSONResponse({"error": {"message": exc.message, "code": exc.code}}, status_code=exc.status_code)
    result = {}
    archived = service.db.scalars(select(Entry).where(
        Entry.org_id == org, Entry.site_id == site.id, Entry.content_type_id == schema.id,
        Entry.archived_at.is_not(None)))
    for entry in archived:
        if not entry.catalog_control.get("purged"):
            rows.append((entry, service.revisions.get_head(org, entry.id)))
    for entry, head in rows:
        if not head or not (entry.archived_at or entry.catalog_control or head.payload.get("sbisId")
                            or site_key == "evobox"):
            continue
        result[str(entry.id)] = dict(**entry.catalog_control, version=version(entry, schema.import_mode),
                                     archived=entry.archived_at, name=head.payload["name"],
                                     key=entry.entry_key, revision=head.id)
    return {"items": result, "mode": schema.import_mode, "admin": principal.role == "admin"}


@router.post("/{entry_id}")
def change(site_key: str, entry_id: UUID, body: Change, principal=Depends(require_catalog_edit),
           service: SitesService = Depends(sites_service), request_id=Depends(request_id_dep)):
    db, org = service.db, principal.org_id
    try:
        site = service._require_site(org, site_key)
        schema = service.content_types.get(org, site.id, "product", 1)
        if not schema:
            fail("Каталог не подключён.", 404)
        source = None
        if body.action == "link":
            if site_key != "evobox" or org != "wcb" or not body.source:
                fail("Недопустимая витрина.", 403)
            master = service._require_site(org, "worldcashbox")
            product = service.content_types.get(org, master.id, "product", 1)
            source = service.entries.lock_by_id(org, body.source)
            if (not source or not product or source.site_id != master.id or
                    source.content_type_id != product.id or source.archived_at):
                fail("Источник недоступен.")
            original = service.revisions.get_head(org, source.id)
            if not original or original.id != body.source_revision or not evotor(original.payload):
                fail("Исходный товар изменился. Обновите список.")
            if any(card.id != entry_id for card in service._linked_cards(source)):
                fail("Товар уже связан с другой карточкой EvoBox.")

        entry = service.entries.lock_by_id(org, entry_id)
        if not entry or entry.site_id != site.id or entry.content_type_id != schema.id:
            fail("Карточка не найдена.", 404)
        head = service.revisions.get_head(org, entry.id)
        if not head or head.id != body.revision or version(entry, schema.import_mode) != body.version:
            fail("Карточка изменилась. Обновите список.")
        control = dict(entry.catalog_control)
        payload = dict(head.payload)
        action = body.action
        if bool(entry.archived_at) != (action in ("restore", "purge")):
            fail("Состояние корзины изменилось.")
        if action == "restore":
            if service.entries.get_by_key(org, site.id, schema.id, entry.entry_key):
                fail("Уже есть активная карточка с таким кодом. Сначала сверьте дубликаты.")
            entry.archived_at = None
            entry.website_visible = False
            control.pop("source", None)
        elif action == "purge":
            if principal.role != "admin":
                fail("Требуются права администратора.", 403)
            for model in (ReleaseItem, PreviewSnapshot):
                if db.scalar(select(model.id).where(model.entry_id == entry.id).limit(1)):
                    fail("История публикаций или предпросмотров использует товар.")
            control = {"purged": True, "excluded": str(payload.get("sbisId") or "")}
            for rev in db.scalars(select(Revision).where(Revision.entry_id == entry.id)
                                  .order_by(Revision.number.desc())).all():
                db.delete(rev)
                db.flush()
        elif action == "link":
            control = {"source": str(source.id)}
            payload = shared_payload(payload, original.payload)
        elif action == "unlink":
            control.pop("source", None)
        elif action == "inherit" and site_key == "worldcashbox":
            control = {}
        elif action == "mode" and body.mode and payload.get("sbisId") and site_key == "worldcashbox":
            control = {"mode": body.mode}
        elif (action in ("accept", "reject") and body.field in control.get("pending", {})
              and control.get("mode", schema.import_mode) == "review"):
            pending = dict(control["pending"])
            value = pending.pop(body.field)
            control["pending"] = pending
            control["base"] = {**control.get("base", {}), body.field: value}
            if action == "accept":
                payload[body.field] = value
        else:
            fail("Недоступная операция.", 422)
        entry.catalog_control = control
        db.flush()
        if payload != head.payload:
            service._create_revision_for_resolved_entry(
                org_id=org, site=site, content_type=schema, entry=entry,
                actor_sub=principal.sub, base_revision_id=head.id, payload=payload,
                request_id=request_id, label="product", commit=False)
        service.audit.create(org_id=org, site_id=site.id, actor_sub=principal.sub,
                             action="catalog." + action, entity_type="entry",
                             entity_id=str(entry.id), result="success", request_id=request_id,
                             metadata=body.model_dump(mode="json", exclude_none=True))
        db.commit()
        return {"ok": True}
    except ServiceError as exc:
        db.rollback()
        return JSONResponse({"error": {"message": exc.message, "code": exc.code}}, status_code=exc.status_code)
    except IntegrityError:
        db.rollback()
        return JSONResponse({"error": {"message": "Карточка используется или код занят.", "code": "conflict"}}, status_code=409)
