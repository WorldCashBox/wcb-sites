from __future__ import annotations

import hmac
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
MACHINE_SBIS_SUB = "machine:sbis-sync"
MACHINE_ARTICLE_SUB = "machine:article-sync"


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
    "manager": frozenset({Permission.READ, Permission.EDIT, Permission.PUBLISH}),
    "admin": frozenset(
        {
            Permission.READ,
            Permission.EDIT,
            Permission.PUBLISH,
            Permission.ROLLBACK,
        }
    ),
}

MACHINE_SBIS_PERMISSIONS = frozenset({Permission.READ, Permission.EDIT})
MACHINE_ARTICLE_PERMISSIONS = frozenset({Permission.READ, Permission.EDIT})


@dataclass(frozen=True, slots=True)
class Principal:
    sub: str
    org_id: str
    email: str
    name: str
    role: str
    permissions: frozenset[Permission]
    machine_scope: str | None = None
    catalog_editor: bool = False

    def require(self, permission: Permission) -> None:
        if permission not in self.permissions:
            raise AuthError(status.HTTP_403_FORBIDDEN, "permission_forbidden")

    @property
    def is_sbis_machine(self) -> bool:
        return self.machine_scope == "sbis-sync"

    @property
    def is_article_machine(self) -> bool:
        return self.machine_scope == "article-sync"

    @property
    def is_machine(self) -> bool:
        return self.machine_scope is not None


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


def _authenticate_machine_token(
    token: str,
    *,
    expected_secret: str,
    org_id: str,
    sub: str,
    name: str,
    machine_scope: str,
    permissions: frozenset[Permission],
) -> Principal | None:
    """Fail-closed constant-time machine secret check. Never grants publish/rollback."""
    expected = expected_secret.strip()
    if len(expected) < 32:
        return None
    provided = token.strip()
    if len(provided) != len(expected):
        dummy = expected.encode("utf-8")
        hmac.compare_digest(dummy, dummy)
        return None
    if not hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8")):
        return None
    return Principal(
        sub=sub,
        org_id=org_id.strip() or "wcb",
        email="",
        name=name,
        role="machine",
        permissions=permissions,
        machine_scope=machine_scope,
    )


def authenticate_sbis_machine_token(
    token: str, settings: Settings
) -> Principal | None:
    """Return a scoped machine principal when the bearer matches SBIS_SYNC_SECRET."""
    return _authenticate_machine_token(
        token,
        expected_secret=settings.sbis_sync_secret,
        org_id=settings.sbis_sync_org_id,
        sub=MACHINE_SBIS_SUB,
        name="SBIS sync",
        machine_scope="sbis-sync",
        permissions=MACHINE_SBIS_PERMISSIONS,
    )


def authenticate_article_machine_token(
    token: str, settings: Settings
) -> Principal | None:
    """Return a scoped machine principal when the bearer matches ARTICLE_SYNC_SECRET."""
    return _authenticate_machine_token(
        token,
        expected_secret=settings.article_sync_secret,
        org_id=settings.article_sync_org_id,
        sub=MACHINE_ARTICLE_SUB,
        name="Article sync",
        machine_scope="article-sync",
        permissions=MACHINE_ARTICLE_PERMISSIONS,
    )


def authenticate_office_token(
    token: str,
    settings: Settings,
    *,
    allow_catalog_editor: bool = False,
) -> Principal:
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

    token_type = claims.get("type")
    is_catalog_editor = allow_catalog_editor and token_type == "catalog-editor"
    if token_type != "access" and not is_catalog_editor:
        raise AuthError(status.HTTP_401_UNAUTHORIZED, "unauthorized")

    for key in ("sub", "org_id"):
        value = claims.get(key)
        if not isinstance(value, str) or not value.strip():
            raise AuthError(status.HTTP_401_UNAUTHORIZED, "unauthorized")

    if is_catalog_editor and claims["org_id"] != "wcb":
        raise AuthError(status.HTTP_403_FORBIDDEN, "office_catalog_scope_forbidden")

    required_module = "products" if is_catalog_editor else OFFICE_MODULE_ID
    modules = claims.get("modules")
    if (
        not isinstance(modules, list)
        or len(modules) == 0
        or not all(isinstance(item, str) and item.strip() for item in modules)
        or required_module not in modules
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
        catalog_editor=is_catalog_editor,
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


def load_article_schema() -> dict[str, Any]:
    path = MANIFEST_DIR / "worldcashbox" / "article_v1.json"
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
