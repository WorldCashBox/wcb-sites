from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(ROOT_DIR / ".env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "development"
    database_url: str = "postgresql+psycopg://sites:sites@localhost:5434/wcb_sites"
    database_connect_timeout_seconds: int = 3

    office_jwt_secret: str = ""
    office_jwt_issuer: str = ""
    office_jwt_audience: str = "sites"
    office_access_cookie: str = "wcb_access"
    office_url: str = "https://office.worldcashbox.ru"

    cors_origins: str = "http://localhost:3010"
    sites_web_origin: str = "http://localhost:3010"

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
