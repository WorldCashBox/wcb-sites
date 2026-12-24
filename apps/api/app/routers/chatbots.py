from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.deps import db_dep, request_id_dep, require_admin, settings_dep
from app.integrations import office_requests
from app.models import AuditEvent
from app.routers.leads import machine, scope

router = APIRouter()

# Keep the admin chatbot configuration route in the production API contract.


class Turn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    external_id: UUID
    conversationId: UUID
    message: str = Field(min_length=1, max_length=500)
    answer: str = Field(min_length=1, max_length=20000)


@router.post("/internal/{site_key}/turns")
def turn(site_key: str, body: Turn, config=Depends(settings_dep), params=Depends(machine), db: Session = Depends(db_dep)):
    if site_key in config.office_chatbot_sites.get(params["org"], []):
        return office_requests.bot_machine(config, params["org"], site_key, body)
    if not profile(db, params)["history_enabled"]:
        return {"created": False}
    inserted = db.scalar(text("""
        INSERT INTO assistant_turns(org_id,site_id,external_id,conversation_id,message,answer)
        VALUES (:org,:site,:external_id,:conversationId,:message,:answer)
        ON CONFLICT DO NOTHING RETURNING external_id
    """), dict(params, **body.model_dump()))
    db.commit()
    return {"created": bool(inserted)}


@router.get("/sites/{site_key}/conversations")
def conversations(site_key: str, request: Request, response: Response, offset: int = Query(0, ge=0),
                  conversation: UUID | None = None,
                  config=Depends(settings_dep),
                  principal=Depends(require_admin), db: Session = Depends(db_dep)):
    response.headers["Cache-Control"] = "private, no-store"
    if site_key in config.office_chatbot_sites.get(principal.org_id, []):
        scope(db, principal.org_id, site_key)
        query = {"offset": offset}
        if conversation:
            query["conversation"] = str(conversation)
        return office_requests.bot_admin(config, request, principal, site_key,
                                         suffix="/conversations", params=query)
    params = scope(db, principal.org_id, site_key)
    rows = db.execute(text("""
        WITH recent AS (
            SELECT conversation_id, max(created_at) AS latest FROM assistant_turns
            WHERE org_id=:org AND site_id=:site GROUP BY conversation_id
            ORDER BY latest DESC, conversation_id LIMIT 21 OFFSET :offset
        )
        SELECT r.conversation_id AS id, r.latest, (
            SELECT jsonb_agg(jsonb_build_object('message', message, 'answer', answer,
                'time',created_at) ORDER BY created_at,external_id)
            FROM assistant_turns t WHERE t.org_id=:org AND t.site_id=:site
            AND t.conversation_id=r.conversation_id
        ) AS turns FROM recent r ORDER BY r.latest DESC, r.conversation_id
    """), dict(params, offset=offset)).mappings().all()
    ids = [str(row["id"]) for row in rows[:20]]
    names = {}
    if ids and office_requests.enabled(config, principal.org_id, site_key):
        try:
            names = office_requests.user_call(config, request, principal, site_key,
                                               suffix="/conversation-names", params={"ids": ids})
        except HTTPException:
            # A conversation remains available without access to the request module.
            pass
    elif ids:
        names = dict(db.execute(text("""
            SELECT payload->>'conversationId', payload->>'name' FROM site_leads
            WHERE org_id=:org AND site_id=:site AND payload->>'conversationId'=ANY(:ids)
            ORDER BY created_at, id
        """), dict(params, ids=ids)).all())
    return {"items": [dict(row, name=names.get(str(row["id"]))) for row in rows[:20]],
            "more": len(rows) > 20}


class Profile(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=80)
    welcome: str = Field(min_length=1, max_length=1000)
    history_enabled: bool
    version: int = Field(ge=0)


