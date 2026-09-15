from collections.abc import Generator

from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings


class Base(DeclarativeBase):
    pass


def _connect_args() -> dict:
    settings = get_settings()
    # psycopg3 accepts connect_timeout in seconds.
    return {"connect_timeout": max(1, int(settings.database_connect_timeout_seconds))}


def _make_engine():
    settings = get_settings()
    if not settings.database_configured():
        raise RuntimeError(
            "DATABASE_URL must be a PostgreSQL URL; SQLite is not supported"
        )
    return create_engine(
        settings.database_url,
        pool_pre_ping=True,
        future=True,
        connect_args=_connect_args(),
    )


engine = _make_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def check_database() -> bool:
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception:
        return False
