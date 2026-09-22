from __future__ import annotations

import json
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any

from jwt import PyJWTError
import jwt
from fastapi import Request, status
from jsonschema import Draft202012Validator, FormatChecker
from jsonschema.exceptions import ValidationError

from app.config import Settings

OFFICE_MODULE_ID = "sites"
OFFICE_ALGORITHM = "HS256"
OFFICE_ROLES = frozenset({"viewer", "manager", "admin"})
MANIFEST_DIR = Path(__file__).resolve().parent / "manifests"
FORMAT_CHECKER = FormatChecker()


class AuthError(Exception):
    def __init__(self, status_code: int, code: str) -> None:
        super().__init__(code)
        self.status_code = status_code
        self.code = code


class Permission(StrEnum):
    READ = "read"
    EDIT = "edit"
    PUBLISH = "publish"
    ROLLBACK = "rollback"


ROLE_PERMISSIONS: dict[str, frozenset[Permission]] = {
    "viewer": frozenset({Permission.READ}),
    "manager": frozenset({Permission.READ, Permission.EDIT}),
    "admin": frozenset(
        {
            Permission.READ,
            Permission.EDIT,
            Permission.PUBLISH,
            Permission.ROLLBACK,
        }
    ),
}


@dataclass(frozen=True, slots=True)
class Principal:
    sub: str
    org_id: str
    email: str
    name: str
    role: str
    permissions: frozenset[Permission]

    def require(self, permission: Permission) -> None:
        if permission not in self.permissions:
            raise AuthError(status.HTTP_403_FORBIDDEN, "permission_forbidden")


def extract_access_token(request: Request, settings: Settings) -> str:
    authorization = request.headers.get("authorization")
    if authorization is not None:
        scheme, _, value = authorization.partition(" ")
        if scheme.lower() != "bearer" or not value.strip():
            raise AuthError(status.HTTP_401_UNAUTHORIZED, "unauthorized")
        return value.strip()

    token = request.cookies.get(settings.office_access_cookie)
    if not token or not token.strip():
        raise AuthError(status.HTTP_401_UNAUTHORIZED, "unauthorized")
    return token.strip()


def authenticate_office_token(token: str, settings: Settings) -> Principal:
    if not settings.auth_configured():
        raise AuthError(status.HTTP_503_SERVICE_UNAVAILABLE, "auth_not_configured")

    try:
        claims = jwt.decode(
            token,
            settings.office_jwt_secret,
            algorithms=[OFFICE_ALGORITHM],
            audience=settings.office_jwt_audience,
            issuer=settings.office_jwt_issuer,
            options={
                "require": ["sub", "org_id", "iss", "aud", "type", "exp", "iat"],
                "verify_aud": True,
                "verify_iss": True,
                "verify_exp": True,
            },
        )
    except PyJWTError as exc:
        raise AuthError(status.HTTP_401_UNAUTHORIZED, "unauthorized") from exc

    if claims.get("type") != "access":
        raise AuthError(status.HTTP_401_UNAUTHORIZED, "unauthorized")

    for key in ("sub", "org_id"):
        value = claims.get(key)
        if not isinstance(value, str) or not value.strip():
            raise AuthError(status.HTTP_401_UNAUTHORIZED, "unauthorized")

    modules = claims.get("modules")
    if (
        not isinstance(modules, list)
        or len(modules) == 0
        or not all(isinstance(item, str) and item.strip() for item in modules)
        or OFFICE_MODULE_ID not in modules
    ):
        raise AuthError(status.HTTP_403_FORBIDDEN, "module_forbidden")

    role = claims.get("role")
    if role not in OFFICE_ROLES:
        raise AuthError(status.HTTP_403_FORBIDDEN, "role_forbidden")

    email = claims.get("email")
    name = claims.get("name")
    if not isinstance(email, str) or not email.strip():
        email = ""
    if not isinstance(name, str) or not name.strip():
        name = ""

    return Principal(
        sub=claims["sub"].strip(),
        org_id=claims["org_id"].strip(),
        email=email.strip(),
        name=name.strip(),
        role=role,
        permissions=ROLE_PERMISSIONS[role],
    )


def load_site_settings_schema() -> dict[str, Any]:
    path = MANIFEST_DIR / "worldcashbox" / "site_settings_v1.json"
    return json.loads(path.read_text(encoding="utf-8"))


def load_page_home_schema(schema_version: int = 1) -> dict[str, Any]:
    path = MANIFEST_DIR / "worldcashbox" / f"page_home_v{schema_version}.json"
    return json.loads(path.read_text(encoding="utf-8"))


def load_promotion_schema() -> dict[str, Any]:
    path = MANIFEST_DIR / "worldcashbox" / "promotion_v1.json"
    return json.loads(path.read_text(encoding="utf-8"))


def load_catalog_taxonomy_schema() -> dict[str, Any]:
    path = MANIFEST_DIR / "worldcashbox" / "catalog_taxonomy_v1.json"
    return json.loads(path.read_text(encoding="utf-8"))


def load_product_schema() -> dict[str, Any]:
    path = MANIFEST_DIR / "worldcashbox" / "product_v1.json"
    return json.loads(path.read_text(encoding="utf-8"))


def validate_payload(schema: dict[str, Any], payload: Any) -> list[dict[str, str]]:
    validator = Draft202012Validator(schema, format_checker=FORMAT_CHECKER)
    errors: list[dict[str, str]] = []
    for error in sorted(validator.iter_errors(payload), key=lambda e: list(e.path)):
        path = ".".join(str(part) for part in error.path) or "$"
        errors.append({"path": path, "message": error.message})
    return errors


def schema_validation_error_from_exc(exc: ValidationError) -> dict[str, str]:
    path = ".".join(str(part) for part in exc.path) or "$"
    return {"path": path, "message": exc.message}