def profile(db, params):
    row = db.execute(text("""
        SELECT name, welcome, history_enabled, version FROM site_chatbots
        WHERE org_id=:org AND site_id=:site
    """), params).mappings().first()
    return dict(row) if row else dict(name="", welcome="", history_enabled=False, version=0)


@router.get("/internal/{site_key}/chatbot")
def widget(site_key: str, config=Depends(settings_dep), params=Depends(machine), db: Session = Depends(db_dep)):
    if site_key in config.office_chatbot_sites.get(params["org"], []):
        return office_requests.bot_machine(config, params["org"], site_key)
    return profile(db, params)


@router.get("/sites/{site_key}/chatbot")
def settings(site_key: str, request: Request, response: Response, config=Depends(settings_dep), principal=Depends(require_admin), db: Session = Depends(db_dep)):
    response.headers["Cache-Control"] = "private, no-store"
    params = scope(db, principal.org_id, site_key)
    if site_key in config.office_chatbot_sites.get(principal.org_id, []):
        return office_requests.bot_admin(config, request, principal, site_key)
    return profile(db, params)


@router.put("/sites/{site_key}/chatbot")
def configure(site_key: str, body: Profile, request: Request, config=Depends(settings_dep), principal=Depends(require_admin),
              db: Session = Depends(db_dep), request_id=Depends(request_id_dep)):
    params = scope(db, principal.org_id, site_key)
    if site_key in config.office_chatbot_sites.get(principal.org_id, []):
        return office_requests.bot_admin(config, request, principal, site_key, "PUT", json=body.model_dump())
    query = """
        INSERT INTO site_chatbots(org_id,site_id,name,welcome,history_enabled,version)
        VALUES (:org,:site,:name,:welcome,:history_enabled,1)
        ON CONFLICT DO NOTHING
    """ if not body.version else """
        UPDATE site_chatbots SET name=:name, welcome=:welcome,
        history_enabled=:history_enabled, version=version+1
        WHERE org_id=:org AND site_id=:site AND version=:version
    """
    row = db.execute(text(query + " RETURNING name,welcome,history_enabled,version"),
                     dict(params, **body.model_dump())).mappings().first()
    if not row:
        raise HTTPException(409, "Refresh chatbot settings")
    db.add(AuditEvent(org_id=principal.org_id, site_id=params["site"], actor_sub=principal.sub,
                      action="chatbot.configure", entity_type="chatbot",
                      entity_id=str(params["site"]), result="success", request_id=request_id))
    db.commit()
    return dict(row)


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message: str = Field(min_length=1, max_length=500)
    history: list[dict[str, str]] = Field(default_factory=list, max_length=12)
    catalog: str = Field(default="", max_length=8000)
    price: str = Field(default="", max_length=5000)
    kso: str = Field(default="", max_length=5000)


@router.post("/internal/{site_key}/resolve")
def resolve(site_key: str, body: Question, config=Depends(settings_dep), params=Depends(machine)):
    if site_key not in config.office_chatbot_sites.get(params["org"], []):
        raise HTTPException(404, "Office bot disabled")
    return office_requests.bot_machine(config, params["org"], site_key, body, suffix="/resolve")


@router.get("/internal/{site_key}/suggestions")
def suggestions(site_key: str, config=Depends(settings_dep), params=Depends(machine)):
    if site_key not in config.office_chatbot_sites.get(params["org"], []):
        raise HTTPException(404, "Office bot disabled")
    return office_requests.bot_machine(config, params["org"], site_key, suffix="/suggestions")


class Selection(BaseModel):
    businessType: str
    needs: list[str] = Field(max_length=4)
    budget: str
    size: str


@router.post("/internal/{site_key}/recommend")
def recommend(site_key: str, body: Selection, config=Depends(settings_dep), params=Depends(machine)):
    if site_key not in config.office_chatbot_sites.get(params["org"], []):
        raise HTTPException(404, "Office bot disabled")
    return office_requests.bot_machine(config, params["org"], site_key, body, suffix="/recommend")
