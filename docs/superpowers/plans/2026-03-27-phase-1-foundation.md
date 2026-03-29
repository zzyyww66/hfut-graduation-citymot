# Phase 1 Foundation and Repository Restructuring Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the Phase 1 system foundation so this repository can run a minimal center-platform backend and frontend shell, with configuration, migration scaffolding, and local runtime orchestration in place.

**Architecture:** Keep `boxmot/` as the algorithm core and add a parallel `apps/api` and `apps/web` system layer. This phase does not implement tracking orchestration, RBAC, recording, or playback business logic yet; it creates the boundaries, configuration model, database bootstrap, and web shell that later phases will fill in without restructuring again.

**Tech Stack:** Python 3.11, FastAPI, SQLAlchemy, Alembic, PostgreSQL, Redis, React, TypeScript, Vite, pytest, Vitest

---

## System-Wide Invariants

These rules are mandatory for Phase 1 implementation so the work does not drift into local optimization:

- `boxmot/` remains the algorithm package. Do not move tracker code into the new system layer.
- New platform code lives under `apps/` and must depend on `boxmot/`, not the reverse.
- Configuration must be centralized with a `CITYMOT_` env prefix. No ad hoc hard-coded demo video dataset paths in platform boot code.
- All timestamps and persisted time ranges must assume UTC internally, even if UI presentation changes later.
- Phase 1 must not invent a separate demo-only stack. The same backend and frontend shell must serve both later simulated-edge and real-RTSP workflows.
- Database and migration scaffolding must be present in Phase 1, even though most business tables arrive in later phases.
- Frontend routing must already reflect the approved six top-level sections from the spec so later phases fill pages rather than redesign navigation.

## Phase Boundary

This plan intentionally implements only spec Phase 1. It does **not** implement:

- authentication or RBAC behavior
- device CRUD
- stream ingestion
- recording segments
- realtime result ingestion
- playback
- historical analysis
- event rules
- algorithm lab data extraction

Those arrive in later phase plans. This phase only creates the system structure that those phases will inhabit.

## File Structure Map

### Python and backend files

- Modify: `pyproject.toml`
  - add a `system` optional dependency set for FastAPI, SQLAlchemy, Alembic, Redis client, and pydantic settings
  - add `httpx` to the test dependency group for FastAPI API tests
- Modify: `.gitignore`
  - ignore frontend build artifacts, local env files, and `.superpowers/`
- Create: `apps/api/__init__.py`
  - marks the backend app package
- Create: `apps/api/settings.py`
  - central settings model for all future system code
- Create: `apps/api/main.py`
  - FastAPI app factory and router registration
- Create: `apps/api/routes/__init__.py`
  - route package marker
- Create: `apps/api/routes/system.py`
  - system shell endpoints: health and meta
- Create: `apps/api/db/__init__.py`
  - db package marker
- Create: `apps/api/db/base.py`
  - SQLAlchemy base metadata and naming conventions
- Create: `apps/api/db/session.py`
  - engine and session factory helpers
- Create: `apps/api/db/models/__init__.py`
  - model package export
- Create: `apps/api/db/models/system_info.py`
  - one bootstrap table to prove migrations and metadata wiring
- Create: `alembic.ini`
  - Alembic configuration
- Create: `alembic/env.py`
  - migration environment loading app metadata
- Create: `alembic/script.py.mako`
  - revision template
- Create: `alembic/versions/20260327_0001_phase1_bootstrap.py`
  - initial revision creating the bootstrap table
- Create: `.env.system.example`
  - env template for backend and runtime defaults
- Create: `compose.system.yml`
  - local Postgres and Redis services
- Create: `scripts/dev/start_system.sh`
  - bootstrap script for local services and next-step commands

### Frontend files

- Create: `apps/web/package.json`
  - frontend dependencies and scripts
- Create: `apps/web/tsconfig.json`
- Create: `apps/web/tsconfig.node.json`
- Create: `apps/web/vite.config.ts`
- Create: `apps/web/index.html`
- Create: `apps/web/src/main.tsx`
  - browser bootstrap
- Create: `apps/web/src/App.tsx`
  - route host
- Create: `apps/web/src/routes.tsx`
  - six primary routes
- Create: `apps/web/src/layout/AppShell.tsx`
  - shared navigation layout
