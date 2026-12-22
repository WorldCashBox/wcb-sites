import uuid
from datetime import UTC, datetime

from tests.conftest import auth_header, make_token


def test_leads(client, db_session, monkeypatch):
    from app.config import get_settings
    from app.models import SiteRef

    db_session.add(SiteRef(org_id="wcb", site_key="evobox", name="EVOBOX", active=True,
                           registry_id=uuid.uuid4(), registry_version=1,
                           registry_synced_at=datetime.now(UTC)))
    db_session.commit()
    token = uuid.uuid4().hex
    monkeypatch.setattr(get_settings(), "site_ingest_tokens", {"wcb": {"evobox": token}})
    incoming = "/api/v1/internal/evobox/leads"
    path = "/api/v1/sites/evobox/leads"
    data = dict(external_id=str(uuid.uuid4()), name="Example", phone="123", city="City",
                formType="callback", consent=True, conversationId=str(uuid.uuid4()))
    assert client.post(incoming, json=data).status_code == 401
    machine = auth_header(token)
    for created in [True, False]:
        assert client.post(incoming, json=data, headers=machine).json() == {"created": created}
    assert client.post(incoming, json=dict(data, name="B"), headers=machine).status_code == 409
    assert client.get(path, headers=machine).status_code == 401
    assert client.get(path, headers=auth_header(make_token(role="editor"))).status_code == 403
    assert client.get(path, headers=auth_header(make_token(org_id="other"))).status_code == 404
    admin = auth_header(make_token())
    turns = "/api/v1/internal/evobox/turns"
    chats = "/api/v1/sites/evobox/conversations"
    turn = dict(external_id=str(uuid.uuid4()), conversationId=data["conversationId"],
                message="Question", answer="Answer")
    assert client.post(turns, json=turn).status_code == 401
    config = "/api/v1/sites/evobox/chatbot"
    widget = "/api/v1/internal/evobox/chatbot"
    assert client.get(widget.replace("evobox", "other"), headers=machine).status_code == 401
    assert client.post(turns, json=turn, headers=machine).json() == {"created": False}
    assert not client.get(chats, headers=admin).json()["items"]
    profile = dict(name="Eva", welcome="Welcome", history_enabled=True, version=0)
    assert client.put(config, json=profile, headers=machine).status_code == 401
    assert client.put(config, json=profile, headers=admin).json()["version"] == 1
    assert client.put(config, json=profile, headers=admin).status_code == 409
    assert client.get(widget, headers=machine).json() == dict(profile, version=1)
    for created in [True, False]:
        assert client.post(turns, json=turn, headers=machine).json() == {"created": created}
    assert client.get(chats, headers=machine).status_code == 401
    assert client.get(chats, headers=auth_header(make_token(role="editor"))).status_code == 403
    chat, = client.get(chats, headers=admin).json()["items"]
    assert chat["name"] == data["name"]
    pair, = chat["turns"]
    assert (pair["message"], pair["answer"]) == ("Question", "Answer")
    row, = client.get(path, headers=admin).json()["items"]
    assert row["status"] == "new"
    update = dict(status="working", previous="new")
    for code in [200, 409]:
        assert client.patch(path + "/" + row["id"], json=update, headers=admin).status_code == code
    assert client.get(path, headers=admin).json()["items"][0]["status"] == "working"


