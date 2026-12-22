import json
import secrets
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.deps import db_dep, request_id_dep, require_admin, require_read, settings_dep
from app.integrations import office_requests
from app.models import AuditEvent
from app.repositories import SiteRepository

router = APIRouter()
Status = Literal["new", "working", "done", "spam"]


class Lead(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, str_max_length=500)
    external_id: UUID
    name: str = Field(min_length=1)
    phone: str = Field(min_length=1, max_length=50)
    city: str
    formType: Literal["consultation", "request", "callback", "product", "equipment"]
    consent: Literal[True]
    email: str | None = None
    comment: str | None = Field(None, max_length=5000)
    productName: str | None = None
    productSlug: str | None = None
    sourcePage: str | None = Field(None, max_length=2048)
    serviceTopic: str | None = None
    conversationId: str | None = None
    pageSeconds: int | None = Field(None, strict=True, ge=0, le=604800)
    emailOk: bool | None = None
    crmOk: bool | None = None


class Change(BaseModel):
    status: Status
    previous: Status
    revision: int | None = Field(None, ge=1)


def scope(db, org, key):
    site = SiteRepository(db).get_by_key(org, key)
    if not site or not site.registry_id:
        raise HTTPException(404, "Site unavailable")
    return {"org": org, "site": site.id}


def machine(site_key: str, authorization: str = Header(""), settings=Depends(settings_dep),
            db: Session = Depends(db_dep)):
    matches = [
        (org, key) for org, sites in settings.site_ingest_tokens.items()
        for key, token in sites.items()
        if len(token) >= 32 and secrets.compare_digest(
            authorization.encode(), ("Bearer " + token).encode()
        )
    ]
    if len(matches) != 1 or matches[0][1] != site_key:
        raise HTTPException(401, "Unauthorized")
    return scope(db, *matches[0])


@router.post("/internal/{site_key}/leads")
def ingest(site_key: str, body: Lead, params=Depends(machine), db: Session = Depends(db_dep),
           settings=Depends(settings_dep)):
    if office_requests.enabled(settings, params["org"], site_key):
        return office_requests.submit(settings, params["org"], site_key, body)
    params = dict(params)
    payload = body.model_dump(exclude={"external_id"})
    if body.pageSeconds is None:
        payload.pop("pageSeconds")
    params.update(id=uuid4(), external=body.external_id,
                  data=json.dumps(payload))
    inserted = db.scalar(text("""
        INSERT INTO site_leads (id,org_id,site_id,external_id,payload)
        VALUES (:id,:org,:site,:external,CAST(:data AS jsonb))
        ON CONFLICT (org_id,site_id,external_id) DO NOTHING RETURNING id
    """), params)
    if not inserted and not db.scalar(text("""
        SELECT id FROM site_leads WHERE org_id=:org AND site_id=:site
        AND external_id=:external AND payload=CAST(:data AS jsonb)
    """), params):
        raise HTTPException(409, "Conflicting lead")
    db.commit()
    return {"created": bool(inserted)}


@router.get("/sites/{site_key}/leads")
def leads(site_key: str, request: Request, response: Response, offset: int = Query(0, ge=0),
          principal=Depends(require_read), db: Session = Depends(db_dep), settings=Depends(settings_dep)):
    response.headers["Cache-Control"] = "private, no-store"
    params = scope(db, principal.org_id, site_key)
    if office_requests.enabled(settings, principal.org_id, site_key):
        data = office_requests.user_call(settings, request, principal, site_key, params={"offset": offset})
        if not isinstance(data.get("items"), list) or any(
            not isinstance(row, dict) or row.get("source") != "site-" + site_key for row in data["items"]
        ):
            raise HTTPException(502, "Invalid Office response")
        return data
    require_admin(principal)
    rows = db.execute(text("""
        SELECT id, created_at, status, payload FROM site_leads
        WHERE org_id=:org AND site_id=:site ORDER BY created_at DESC,id DESC
        LIMIT 51 OFFSET :offset
    """), dict(params, offset=offset)).mappings().all()
    return {"items": [dict(row) for row in rows[:50]], "more": len(rows) > 50}


@router.patch("/sites/{site_key}/leads/{lead_id}")
def change(site_key: str, lead_id: UUID, body: Change, request: Request, principal=Depends(require_read),
           settings=Depends(settings_dep),
           db: Session = Depends(db_dep), request_id=Depends(request_id_dep)):
    params = scope(db, principal.org_id, site_key)
    if office_requests.enabled(settings, principal.org_id, site_key):
        if body.revision is None:
            raise HTTPException(409, "Refresh leads")
        result = office_requests.user_call(settings, request, principal, site_key, "PATCH",
                                           "/" + str(lead_id), json=body.model_dump())
        if result.get("ok") is not True:
            raise HTTPException(502, "Invalid receipt")
        return {"status": body.status}
    require_admin(principal)
    if body.revision is not None:
        raise HTTPException(409, "Refresh leads")
    changed = db.scalar(text("""
        UPDATE site_leads SET status=:status WHERE org_id=:org AND site_id=:site
        AND id=:id AND status=:previous RETURNING id
    """), dict(params, id=lead_id, **body.model_dump()))
    if not changed:
        raise HTTPException(409, "Refresh leads")
    db.add(AuditEvent(org_id=principal.org_id, site_id=params["site"], actor_sub=principal.sub,
                      action="lead.status." + body.status, entity_type="lead",
                      entity_id=str(lead_id), result="success", request_id=request_id))
    db.commit()
    return {"status": body.status}