- Create: `apps/web/src/pages/PlaceholderPage.tsx`
  - reusable phase-1 placeholder page body
- Create: `apps/web/src/lib/api.ts`
  - API base URL helper
- Create: `apps/web/src/styles.css`
  - baseline styles
- Create: `apps/web/src/test/setup.ts`
  - vitest setup
- Create: `apps/web/src/App.test.tsx`
  - basic route-shell test

### Tests and docs

- Create: `tests/system/__init__.py`
- Create: `tests/system/test_settings.py`
- Create: `tests/system/test_api_health.py`
- Create: `tests/system/test_db_bootstrap.py`
- Create: `tests/system/test_runtime_files.py`
- Modify: `README.md`
  - add a short “System Apps” section with Phase 1 startup commands

## Task 1: Backend Settings Scaffold and Dependency Surface

**Files:**
- Modify: `pyproject.toml`
- Modify: `.gitignore`
- Create: `apps/api/__init__.py`
- Create: `apps/api/settings.py`
- Create: `tests/system/__init__.py`
- Create: `tests/system/test_settings.py`

- [ ] **Step 1: Write the failing settings test**

```python
# tests/system/test_settings.py
from pathlib import Path

from apps.api.settings import Settings


def test_settings_defaults(monkeypatch):
    monkeypatch.delenv("CITYMOT_APP_NAME", raising=False)
    monkeypatch.delenv("CITYMOT_API_PREFIX", raising=False)
    monkeypatch.delenv("CITYMOT_DATABASE_URL", raising=False)
    monkeypatch.delenv("CITYMOT_REDIS_URL", raising=False)
    monkeypatch.delenv("CITYMOT_RECORDINGS_ROOT", raising=False)
    monkeypatch.delenv("CITYMOT_UI_ORIGIN", raising=False)

    settings = Settings()

    assert settings.app_name == "City MOT Platform"
    assert settings.api_prefix == "/api/v1"
    assert settings.database_url.startswith("postgresql+psycopg://")
    assert settings.redis_url == "redis://localhost:6379/0"
    assert settings.recordings_root == Path("runtime/recordings")
    assert settings.ui_origin == "http://localhost:5173"
    assert settings.timezone == "UTC"
```

- [ ] **Step 2: Run the test to verify it fails**

Run:

```bash
uv run pytest tests/system/test_settings.py -v
```

Expected:

- FAIL with `ModuleNotFoundError: No module named 'apps'` or `No module named 'apps.api.settings'`

- [ ] **Step 3: Write the minimal implementation**

```toml
# pyproject.toml
[project.optional-dependencies]
system = [
  "fastapi>=0.115.12",
  "uvicorn[standard]>=0.34.0",
  "sqlalchemy>=2.0.46",
  "alembic>=1.14.1",
  "psycopg[binary]>=3.2.6",
  "pydantic-settings>=2.7.1",
  "redis>=5.2.1",
]
```

```toml
# pyproject.toml
[dependency-groups]
test = [
  "pytest>=8.0.2,<9.0.0",
  "pytest-cov>=6.0.0,<7.0.0",
  "httpx>=0.28.1",
]
```

```gitignore
# .gitignore
.superpowers/
apps/web/node_modules/
apps/web/dist/
.env
.env.*
runtime/
```

```python
# apps/api/__init__.py
"""City MOT backend application package."""
```

```python
# apps/api/settings.py
from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="CITYMOT_",
        env_file=".env",
        extra="ignore",
    )

    app_name: str = "City MOT Platform"
    api_prefix: str = "/api/v1"
    database_url: str = "postgresql+psycopg://citymot:citymot@localhost:5432/citymot"
    redis_url: str = "redis://localhost:6379/0"
    recordings_root: Path = Field(default_factory=lambda: Path("runtime/recordings"))
    ui_origin: str = "http://localhost:5173"
    timezone: str = "UTC"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
```

```python
# tests/system/__init__.py
"""System-layer tests for the City MOT platform."""
```

- [ ] **Step 4: Run the test to verify it passes**

Run:

```bash
uv sync --all-extras --all-groups
uv run pytest tests/system/test_settings.py -v
```

Expected:

- PASS with `1 passed`

- [ ] **Step 5: Commit**

