from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import sessionmaker

from apps.api.settings import get_settings


def _set_sqlite_foreign_keys(dbapi_connection, connection_record) -> None:
    del connection_record
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


def build_engine(database_url: str) -> Engine:
    engine = create_engine(database_url, future=True)
    if engine.dialect.name == "sqlite":
        event.listen(engine, "connect", _set_sqlite_foreign_keys)
    return engine


def get_engine() -> Engine:
    return build_engine(get_settings().database_url)


SessionLocal = sessionmaker(bind=get_engine(), autoflush=False, autocommit=False, future=True)


def configure_session_local(database_url: str | None = None) -> Engine:
    """Rebind the global session factory to an explicit database URL."""

    engine = build_engine(database_url or get_settings().database_url)
    SessionLocal.configure(bind=engine)
    return engine


__all__ = ["SessionLocal", "build_engine", "configure_session_local", "get_engine"]
