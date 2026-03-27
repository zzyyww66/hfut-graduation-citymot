from apps.api.db.base import Base
from apps.api.db.models import SystemInfo
from apps.api.db.session import build_engine


def test_system_info_table_is_registered() -> None:
    assert SystemInfo.__tablename__ == "system_info"
    assert "system_info" in Base.metadata.tables

    table = Base.metadata.tables["system_info"]

    assert list(table.primary_key.columns.keys()) == ["id"]
    assert table.c.id.default is not None
    assert table.c.id.default.arg == 1
    assert table.c.app_name.nullable is False
    assert table.c.app_name.unique is True
    assert table.c.app_name.type.length == 128
    assert table.c.phase_label.nullable is False
    assert table.c.phase_label.type.length == 64
    assert table.c.created_at.nullable is False
    assert table.c.created_at.server_default is not None


def test_build_engine_accepts_sqlite_for_local_smoke() -> None:
    engine = build_engine("sqlite+pysqlite:///:memory:")

    assert engine.url.render_as_string(hide_password=False) == "sqlite+pysqlite:///:memory:"