```bash
git add pyproject.toml .gitignore apps/api/__init__.py apps/api/settings.py tests/system/__init__.py tests/system/test_settings.py
git commit -m "feat: add citymot settings scaffold"
```

## Task 2: FastAPI App Shell and System Endpoints

**Files:**
- Create: `apps/api/main.py`
- Create: `apps/api/routes/__init__.py`
- Create: `apps/api/routes/system.py`
- Create: `tests/system/test_api_health.py`

- [ ] **Step 1: Write the failing API shell test**

```python
# tests/system/test_api_health.py
from fastapi.testclient import TestClient

from apps.api.main import create_app


def test_health_endpoint_returns_system_status():
    client = TestClient(create_app())

    response = client.get("/api/v1/healthz")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "service": "citymot-api",
        "app_name": "City MOT Platform",
    }


def test_meta_endpoint_returns_phase_one_navigation():
    client = TestClient(create_app())

    response = client.get("/api/v1/meta")

    assert response.status_code == 200
    assert response.json()["sections"] == [
        "overview",
        "realtime",
        "history",
        "algorithm-lab",
        "devices",
        "system",
    ]
```

- [ ] **Step 2: Run the test to verify it fails**

Run:

```bash
uv run pytest tests/system/test_api_health.py -v
```

Expected:

- FAIL with `ModuleNotFoundError` for `apps.api.main`

- [ ] **Step 3: Write the minimal implementation**

```python
# apps/api/routes/__init__.py
"""Route registration for the City MOT backend."""
```

```python
# apps/api/routes/system.py
from fastapi import APIRouter

from apps.api.settings import get_settings

router = APIRouter(tags=["system"])


@router.get("/healthz")
def healthz() -> dict[str, str]:
    settings = get_settings()
    return {
        "status": "ok",
        "service": "citymot-api",
        "app_name": settings.app_name,
    }


@router.get("/meta")
def meta() -> dict[str, object]:
    settings = get_settings()
    return {
        "app_name": settings.app_name,
        "api_prefix": settings.api_prefix,
        "phase": "phase-1-foundation",
        "sections": [
            "overview",
            "realtime",
            "history",
            "algorithm-lab",
            "devices",
            "system",
        ],
    }
```

```python
# apps/api/main.py
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from apps.api.routes.system import router as system_router
from apps.api.settings import get_settings


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title=settings.app_name)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[settings.ui_origin],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(system_router, prefix=settings.api_prefix)
    return app


app = create_app()
```

- [ ] **Step 4: Run the test to verify it passes**

Run:

```bash
uv run pytest tests/system/test_api_health.py -v
```

Expected:

- PASS with `2 passed`

- [ ] **Step 5: Commit**

```bash
git add apps/api/main.py apps/api/routes/__init__.py apps/api/routes/system.py tests/system/test_api_health.py
git commit -m "feat: add citymot api shell"
```

## Task 3: Database Scaffold and Alembic Bootstrap

**Files:**
- Create: `apps/api/db/__init__.py`
- Create: `apps/api/db/base.py`
- Create: `apps/api/db/session.py`
- Create: `apps/api/db/models/__init__.py`
- Create: `apps/api/db/models/system_info.py`
- Create: `alembic.ini`
- Create: `alembic/env.py`
- Create: `alembic/script.py.mako`
- Create: `alembic/versions/20260327_0001_phase1_bootstrap.py`
- Create: `tests/system/test_db_bootstrap.py`

- [ ] **Step 1: Write the failing database bootstrap test**

```python
# tests/system/test_db_bootstrap.py
from apps.api.db.base import Base
from apps.api.db.models.system_info import SystemInfo
from apps.api.db.session import build_engine


def test_system_info_table_is_registered():
    assert SystemInfo.__table__.name == "system_info"
    assert "system_info" in Base.metadata.tables


def test_build_engine_accepts_sqlite_for_local_smoke():
    engine = build_engine("sqlite+pysqlite:///:memory:")
    assert str(engine.url).startswith("sqlite+pysqlite")
```

- [ ] **Step 2: Run the test to verify it fails**

Run:

```bash
uv run pytest tests/system/test_db_bootstrap.py -v
```

Expected:

- FAIL with `ModuleNotFoundError` for `apps.api.db`

- [ ] **Step 3: Write the minimal implementation**

```python
# apps/api/db/__init__.py
"""Database helpers for the City MOT backend."""
```

