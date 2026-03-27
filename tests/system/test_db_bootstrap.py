from pathlib import Path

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


def test_alembic_ini_matches_phase1_plan() -> None:
    assert Path("alembic.ini").read_text(encoding="utf-8") == """[alembic]
script_location = alembic
sqlalchemy.url = postgresql+psycopg://citymot:citymot@localhost:5432/citymot

[loggers]
keys = root,sqlalchemy,alembic

[handlers]
keys = console

[formatters]
keys = generic

[logger_root]
level = WARN
handlers = console

[logger_sqlalchemy]
level = WARN
handlers =
qualname = sqlalchemy.engine

[logger_alembic]
level = INFO
handlers = console
qualname = alembic

[handler_console]
class = StreamHandler
args = (sys.stderr,)
level = NOTSET
formatter = generic

[formatter_generic]
format = %(levelname)-5.5s [%(name)s] %(message)s
"""


def test_alembic_script_template_matches_phase1_plan() -> None:
    assert Path("alembic/script.py.mako").read_text(encoding="utf-8") == '''"""${message}"""

revision = ${repr(up_revision)}
down_revision = ${repr(down_revision)}
branch_labels = ${repr(branch_labels)}
depends_on = ${repr(depends_on)}

from alembic import op
import sqlalchemy as sa


def upgrade() -> None:
    ${upgrades if upgrades else "pass"}


def downgrade() -> None:
    ${downgrades if downgrades else "pass"}
'''


def test_phase1_bootstrap_migration_matches_phase1_plan() -> None:
    assert (
        Path("alembic/versions/20260327_0001_phase1_bootstrap.py").read_text(encoding="utf-8")
        == '''"""phase1 bootstrap"""

from alembic import op
import sqlalchemy as sa

revision = "20260327_0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "system_info",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("app_name", sa.String(length=128), nullable=False, unique=True),
        sa.Column("phase_label", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("system_info")
'''
    )
