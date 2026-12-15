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