```python
# apps/api/db/base.py
from sqlalchemy import MetaData
from sqlalchemy.orm import DeclarativeBase


NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)
```

```python
# apps/api/db/session.py
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker

from apps.api.settings import get_settings


def build_engine(database_url: str) -> Engine:
    return create_engine(database_url, future=True)


def get_engine() -> Engine:
    return build_engine(get_settings().database_url)


SessionLocal = sessionmaker(bind=get_engine(), autoflush=False, autocommit=False, future=True)
```

```python
# apps/api/db/models/system_info.py
from datetime import datetime

from sqlalchemy import DateTime, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from apps.api.db.base import Base


class SystemInfo(Base):
    __tablename__ = "system_info"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    app_name: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    phase_label: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
```

```python
# apps/api/db/models/__init__.py
from apps.api.db.models.system_info import SystemInfo

__all__ = ["SystemInfo"]
```

```ini
# alembic.ini
[alembic]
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
```

```python
# alembic/env.py
from __future__ import annotations

from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from apps.api.db.base import Base
from apps.api.db.models import SystemInfo  # noqa: F401
from apps.api.settings import get_settings

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

config.set_main_option("sqlalchemy.url", get_settings().database_url)
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        target_metadata=target_metadata,
        literal_binds=True,
        compare_type=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
```

```python
# alembic/script.py.mako
"""${message}"""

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
```

```python
# alembic/versions/20260327_0001_phase1_bootstrap.py
"""phase1 bootstrap"""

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
```

- [ ] **Step 4: Run the test and migration smoke checks**

Run:

```bash
uv run pytest tests/system/test_db_bootstrap.py -v
CITYMOT_DATABASE_URL=sqlite+pysqlite:///runtime/phase1.db uv run alembic upgrade head
```

Expected:

- pytest PASS with `2 passed`
- Alembic prints upgrade output ending at revision `20260327_0001`

- [ ] **Step 5: Commit**

```bash
git add apps/api/db/__init__.py apps/api/db/base.py apps/api/db/session.py apps/api/db/models/__init__.py apps/api/db/models/system_info.py alembic.ini alembic/env.py alembic/script.py.mako alembic/versions/20260327_0001_phase1_bootstrap.py tests/system/test_db_bootstrap.py
git commit -m "feat: add citymot database bootstrap"
```

## Task 4: React Frontend Shell With Approved Top-Level Navigation

**Files:**
- Create: `apps/web/package.json`
- Create: `apps/web/tsconfig.json`
- Create: `apps/web/tsconfig.node.json`
- Create: `apps/web/vite.config.ts`
- Create: `apps/web/index.html`
- Create: `apps/web/src/main.tsx`
- Create: `apps/web/src/App.tsx`
- Create: `apps/web/src/routes.tsx`
- Create: `apps/web/src/layout/AppShell.tsx`
- Create: `apps/web/src/pages/PlaceholderPage.tsx`
- Create: `apps/web/src/lib/api.ts`
- Create: `apps/web/src/styles.css`
- Create: `apps/web/src/test/setup.ts`
- Create: `apps/web/src/App.test.tsx`

- [ ] **Step 1: Write the failing frontend shell test**

```tsx
// apps/web/src/App.test.tsx
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

import App from "./App";

test("renders the six approved top-level sections", () => {
  render(
    <MemoryRouter>
      <App />
    </MemoryRouter>,
  );

  expect(screen.getByText("Overview")).toBeInTheDocument();
  expect(screen.getByText("Realtime Monitoring")).toBeInTheDocument();
  expect(screen.getByText("Historical Analysis")).toBeInTheDocument();
  expect(screen.getByText("Algorithm Lab")).toBeInTheDocument();
  expect(screen.getByText("Device & Rule Management")).toBeInTheDocument();
  expect(screen.getByText("System Management")).toBeInTheDocument();
});
```

- [ ] **Step 2: Run the test to verify it fails**

Run:

```bash
npm --prefix apps/web test -- --run
```

Expected:

- FAIL because `apps/web/package.json` and source files do not exist yet

- [ ] **Step 3: Write the minimal implementation**

