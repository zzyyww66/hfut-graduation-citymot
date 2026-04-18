from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import NullPool

from apps.api.settings import get_settings


def _set_sqlite_foreign_keys(dbapi_connection, connection_record) -> None:
    del connection_record
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA synchronous=NORMAL")
    cursor.execute("PRAGMA busy_timeout=30000")
    cursor.close()


def build_engine(database_url: str) -> Engine:
    engine_kwargs: dict[str, object] = {"future": True}
    if database_url.startswith("sqlite"):
        engine_kwargs["connect_args"] = {
            "check_same_thread": False,
            "timeout": 30,
        }
        engine_kwargs["poolclass"] = NullPool
    else:
        # PostgreSQL: pool sized for 14 camera workers + request handlers + reconciler.
        engine_kwargs["pool_size"] = 20
        engine_kwargs["max_overflow"] = 20
        engine_kwargs["pool_pre_ping"] = True
    engine = create_engine(database_url, **engine_kwargs)
    if engine.dialect.name == "sqlite":
        event.listen(engine, "connect", _set_sqlite_foreign_keys)
    return engine


def get_engine() -> Engine:
    return build_engine(get_settings().database_url)


SessionLocal = sessionmaker(bind=get_engine(), autoflush=False, autocommit=False, future=True)


def get_default_engine() -> Engine:
    """Return the process-wide :class:`Engine` currently bound to ``SessionLocal``.

    All runtime components (ingestion workers, recordings service, history
    media helpers) must use this engine instead of building a fresh one, so
    the connection pool is shared and ``pg_stat_activity`` stays within the
    configured limits even with 14 demo cameras running concurrently.
    """

    bound = SessionLocal.kw.get("bind")
    if bound is None:
        raise RuntimeError("SessionLocal is not bound to an engine")
    return bound


def configure_session_local(database_url: str | None = None) -> Engine:
    """Rebind the global session factory to an explicit database URL."""

    engine = build_engine(database_url or get_settings().database_url)
    SessionLocal.configure(bind=engine)
    return engine


__all__ = [
    "SessionLocal",
    "build_engine",
    "configure_session_local",
    "get_default_engine",
    "get_engine",
]
