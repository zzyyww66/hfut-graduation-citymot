from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import sessionmaker

from apps.api.settings import get_settings


def build_engine(database_url: str) -> Engine:
    return create_engine(database_url, future=True)


def get_engine() -> Engine:
    return build_engine(get_settings().database_url)


SessionLocal = sessionmaker(bind=get_engine(), autoflush=False, autocommit=False, future=True)


def configure_session_local(database_url: str | None = None) -> Engine:
    """Rebind the global session factory to an explicit database URL."""

    engine = build_engine(database_url or get_settings().database_url)
    SessionLocal.configure(bind=engine)
    return engine


__all__ = ["SessionLocal", "build_engine", "configure_session_local", "get_engine"]