```json
// apps/web/package.json
{
  "name": "citymot-web",
  "private": true,
  "version": "0.1.0",
  "type": "module",
  "scripts": {
    "dev": "vite",
    "build": "tsc && vite build",
    "test": "vitest --run"
  },
  "dependencies": {
    "react": "^18.3.1",
    "react-dom": "^18.3.1",
    "react-router-dom": "^6.30.1"
  },
  "devDependencies": {
    "@testing-library/jest-dom": "^6.6.3",
    "@testing-library/react": "^16.3.0",
    "@types/react": "^18.3.18",
    "@types/react-dom": "^18.3.5",
    "@vitejs/plugin-react": "^4.4.1",
    "jsdom": "^25.0.1",
    "typescript": "^5.7.3",
    "vite": "^6.2.6",
    "vitest": "^3.0.8"
  }
}
```

```json
// apps/web/tsconfig.json
{
  "compilerOptions": {
    "target": "ES2020",
    "useDefineForClassFields": true,
    "lib": ["DOM", "DOM.Iterable", "ES2020"],
    "allowJs": false,
    "skipLibCheck": true,
    "esModuleInterop": true,
    "allowSyntheticDefaultImports": true,
    "strict": true,
    "forceConsistentCasingInFileNames": true,
    "module": "ESNext",
    "moduleResolution": "Node",
    "resolveJsonModule": true,
    "isolatedModules": true,
    "noEmit": true,
    "jsx": "react-jsx"
  },
  "include": ["src"],
  "references": [{ "path": "./tsconfig.node.json" }]
}
```

```json
// apps/web/tsconfig.node.json
{
  "compilerOptions": {
    "composite": true,
    "module": "ESNext",
    "moduleResolution": "Node",
    "allowSyntheticDefaultImports": true
  },
  "include": ["vite.config.ts"]
}
```

```ts
// apps/web/vite.config.ts
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  test: {
    environment: "jsdom",
    setupFiles: "./src/test/setup.ts",
  },
});
```

```html
<!-- apps/web/index.html -->
<!doctype html>
<html lang="en">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>City MOT Platform</title>
  </head>
  <body>
    <div id="root"></div>
    <script type="module" src="/src/main.tsx"></script>
  </body>
</html>
```

```ts
// apps/web/src/lib/api.ts
export const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000/api/v1";
```

```tsx
// apps/web/src/pages/PlaceholderPage.tsx
type PlaceholderPageProps = {
  title: string;
  description: string;
};

export function PlaceholderPage({ title, description }: PlaceholderPageProps) {
  return (
    <section className="page">
      <h1>{title}</h1>
      <p>{description}</p>
    </section>
  );
}
```

```tsx
// apps/web/src/layout/AppShell.tsx
import { NavLink, Outlet } from "react-router-dom";

const NAV_ITEMS = [
  { to: "/", label: "Overview" },
  { to: "/realtime", label: "Realtime Monitoring" },
  { to: "/history", label: "Historical Analysis" },
  { to: "/algorithm-lab", label: "Algorithm Lab" },
  { to: "/devices", label: "Device & Rule Management" },
  { to: "/system", label: "System Management" },
];

export function AppShell() {
  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand">City MOT Platform</div>
        <nav>
          {NAV_ITEMS.map((item) => (
            <NavLink key={item.to} to={item.to} className="nav-link">
              {item.label}
            </NavLink>
          ))}
        </nav>
      </aside>
      <main className="content">
        <Outlet />
      </main>
    </div>
  );
}
```

```tsx
// apps/web/src/routes.tsx
import { Route, Routes } from "react-router-dom";

import { AppShell } from "./layout/AppShell";
import { PlaceholderPage } from "./pages/PlaceholderPage";

export function AppRoutes() {
  return (
    <Routes>
      <Route element={<AppShell />}>
        <Route index element={<PlaceholderPage title="Overview" description="Phase 1 platform shell." />} />
        <Route path="/realtime" element={<PlaceholderPage title="Realtime Monitoring" description="Reserved for Phase 6." />} />
        <Route path="/history" element={<PlaceholderPage title="Historical Analysis" description="Reserved for Phases 7 and 8." />} />
        <Route path="/algorithm-lab" element={<PlaceholderPage title="Algorithm Lab" description="Reserved for Phase 10." />} />
        <Route path="/devices" element={<PlaceholderPage title="Device & Rule Management" description="Reserved for Phases 3 and 9." />} />
        <Route path="/system" element={<PlaceholderPage title="System Management" description="Reserved for Phase 2 and later administration tasks." />} />
      </Route>
    </Routes>
  );
}
```

