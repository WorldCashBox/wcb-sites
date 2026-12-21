"""Private catalog operations. No machine access or implicit publication."""
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, StrictBool
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, OperationalError

from app.checksum import payload_checksum
from app.deps import require_catalog_edit, require_catalog_read, require_read, request_id_dep, sites_service
from app.services.placements import placements
from app.security import Permission
from app.models import ContentType, Entry, PreviewSnapshot, ReleaseItem, Revision, SiteRef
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


@router.get("/placements")
def list_placements(site_key: str, q: str = Query("", max_length=160),
                    target: str = Query("", max_length=64),
                    state: Literal["all", "selected", "hidden"] = "all",
                    limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0),
                    principal=Depends(require_read), service: SitesService = Depends(sites_service)):
    site = service.sites.get_by_key(principal.org_id, site_key)
    if not site or not site.active:
        return JSONResponse({"error": {"message": "Сайт недоступен"}}, status_code=404)
    result = placements(service.db, principal.org_id, q, target, state, limit, offset)
    result["can_edit"] = Permission.EDIT in principal.permissions
    return result


@router.get("/sources")
def sources(site_key: str, q: str = Query("", max_length=160),
            limit: int = Query(25, ge=1, le=100), offset: int = Query(0, ge=0),
            principal=Depends(require_read),
            service: SitesService = Depends(sites_service)):
    site = service.sites.get_by_key(principal.org_id, site_key)
    if not site or not site.active or not service.content_types.get(principal.org_id, site.id, "product", 1):
        return JSONResponse({"error": {"message": "Каталог недоступен"}}, status_code=404)
    page = placements(service.db, principal.org_id, q, "", "all", limit, offset, source_for=site_key)
    return [dict(id=item["id"], revision=root["revision"], key=root["product_id"],
                 site_key=root["site_key"], site_name=root["site_name"],
                 name=item["name"], price=item["price"])
            for item in page["items"] for root in item["cards"][:1]]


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
        if not head:
            continue
        result[str(entry.id)] = dict(**entry.catalog_control, version=version(entry, schema.import_mode),
                                     archived=entry.archived_at, name=head.payload["name"],
                                     key=entry.entry_key, revision=head.id)
    if not principal.catalog_editor:
        links = service.db.execute(select(Entry.catalog_control["source"].astext, SiteRef.name)
            .join(SiteRef, SiteRef.id == Entry.site_id)
            .where(Entry.org_id == org, SiteRef.org_id == org, Entry.archived_at.is_(None),
                   Entry.catalog_control["source"].astext.is_not(None)))
        for parent, name in links:
            if parent in result:
                result[parent].setdefault("linked_sites", []).append(name)
        source_ids = {UUID(item["source"]) for item in result.values() if item.get("source")}
        if source_ids:
            sources_by_id = {str(id_): dict(site_key=key, name=name, product_id=code.removeprefix("product:"))
                             for id_, key, name, code in service.db.execute(
                select(Entry.id, SiteRef.site_key, SiteRef.name, Entry.entry_key)
                .join(SiteRef, SiteRef.id == Entry.site_id)
                .where(Entry.id.in_(source_ids), Entry.org_id == org, SiteRef.org_id == org,
                       SiteRef.active.is_(True), Entry.archived_at.is_(None)))}
            for item in result.values():
                if item.get("source"):
                    item["source_card"] = sources_by_id.get(item["source"])
    return {"items": result, "mode": schema.import_mode, "admin": principal.role == "admin",
            "can_link": site.active and not principal.catalog_editor and Permission.EDIT in principal.permissions}


class SalesTarget(BaseModel):
    product_id: str
    expected_revision_id: UUID


class SalesBatch(BaseModel):
    items: list[SalesTarget] = Field(min_length=1, max_length=5000)
    backorder: StrictBool


@router.post("/sales")
def sales_batch(site_key: str, body: SalesBatch, principal=Depends(require_catalog_edit),
                service: SitesService = Depends(sites_service), request_id=Depends(request_id_dep)):
    org = principal.org_id
    updated = 0
    try:
        if not service._require_site(org, site_key).active:
            fail("Нет доступа к каталогу.", 403)
        if len({row.product_id for row in body.items}) != len(body.items):
            fail("Повторяющиеся товары.", 422)
        for row in sorted(body.items, key=lambda x: x.product_id):
            site, schema, item = service.get_product(org, site_key, row.product_id)
            entry = service.entries.lock_by_id(org, item.id)
            head = service.revisions.get_head(org, item.id)
            if not entry or entry.archived_at or not head or head.id != row.expected_revision_id:
                fail("Карточка изменилась. Обновите список.")
            if entry.catalog_control.get("source"):
                fail("Измените основную карточку или исключите связанные товары из выбора.", 422)
            if head.payload.get("category") == "services":
                fail("Исключите услуги из выбора. У них нет складского остатка.", 422)
            policy = head.payload.get("sales", {})
            if policy.get("backorder", True) == body.backorder:
                continue
            service._create_revision_for_resolved_entry(
                org_id=org, site=site, content_type=schema, entry=entry,
                actor_sub=principal.sub, base_revision_id=head.id,
                payload={**head.payload, "sales": {**policy, "backorder": body.backorder}},
                request_id=request_id, label="product", protect_sbis_fields=True, commit=False)
            updated += 1
        service.db.commit()
        return {"updated": updated, "unchanged": len(body.items) - updated}
    except ServiceError as exc:
        service.db.rollback()
        return JSONResponse({"error": {"message": exc.message, "code": exc.code}}, status_code=exc.status_code)


