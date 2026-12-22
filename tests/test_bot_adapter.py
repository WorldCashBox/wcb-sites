from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import httpx
import pytest
from fastapi import HTTPException
from app.integrations import office_requests as adapter
from app.routers.chatbots import Turn


def test_bot_proxy():
    config = SimpleNamespace(
        office_request_tokens={"org": {"shop": "x" * 40}},
        office_url="https://office.test",
        office_registry_timeout_seconds=1,
    )
    actor = SimpleNamespace(org_id="org", sub="admin")
    body = Turn(
        external_id=uuid4(), conversationId=uuid4(), message="hi", answer="hello"
    )
    with patch.object(httpx, "Client") as factory:
        client = factory.return_value.__enter__.return_value
        client.request.return_value.json.return_value = {"created": True}
        assert adapter.bot_machine(config, "org", "shop", body)["created"]
        client.request.assert_called_once_with(
            "POST",
            "chatbots/ingest/shop",
            headers={"X-Request-Org": "org"},
            json=body.model_dump(mode="json"),
        )
        with patch.object(adapter, "extract_access_token", return_value="token"):
            context = {"sub": "admin", "org_id": "org", "modules": ["sites"]}
            client.get.return_value.json.return_value = context
            adapter.bot_admin(config, None, actor, "shop", suffix="/conversations")
            client.request.assert_called_with("GET", "chatbots/shop/conversations")
            context["org_id"] = "other"
            with pytest.raises(HTTPException) as error:
                adapter.bot_admin(config, None, actor, "shop")
            assert error.value.status_code == 403


def test_bot_decision_requires_cutover_and_proxies_only_the_scoped_site():
    from app.routers.chatbots import Question, resolve, Selection, recommend

    config = SimpleNamespace(office_chatbot_sites={"wcb": ["worldcashbox"]})
    params = {"org": "wcb"}
    question = Question(message="Help")
    with patch.object(adapter, "bot_machine") as call:
        with pytest.raises(HTTPException) as error:
            resolve("evobox", question, config, params)
        assert error.value.status_code == 404
        call.assert_not_called()
        resolve("worldcashbox", question, config, params)
        call.assert_called_once_with(
            config, "wcb", "worldcashbox", question, suffix="/resolve"
        )
        selection = Selection(
            businessType="retail", size="small", needs=["pos"], budget="low"
        )
        recommend("worldcashbox", selection, config, params)
        call.assert_called_with(
            config, "wcb", "worldcashbox", selection, suffix="/recommend"
        )