```tsx
// apps/web/src/App.tsx
import { AppRoutes } from "./routes";

export default function App() {
  return <AppRoutes />;
}
```

```tsx
// apps/web/src/main.tsx
import React from "react";
import ReactDOM from "react-dom/client";
import { BrowserRouter } from "react-router-dom";

import App from "./App";
import "./styles.css";

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <BrowserRouter>
      <App />
    </BrowserRouter>
  </React.StrictMode>,
);
```

```ts
// apps/web/src/test/setup.ts
import "@testing-library/jest-dom/vitest";
```

```css
/* apps/web/src/styles.css */
:root {
  color-scheme: light;
  --bg: #f2f5f7;
  --panel: #ffffff;
  --line: #d6dde3;
  --text: #17212b;
  --muted: #5e6b77;
  --accent: #0d6b5f;
}

body {
  margin: 0;
  font-family: "IBM Plex Sans", "Segoe UI", sans-serif;
  background: linear-gradient(180deg, #f4f7f8 0%, #e9eff2 100%);
  color: var(--text);
}

#root {
  min-height: 100vh;
}

.shell {
  display: grid;
  grid-template-columns: 260px 1fr;
  min-height: 100vh;
}

.sidebar {
  border-right: 1px solid var(--line);
  padding: 24px;
  background: rgba(255, 255, 255, 0.84);
  backdrop-filter: blur(10px);
}

.brand {
  font-size: 22px;
  font-weight: 700;
  margin-bottom: 24px;
}

.nav-link {
  display: block;
  padding: 10px 12px;
  margin-bottom: 8px;
  border-radius: 10px;
  color: var(--text);
  text-decoration: none;
  background: transparent;
}

.nav-link.active {
  background: #dcefe9;
  color: #094d44;
}

.content {
  padding: 32px;
}

.page {
  background: var(--panel);
  border: 1px solid var(--line);
  border-radius: 18px;
  padding: 24px;
  box-shadow: 0 12px 30px rgba(23, 33, 43, 0.06);
}
```

- [ ] **Step 4: Run frontend test and build verification**

Run:

```bash
npm --prefix apps/web install
npm --prefix apps/web run test -- --run
npm --prefix apps/web run build
```

Expected:

- test PASS with `1 passed`
- build completes and writes `apps/web/dist`

- [ ] **Step 5: Commit**

```bash
git add apps/web/package.json apps/web/tsconfig.json apps/web/tsconfig.node.json apps/web/vite.config.ts apps/web/index.html apps/web/src/main.tsx apps/web/src/App.tsx apps/web/src/routes.tsx apps/web/src/layout/AppShell.tsx apps/web/src/pages/PlaceholderPage.tsx apps/web/src/lib/api.ts apps/web/src/styles.css apps/web/src/test/setup.ts apps/web/src/App.test.tsx
git commit -m "feat: scaffold citymot web shell"
```

## Task 5: Local Runtime Orchestration and Developer Bootstrap

**Files:**
- Create: `.env.system.example`
- Create: `compose.system.yml`
- Create: `scripts/dev/start_system.sh`
- Create: `tests/system/test_runtime_files.py`
- Modify: `README.md`

- [ ] **Step 1: Write the failing runtime-files test**

```python
# tests/system/test_runtime_files.py
from pathlib import Path

import yaml


def test_runtime_manifest_declares_postgres_and_redis():
    compose_data = yaml.safe_load(Path("compose.system.yml").read_text(encoding="utf-8"))

    assert {"postgres", "redis"} <= set(compose_data["services"].keys())


def test_env_template_declares_required_system_variables():
    text = Path(".env.system.example").read_text(encoding="utf-8")

    for key in (
        "CITYMOT_DATABASE_URL",
        "CITYMOT_REDIS_URL",
        "CITYMOT_UI_ORIGIN",
        "CITYMOT_RECORDINGS_ROOT",
    ):
        assert key in text
```

- [ ] **Step 2: Run the test to verify it fails**

Run:

```bash
uv run pytest tests/system/test_runtime_files.py -v
```

Expected:

- FAIL with missing file errors for `compose.system.yml` or `.env.system.example`

