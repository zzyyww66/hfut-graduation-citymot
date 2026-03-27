from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import sessionmaker

from apps.api.settings import get_settings


def build_engine(database_url: str) -> Engine:
    return create_engine(database_url, future=True)


def get_engine() -> Engine:
    return build_engine(get_settings().database_url)


SessionLocal = sessionmaker(
    bind=get_engine(),
    autoflush=False,
    autocommit=False,
    future=True,
)


__all__ = ["SessionLocal", "build_engine", "get_engine"]