def test_office_requests(client, db_session, monkeypatch):
    import json
    import httpx
    from sqlalchemy import text
    from app.config import get_settings
    from app.models import SiteRef

    site_id = uuid.uuid4()
    db_session.add(SiteRef(id=site_id, org_id="wcb", site_key="evobox", name="EvoBox",
                           active=True, registry_id=uuid.uuid4(), registry_version=1,
                           registry_synced_at=datetime.now(UTC)))
    db_session.commit()
    cfg = get_settings()
    inbound, outbound = uuid.uuid4().hex, uuid.uuid4().hex
    monkeypatch.setattr(cfg, "site_ingest_tokens", {"wcb": {"evobox": inbound}})
    monkeypatch.setattr(cfg, "office_request_sites", {"wcb": ["evobox"]})
    monkeypatch.setattr(cfg, "office_url", "https://office.test")
    path = "/api/v1/sites/evobox/leads"
    intake = "/api/v1/internal/evobox/leads"
    manager = auth_header(make_token(role="manager", modules=["sites", "requests"]))
    data = dict(external_id=str(uuid.uuid4()), name="Customer", phone="123", city="City",
                formType="callback", consent=True, pageSeconds=1, conversationId=str(uuid.uuid4()))
    assert client.post(intake, headers=auth_header(inbound), json=data).status_code == 503
    monkeypatch.setattr(cfg, "office_request_tokens", {"wcb": {"evobox": outbound}})
    key = str(uuid.uuid4())
    context = dict(org_id="wcb", sub="user-1", modules=["sites", "requests"])
    row = dict(id=key, source="site-evobox", status="new", revision=3, payload=data)
    offline = False

    def handle(req):
        assert req.url.host == "office.test"
        if offline:
            raise httpx.ReadTimeout("timeout")
        if req.url.path == "/api/v1/requests/ingest/evobox":
            assert req.headers["authorization"] == "Bearer " + outbound
            assert req.headers["x-request-org"] == "wcb"
            assert json.loads(req.content).items() >= data.items()
            return httpx.Response(200, json={"created": True, "id": key})
        assert req.headers["authorization"] != "Bearer " + outbound
        if req.url.path == "/api/v1/auth/session-context":
            return httpx.Response(200, json=context)
        if req.url.path == "/api/v1/requests/site-evobox/conversation-names":
            assert req.url.params["ids"] == data["conversationId"]
            return httpx.Response(200, json={data["conversationId"]: "Customer"})
        if req.method == "PATCH":
            assert req.url.path == "/api/v1/requests/site-evobox/" + key
            change = json.loads(req.content)
            if change["revision"] != row["revision"]:
                return httpx.Response(409)
            row.update(status=change["status"], revision=4)
            return httpx.Response(200, json={"ok": True})
        assert req.url.path == "/api/v1/requests/site-evobox"
        return httpx.Response(200, json={"items": [row], "more": False})

    factory = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kw: factory(transport=httpx.MockTransport(handle), **kw))
    assert client.post(intake, headers=auth_header(inbound), json=data).json() == {"created": True}
    context["org_id"] = "other"
    assert client.get(path, headers=manager).status_code == 403
    context["org_id"] = "wcb"
    context["modules"] = ["sites"]
    assert client.get(path, headers=manager).status_code == 403
    context["modules"].append("requests")
    assert client.get(path, headers=manager).json()["items"] == [row]
    update = dict(previous="new", status="working", revision=3)
    for code in (200, 409):
        assert client.patch(path + "/" + key, headers=manager, json=update).status_code == code
    assert client.get(path, headers=manager).json()["items"][0]["status"] == "working"
    admin = auth_header(make_token(modules=["sites", "requests"]))
    profile = dict(name="Bot", welcome="Welcome", history_enabled=True, version=0)
    assert client.put("/api/v1/sites/evobox/chatbot", json=profile, headers=admin).status_code == 200
    turn = dict(external_id=str(uuid.uuid4()), conversationId=data["conversationId"],
                message="Question", answer="Answer")
    assert client.post("/api/v1/internal/evobox/turns", headers=auth_header(inbound), json=turn).status_code == 200
    chats = "/api/v1/sites/evobox/conversations"
    assert client.get(chats, headers=admin).json()["items"][0]["name"] == "Customer"
    offline = True
    assert client.get(chats, headers=admin).json()["items"][0]["name"] is None
    assert client.get(path, headers=manager).status_code == 502
    assert client.post(intake, headers=auth_header(inbound), json=data).status_code == 502
    assert db_session.scalar(text("SELECT count(*) FROM site_leads WHERE site_id=:site"), {"site":site_id}) == 0