- [ ] **Step 3: Write the minimal implementation**

```dotenv
# .env.system.example
CITYMOT_APP_NAME=City MOT Platform
CITYMOT_API_PREFIX=/api/v1
CITYMOT_DATABASE_URL=postgresql+psycopg://citymot:citymot@localhost:5432/citymot
CITYMOT_REDIS_URL=redis://localhost:6379/0
CITYMOT_RECORDINGS_ROOT=runtime/recordings
CITYMOT_UI_ORIGIN=http://localhost:5173
CITYMOT_TIMEZONE=UTC
```

```yaml
# compose.system.yml
services:
  postgres:
    image: postgres:16
    environment:
      POSTGRES_DB: citymot
      POSTGRES_USER: citymot
      POSTGRES_PASSWORD: citymot
    ports:
      - "5432:5432"
    volumes:
      - citymot-postgres:/var/lib/postgresql/data

  redis:
    image: redis:7
    ports:
      - "6379:6379"
    volumes:
      - citymot-redis:/data

volumes:
  citymot-postgres:
  citymot-redis:
```

```bash
# scripts/dev/start_system.sh
#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT_DIR"

mkdir -p runtime/recordings

echo "Starting PostgreSQL and Redis..."
docker compose -f compose.system.yml up -d postgres redis

echo
echo "Next commands:"
echo "  cp .env.system.example .env"
echo "  uv sync --all-extras --all-groups"
echo "  CITYMOT_DATABASE_URL=postgresql+psycopg://citymot:citymot@localhost:5432/citymot uv run alembic upgrade head"
echo "  uv run uvicorn apps.api.main:app --reload --host 0.0.0.0 --port 8000"
echo "  npm --prefix apps/web install"
echo "  npm --prefix apps/web run dev -- --host 0.0.0.0 --port 5173"
```

````md
<!-- README.md -->
## System Apps

Phase 1 adds a minimal center-platform shell beside the existing BoxMOT algorithm code.

```bash
cp .env.system.example .env
./scripts/dev/start_system.sh
uv run uvicorn apps.api.main:app --reload --host 0.0.0.0 --port 8000
npm --prefix apps/web install
npm --prefix apps/web run dev -- --host 0.0.0.0 --port 5173
```

Backend health check:

```bash
curl http://localhost:8000/api/v1/healthz
```
````

- [ ] **Step 4: Run runtime verification**

Run:

```bash
chmod +x scripts/dev/start_system.sh
uv run pytest tests/system/test_runtime_files.py -v
docker compose -f compose.system.yml config
```

Expected:

- pytest PASS with `2 passed`
- Docker compose prints a valid normalized configuration containing `postgres` and `redis`

- [ ] **Step 5: Commit**

```bash
git add .env.system.example compose.system.yml scripts/dev/start_system.sh tests/system/test_runtime_files.py README.md
git commit -m "feat: add citymot local runtime bootstrap"
```

## Phase 1 Final Verification

- [ ] Run backend system tests

```bash
uv run pytest tests/system -v
```

Expected:

- PASS with all system-layer tests green

- [ ] Run backend app smoke

```bash
uv run python -c "from apps.api.main import create_app; app = create_app(); print(app.title)"
```

Expected:

- prints `City MOT Platform`

- [ ] Run frontend build smoke

```bash
npm --prefix apps/web run build
```

Expected:

- build succeeds without route or type errors

- [ ] Run migration smoke

```bash
CITYMOT_DATABASE_URL=sqlite+pysqlite:///runtime/phase1.db uv run alembic upgrade head
```

Expected:

- Alembic upgrades to `20260327_0001`

- [ ] Create the final Phase 1 completion commit

```bash
git add pyproject.toml .gitignore apps/api apps/web alembic alembic.ini .env.system.example compose.system.yml scripts/dev/start_system.sh tests/system README.md
git commit -m "feat: deliver phase 1 citymot platform foundation"
```

## Handoff Notes for Phase 2

When Phase 1 is complete, the next phase plan must assume:

- `apps/api` and `apps/web` are now the system-layer homes
- environment loading is centralized in `apps/api/settings.py`
- migrations already exist and must be extended, not replaced
- frontend navigation already encodes the approved six-section information architecture
- no Phase 2 task is allowed to bypass these boundaries by moving business logic into ad hoc scripts
