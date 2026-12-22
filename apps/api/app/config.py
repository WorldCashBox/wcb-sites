import math
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parents[3]


def minimum_release_worker_lease_seconds(delivery_timeout_seconds: float) -> int:
    """Lease must cover reconciliation GET + delivery POST plus a safety buffer."""
    return math.ceil(2 * float(delivery_timeout_seconds)) + 5


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(ROOT_DIR / ".env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "development"
    site_ingest_tokens: dict[str, dict[str, str]] = Field(default_factory=dict, repr=False)
    office_chatbot_sites: dict[str, list[str]] = Field(default_factory=dict)
    office_request_sites: dict[str, list[str]] = Field(default_factory=dict)
    office_request_tokens: dict[str, dict[str, str]] = Field(default_factory=dict, repr=False)
    database_url: str = "postgresql+psycopg://sites:sites@localhost:5434/wcb_sites"
    database_connect_timeout_seconds: int = 3

    office_jwt_secret: str = ""
    office_jwt_issuer: str = ""
    office_jwt_audience: str = "sites"
    office_access_cookie: str = "wcb_access"
    office_refresh_cookie: str = "wcb_refresh"
    # Match Office COOKIE_DOMAIN in production (e.g. .worldcashbox.ru) so logout
    # can clear the shared SSO cookie. Empty = host-only (local/dev).
    office_cookie_domain: str = ""
    office_url: str = "https://office.worldcashbox.ru"
    office_registry_timeout_seconds: float = Field(default=5.0, gt=0, le=30)
    office_registry_max_bytes: int = Field(
        default=1_048_576, ge=1_024, le=10_485_760
    )

    cors_origins: str = "http://localhost:3010"
    sites_web_origin: str = "http://localhost:3010"
    preview_site_origin: str = "https://worldcashbox.ru"
    preview_delivery_secret: str = ""
    preview_delivery_timeout_seconds: float = Field(default=5.0, gt=0, le=15)

    release_site_origin: str = "https://worldcashbox.ru"
    release_delivery_secret: str = ""
    release_delivery_timeout_seconds: float = Field(default=10.0, gt=0, le=60)
    release_worker_lease_seconds: int = Field(default=60, ge=5, le=3600)
    release_worker_poll_seconds: float = Field(default=2.0, gt=0, le=60)
    release_delivery_max_response_bytes: int = Field(
        default=4096, ge=256, le=65_536
    )
    release_snapshot_max_bytes: int = Field(
        default=1_048_576, ge=16_384, le=10_485_760
    )
    release_catalog_snapshot_max_bytes: int = Field(
        default=10_485_760, ge=1_048_576, le=20_971_520
    )
    release_catalog_delivery_secret: str = ""
    evobox_catalog_origin: str = ""
    evobox_catalog_delivery_secret: str = Field(default="", repr=False)
    release_catalog_receive_path: str = "/api/cms-catalog-release/receive"
    release_catalog_deployment_path: str = "/api/cms-catalog-release/deployment"
    release_blog_snapshot_max_bytes: int = Field(
        default=5_242_880, ge=65_536, le=20_971_520
    )
    release_blog_delivery_secret: str = ""
    release_blog_receive_path: str = "/api/cms-blog-release/receive"
    release_blog_deployment_path: str = "/api/cms-blog-release/deployment"
    # Site→CMS SBIS machine credential. Scoped to catalog sync only; never publish.
    sbis_sync_secret: str = ""
    sbis_sync_org_id: str = "wcb"
    sbis_sync_site_key: str = "worldcashbox"
    # CMS→WorldCashBox importer credential. Only the API service receives it.
    sbis_site_import_url: str = "https://worldcashbox.ru/api/sbis/products/import"
    sbis_site_import_secret: str = ""
    # Content Hub→CMS article machine credential. Scoped to article upsert/archive only.
    article_sync_secret: str = ""
    article_sync_org_id: str = "wcb"
    article_sync_site_key: str = "worldcashbox"
    hub_public_url: str = "https://hub.worldcashbox.ru"

    media_s3_endpoint_url: str = ""
    media_s3_region: str = ""
    media_s3_bucket: str = ""
    media_s3_access_key_id: str = ""
    media_s3_secret_access_key: str = ""
    media_public_base_url: str = ""
    media_upload_ttl_seconds: int = Field(default=900, ge=60, le=3600)
    media_max_upload_bytes: int = Field(default=20_971_520, ge=1024, le=104_857_600)

    @property
    def is_production(self) -> bool:
        return self.app_env.lower() in {"production", "prod"}

    @property
    def cors_origin_list(self) -> list[str]:
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]

    def validate_runtime_safety(self) -> None:
        origins = self.cors_origin_list
        if "*" in origins:
            raise RuntimeError(
                "CORS_ORIGINS must not include '*' when credentials are enabled"
            )

        office_url = urlsplit(self.office_url.strip())
        try:
            office_port = office_url.port
        except ValueError as exc:
            raise RuntimeError("OFFICE_URL contains an invalid port") from exc
        if (
            office_url.scheme not in {"http", "https"}
            or not office_url.hostname
            or office_url.username
            or office_url.password
            or office_url.path not in {"", "/"}
            or office_url.query
            or office_url.fragment
        ):
            raise RuntimeError(
                "OFFICE_URL must be an absolute http(s) origin without credentials, "
                "path, query or fragment"
            )
        if office_port is not None and not 1 <= office_port <= 65535:
            raise RuntimeError("OFFICE_URL contains an invalid port")
        if self.is_production and (
            office_url.scheme != "https"
            or office_url.hostname.lower() in {"localhost", "127.0.0.1", "::1"}
        ):
            raise RuntimeError("Production OFFICE_URL must be a non-local HTTPS origin")

        preview_url = urlsplit(self.preview_site_origin.strip())
        if (preview_url.scheme not in {"http", "https"} or not preview_url.hostname
                or preview_url.path not in {"", "/"} or preview_url.query
                or preview_url.fragment or preview_url.username or preview_url.password):
            raise RuntimeError("PREVIEW_SITE_ORIGIN must be an absolute origin")
        if self.is_production and (
            preview_url.scheme != "https" or
            preview_url.hostname.lower() != "worldcashbox.ru"
        ):
            raise RuntimeError("Production PREVIEW_SITE_ORIGIN must be https://worldcashbox.ru")

        release_url = urlsplit(self.release_site_origin.strip())
        if (release_url.scheme not in {"http", "https"} or not release_url.hostname
                or release_url.path not in {"", "/"} or release_url.query
                or release_url.fragment or release_url.username or release_url.password):
            raise RuntimeError("RELEASE_SITE_ORIGIN must be an absolute origin")
        if self.is_production and (
            release_url.scheme != "https"
            or release_url.hostname.lower() != "worldcashbox.ru"
        ):
            raise RuntimeError(
                "Production RELEASE_SITE_ORIGIN must be https://worldcashbox.ru"
            )
        if (
            self.release_delivery_secret.strip()
            and self.preview_delivery_secret.strip()
            and self.release_delivery_secret == self.preview_delivery_secret
        ):
            raise RuntimeError(
                "RELEASE_DELIVERY_SECRET must be distinct from PREVIEW_DELIVERY_SECRET"
            )
        catalog_secret = self.release_catalog_delivery_secret.strip()
        if catalog_secret:
            if len(catalog_secret) < 32:
                raise RuntimeError(
                    "RELEASE_CATALOG_DELIVERY_SECRET must be at least 32 characters"
                )
            if catalog_secret == self.release_delivery_secret.strip():
                raise RuntimeError(
                    "RELEASE_CATALOG_DELIVERY_SECRET must be distinct from "
                    "RELEASE_DELIVERY_SECRET"
                )
            if (
                self.preview_delivery_secret.strip()
                and catalog_secret == self.preview_delivery_secret.strip()
            ):
                raise RuntimeError(
                    "RELEASE_CATALOG_DELIVERY_SECRET must be distinct from "
                    "PREVIEW_DELIVERY_SECRET"
                )
        blog_secret = self.release_blog_delivery_secret.strip()
        if blog_secret:
            if len(blog_secret) < 32:
                raise RuntimeError(
                    "RELEASE_BLOG_DELIVERY_SECRET must be at least 32 characters"
                )
            for other_name, other_value in (
                ("RELEASE_DELIVERY_SECRET", self.release_delivery_secret),
                ("PREVIEW_DELIVERY_SECRET", self.preview_delivery_secret),
                ("RELEASE_CATALOG_DELIVERY_SECRET", self.release_catalog_delivery_secret),
            ):
                if other_value.strip() and blog_secret == other_value.strip():
                    raise RuntimeError(
                        f"RELEASE_BLOG_DELIVERY_SECRET must be distinct from {other_name}"
                    )
        sbis_secret = self.sbis_sync_secret.strip()
        if sbis_secret:
            if len(sbis_secret) < 32:
                raise RuntimeError(
                    "SBIS_SYNC_SECRET must be at least 32 characters"
                )
            for other_name, other_value in (
                ("RELEASE_DELIVERY_SECRET", self.release_delivery_secret),
                ("PREVIEW_DELIVERY_SECRET", self.preview_delivery_secret),
                ("RELEASE_CATALOG_DELIVERY_SECRET", self.release_catalog_delivery_secret),
                ("RELEASE_BLOG_DELIVERY_SECRET", self.release_blog_delivery_secret),
            ):
                if other_value.strip() and sbis_secret == other_value.strip():
                    raise RuntimeError(
                        f"SBIS_SYNC_SECRET must be distinct from {other_name}"
                    )
            if self.sbis_sync_org_id.strip() != "wcb":
                raise RuntimeError("SBIS_SYNC_ORG_ID must be wcb")
            if self.sbis_sync_site_key.strip() != "worldcashbox":
                raise RuntimeError("SBIS_SYNC_SITE_KEY must be worldcashbox")
        sbis_import_secret = self.sbis_site_import_secret.strip()
        if sbis_import_secret:
            if len(sbis_import_secret) < 32:
                raise RuntimeError(
                    "SBIS_SITE_IMPORT_SECRET must be at least 32 characters"
                )
            for other_name, other_value in (
                ("RELEASE_DELIVERY_SECRET", self.release_delivery_secret),
                ("PREVIEW_DELIVERY_SECRET", self.preview_delivery_secret),
                ("RELEASE_CATALOG_DELIVERY_SECRET", self.release_catalog_delivery_secret),
                ("RELEASE_BLOG_DELIVERY_SECRET", self.release_blog_delivery_secret),
                ("SBIS_SYNC_SECRET", self.sbis_sync_secret),
                ("ARTICLE_SYNC_SECRET", self.article_sync_secret),
            ):
                if other_value.strip() and sbis_import_secret == other_value.strip():
                    raise RuntimeError(
                        f"SBIS_SITE_IMPORT_SECRET must be distinct from {other_name}"
                    )
        import_url = urlsplit(self.sbis_site_import_url.strip())
        if (
            import_url.scheme not in {"http", "https"}
            or not import_url.hostname
            or import_url.username
            or import_url.password
            or import_url.query
            or import_url.fragment
            or import_url.path != "/api/sbis/products/import"
        ):
            raise RuntimeError("SBIS_SITE_IMPORT_URL must point to the product import endpoint")
        if self.is_production and (
            import_url.scheme != "https"
            or import_url.hostname.lower() != "worldcashbox.ru"
        ):
            raise RuntimeError("Production SBIS_SITE_IMPORT_URL must use worldcashbox.ru HTTPS")
        article_secret = self.article_sync_secret.strip()
        if article_secret:
            if len(article_secret) < 32:
                raise RuntimeError(
                    "ARTICLE_SYNC_SECRET must be at least 32 characters"
                )
            for other_name, other_value in (
                ("RELEASE_DELIVERY_SECRET", self.release_delivery_secret),
                ("PREVIEW_DELIVERY_SECRET", self.preview_delivery_secret),
                ("RELEASE_CATALOG_DELIVERY_SECRET", self.release_catalog_delivery_secret),
                ("RELEASE_BLOG_DELIVERY_SECRET", self.release_blog_delivery_secret),
                ("SBIS_SYNC_SECRET", self.sbis_sync_secret),
            ):
                if other_value.strip() and article_secret == other_value.strip():
                    raise RuntimeError(
                        f"ARTICLE_SYNC_SECRET must be distinct from {other_name}"
                    )
            if self.article_sync_org_id.strip() != "wcb":
                raise RuntimeError("ARTICLE_SYNC_ORG_ID must be wcb")
            if self.article_sync_site_key.strip() != "worldcashbox":
                raise RuntimeError("ARTICLE_SYNC_SITE_KEY must be worldcashbox")
        for path_name, path_value in (
            ("RELEASE_CATALOG_RECEIVE_PATH", self.release_catalog_receive_path),
            ("RELEASE_CATALOG_DEPLOYMENT_PATH", self.release_catalog_deployment_path),
            ("RELEASE_BLOG_RECEIVE_PATH", self.release_blog_receive_path),
            ("RELEASE_BLOG_DEPLOYMENT_PATH", self.release_blog_deployment_path),
        ):
            value = path_value.strip()
            if not value.startswith("/") or "://" in value or ".." in value:
                raise RuntimeError(f"{path_name} must be an absolute URL path")

        if self.media_public_base_url.strip():
            media_url = urlsplit(self.media_public_base_url.strip())
            if (
                media_url.scheme not in {"http", "https"}
                or not media_url.hostname
                or media_url.username
                or media_url.password
                or media_url.query
                or media_url.fragment
            ):
                raise RuntimeError("MEDIA_PUBLIC_BASE_URL must be an absolute http(s) URL")
            if self.is_production and media_url.scheme != "https":
                raise RuntimeError("Production MEDIA_PUBLIC_BASE_URL must use HTTPS")

        min_lease = minimum_release_worker_lease_seconds(
            self.release_delivery_timeout_seconds
        )
        if self.release_worker_lease_seconds < min_lease:
            raise RuntimeError(
                "RELEASE_WORKER_LEASE_SECONDS must be at least "
                f"{min_lease} to cover reconciliation GET plus delivery POST "
                f"(ceil(2 * RELEASE_DELIVERY_TIMEOUT_SECONDS) + 5; "
                f"timeout={self.release_delivery_timeout_seconds})"
            )

    def validate_worker_configuration(self) -> None:
        """Fail closed before the release worker loop or readiness check.

        Secrets are never included in raised messages. The API may start without
        a release secret in development/test; the production worker must not.
        """
        self.validate_runtime_safety()

        secret = self.release_delivery_secret.strip()
        if not secret:
            raise RuntimeError(
                "RELEASE_DELIVERY_SECRET is required for the release worker"
            )
        if len(secret) < 32:
            raise RuntimeError(
                "RELEASE_DELIVERY_SECRET must be at least 32 characters"
            )

        catalog_secret = self.release_catalog_delivery_secret.strip()
        if not catalog_secret:
            raise RuntimeError(
                "RELEASE_CATALOG_DELIVERY_SECRET is required for the release worker"
            )
        if len(catalog_secret) < 32:
            raise RuntimeError(
                "RELEASE_CATALOG_DELIVERY_SECRET must be at least 32 characters"
            )
        if catalog_secret == secret:
            raise RuntimeError(
                "RELEASE_CATALOG_DELIVERY_SECRET must be distinct from "
                "RELEASE_DELIVERY_SECRET"
            )

        blog_secret = self.release_blog_delivery_secret.strip()
        if not blog_secret:
            raise RuntimeError(
                "RELEASE_BLOG_DELIVERY_SECRET is required for the release worker"
            )
        if len(blog_secret) < 32:
            raise RuntimeError(
                "RELEASE_BLOG_DELIVERY_SECRET must be at least 32 characters"
            )
        if blog_secret == secret:
            raise RuntimeError(
                "RELEASE_BLOG_DELIVERY_SECRET must be distinct from "
                "RELEASE_DELIVERY_SECRET"
            )
        if blog_secret == catalog_secret:
            raise RuntimeError(
                "RELEASE_BLOG_DELIVERY_SECRET must be distinct from "
                "RELEASE_CATALOG_DELIVERY_SECRET"
            )

        preview = self.preview_delivery_secret.strip()
        if preview and secret == preview:
            raise RuntimeError(
                "RELEASE_DELIVERY_SECRET must be distinct from PREVIEW_DELIVERY_SECRET"
            )
        if preview and catalog_secret == preview:
            raise RuntimeError(
                "RELEASE_CATALOG_DELIVERY_SECRET must be distinct from "
                "PREVIEW_DELIVERY_SECRET"
            )
        if preview and blog_secret == preview:
            raise RuntimeError(
                "RELEASE_BLOG_DELIVERY_SECRET must be distinct from "
                "PREVIEW_DELIVERY_SECRET"
            )

        release_url = urlsplit(self.release_site_origin.strip())
        hostname = (release_url.hostname or "").lower()
        if (
            release_url.scheme != "https"
            or hostname != "worldcashbox.ru"
            or release_url.path not in {"", "/"}
            or release_url.query
            or release_url.fragment
            or release_url.username
            or release_url.password
        ):
            raise RuntimeError(
                "RELEASE_SITE_ORIGIN must be https://worldcashbox.ru "
                "for the release worker"
            )

        min_lease = minimum_release_worker_lease_seconds(
            self.release_delivery_timeout_seconds
        )
        if self.release_worker_lease_seconds < min_lease:
            raise RuntimeError(
                "RELEASE_WORKER_LEASE_SECONDS must be at least "
                f"{min_lease} to cover reconciliation GET plus delivery POST "
                f"(ceil(2 * RELEASE_DELIVERY_TIMEOUT_SECONDS) + 5; "
                f"timeout={self.release_delivery_timeout_seconds})"
            )

    def auth_configured(self) -> bool:
        return bool(
            self.office_jwt_secret.strip()
            and self.office_jwt_issuer.strip()
            and self.office_jwt_audience.strip()
        )

    def database_configured(self) -> bool:
        url = self.database_url.strip().lower()
        return url.startswith("postgresql") and "sqlite" not in url


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    settings.validate_runtime_safety()
    return settings