class TransferTarget(BaseModel):
    entry_id: UUID
    revision: UUID
    version: str


class PrepareTransfer(BaseModel):
    items: list[TransferTarget] = Field(min_length=1, max_length=500)


@router.post("/prepare-transfer")
def prepare_transfer(site_key: str, body: PrepareTransfer, principal=Depends(require_catalog_edit),
                     service: SitesService = Depends(sites_service), request_id=Depends(request_id_dep)):
    db, org = service.db, principal.org_id
    if (org, site_key, principal.role) != ("wcb", "worldcashbox", "admin") or principal.catalog_editor:
        return JSONResponse({"error": {"message": "Требуются права администратора."}}, status_code=403)
    targets = {item.entry_id: item for item in body.items}
    try:
        site = service._require_site(org, site_key)
        schema = db.scalar(select(ContentType).where(
            ContentType.org_id == org, ContentType.site_id == site.id,
            ContentType.key == "product", ContentType.schema_version == 1).with_for_update())
        if not site.active or not schema or len(targets) != len(body.items):
            fail("Проверьте каталог и состав пакета.")
        entries = db.scalars(select(Entry).where(
            Entry.org_id == org, Entry.site_id == site.id, Entry.content_type_id == schema.id,
            Entry.archived_at.is_(None), Entry.id.in_(targets.keys())).order_by(Entry.id).with_for_update()).all()
        heads = db.scalars(select(Revision).where(
            Revision.org_id == org, Revision.entry_id.in_(targets.keys())).distinct(Revision.entry_id)
            .order_by(Revision.entry_id, Revision.number.desc())).all()
        linked = db.scalar(select(Entry.id).where(
            Entry.org_id == org, Entry.archived_at.is_(None),
            Entry.catalog_control["source"].astext.in_([str(key) for key in targets])).limit(1))
        latest = {h.entry_id: h for h in heads}
        if linked or len(entries) != len(targets):
            fail("Состав или связи карточек изменились.")
        for entry in entries:
            target, head = targets[entry.id], latest.get(entry.id)
            control = entry.catalog_control
            if (not head or head.id != target.revision or not head.payload.get("sbisId")
                    or version(entry, schema.import_mode) != target.version or control.get("pending")
                    or control.get("source") or control.get("mode") == "off"):
                fail("Карточка изменилась. Повторите сверку.")
            entry.catalog_control = {**control, "mode": "off"}
            service.audit.create(org_id=org, site_id=site.id, actor_sub=principal.sub,
                                 action="catalog.prepare_transfer", entity_type="entry",
                                 entity_id=str(entry.id), result="success", request_id=request_id,
                                 metadata={"previous_mode": control.get("mode"), "revision": str(head.id)})
        db.commit()
        return {"prepared": len(entries)}
    except ServiceError as exc:
        db.rollback()
        return JSONResponse({"error": {"message": exc.message, "code": exc.code}}, status_code=exc.status_code)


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
        if body.action in ("link", "unlink") and (principal.catalog_editor or not site.active):
            fail("Нет доступа к связям между сайтами.", 403)
        if body.action == "link":
            if not body.source or not body.source_revision:
                fail("Укажите основную карточку и её версию.", 422)
            source = service.entries.lock_by_id(org, body.source)
            if (not source or source.site_id == site.id or source.archived_at
                    or source.catalog_control.get("source")):
                fail("Источник недоступен.")
            master = service.sites.get_by_id(org, source.site_id)
            product = service.content_types.get(org, source.site_id, "product", 1)
            if not master or not master.active or not product or source.content_type_id != product.id:
                fail("Источник недоступен.")
            original = service.revisions.get_head(org, source.id)
            if not original or original.id != body.source_revision:
                fail("Исходный товар изменился. Обновите список.")
            if any(card.site_id == site.id for card in service._linked_cards(source)):
                fail("На этом сайте уже есть связанная карточка.")

        if source:
            # Reciprocal requests must not wait on each other's source locks.
            entry = db.scalar(select(Entry).where(Entry.org_id == org, Entry.id == entry_id)
                              .execution_options(populate_existing=True).with_for_update(nowait=True))
        else:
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
            if control.get("source") or service._linked_cards(entry):
                fail("Сначала отвяжите существующие карточки.")
            if control.get("pending"):
                fail("Сначала согласуйте изменения из обмена.")
            control.pop("base", None)
            control["source"] = str(source.id)
            payload = shared_payload(payload, original.payload)
        elif action == "unlink":
            control.pop("source", None)
        elif control.get("source"):
            fail("Настройте обмен в основной карточке.", 422)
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
    except OperationalError as exc:
        db.rollback()
        if getattr(exc.orig, "sqlstate", None) != "55P03":
            raise
        return JSONResponse({"error": {"message": "Карточка занята. Повторите попытку."}}, status_code=409)
    except IntegrityError:
        db.rollback()
        return JSONResponse({"error": {"message": "Карточка используется или код занят.", "code": "conflict"}}, status_code=409)
