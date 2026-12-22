"""Site-scoped adapter. Never fall back to a second store after cutover."""
import re

import httpx
from fastapi import HTTPException

from app.security import extract_access_token


def enabled(settings, org, key):
    return key in settings.office_request_sites.get(org, [])


def _call(settings, token, method, path, *, principal=None, resource="requests", **kwargs):
    def checked(response):
        if response.status_code in {401, 403, 404, 409, 422}:
            raise HTTPException(response.status_code, "Office rejected request")
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict):
            raise ValueError()
        return data

    try:
        with httpx.Client(
            base_url=settings.office_url.rstrip("/") + "/api/v1/",
            timeout=settings.office_registry_timeout_seconds,
            follow_redirects=False, trust_env=False,
            headers={"Authorization": "Bearer " + token},
        ) as client:
            if principal:
                context = checked(client.get("auth/session-context"))
                modules = context.get("modules")
                required = {"sites"} if resource == "chatbots" else {"sites", "requests"}
                if (context.get("org_id") != principal.org_id or context.get("sub") != principal.sub
                        or not isinstance(modules, list) or not required.issubset(modules)):
                    raise HTTPException(403, "Office session mismatch")
            return checked(client.request(method, resource + "/" + path, **kwargs))
    except (httpx.HTTPError, ValueError):
        raise HTTPException(502, "Office requests unavailable") from None


def _check_key(key):
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", key):
        raise HTTPException(404, "Invalid source")


def submit(settings, org, key, body):
    _check_key(key)
    token = settings.office_request_tokens.get(org, {}).get(key, "")
    if len(token.strip()) < 32:
        raise HTTPException(503, "Request intake unavailable")
    result = _call(settings, token, "POST", "ingest/" + key,
                   headers={"X-Request-Org": org}, json=body.model_dump(mode="json"))
    if not isinstance(result.get("created"), bool):
        raise HTTPException(502, "Invalid receipt")
    return {"created": result["created"]}


def user_call(settings, request, principal, key, method="GET", suffix="", **kwargs):
    _check_key(key)
    return _call(settings, extract_access_token(request, settings), method,
                 "site-" + key + suffix, principal=principal, **kwargs)


def bot_machine(settings, org, key, body=None, *, suffix=""):
    _check_key(key)
    token = settings.office_request_tokens.get(org, {}).get(key, "")
    if len(token.strip()) < 32:
        raise HTTPException(503, "Bot unavailable")
    return _call(settings, token, "POST" if body else "GET", "ingest/" + key + suffix,
                 resource="chatbots", headers={"X-Request-Org": org},
                 json=body.model_dump(mode="json") if body else None)


def bot_admin(settings, request, principal, key, method="GET", suffix="", **kwargs):
    _check_key(key)
    return _call(settings, extract_access_token(request, settings), method,
                 key + suffix, principal=principal, resource="chatbots", **kwargs)
