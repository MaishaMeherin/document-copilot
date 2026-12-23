# Backend setup

This project uses a separate Python + FastAPI backend because the server is responsible for AI and document-processing work, not just basic web CRUD. Python gives us the strongest ecosystem for ingestion, chunking, embeddings, retrieval, evaluation, and LLM workflows. Keeping this logic behind a dedicated API also keeps the frontend focused on the user experience while the backend owns data access, orchestration, and grounding.

## Init (from empty `backend/`)

**Already done in this repo.** Run `uv sync` instead; repeating these steps would duplicate sections in `pyproject.toml`. They are kept as a record of the setup.

Create an empty `app/__init__.py`, then add this to `pyproject.toml` so `app` installs as a package:

```toml
[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
packages = ["app"]
```

Then install the dependencies:

```bash
cd backend
uv add fastapi uvicorn pydantic pydantic-settings httpx structlog supabase "pydantic-ai-slim[groq]" fastembed "sqlalchemy[asyncio]" alembic "psycopg[binary]" pgvector
uv add --dev pytest ruff ipykernel
```

## Database migrations

Alembic owns database schema changes for this project. SQLAlchemy models describe the app tables, and Alembic migrations apply those changes to Supabase Postgres.

**Alembic is already set up in this repo.** Day-to-day steps are in the [backend README](../../backend/README.md#change-the-database).

It was initialised once from `backend/` with:

```bash
uv run alembic init alembic
```

`alembic/env.py` imports the app's SQLAlchemy metadata and reads the database URL from `app.config.settings`. Use the direct/session Supabase database connection, not the transaction pooler URL, for migrations.

Create a migration after changing SQLAlchemy models:

```bash
uv run alembic revision --autogenerate -m "add document tables"
```

Always review the generated migration. Add explicit operations for Supabase/Postgres features that autogenerate cannot reliably infer:

- `create extension if not exists vector`
- `vector(384)` columns
- generated `tsvector` columns
- HNSW and GIN indexes
- RLS enablement and policies
- `REVOKE ALL ... FROM anon, authenticated` on every new table, because Supabase grants those roles everything by default

Apply migrations:

```bash
uv run alembic upgrade head
```

## Run

```bash
cd backend
uv sync
uv run alembic upgrade head
uv run uvicorn app.main:app --reload
```

## Imports (`from app...`)

`backend/app` is installed as an editable package by `uv sync`, so `from app...` imports work from uvicorn, direct Python execution, tests, and Jupyter kernels that use the backend venv.

The `[build-system]` and `[tool.hatch.build.targets.wheel]` sections in `backend/pyproject.toml` tell uv how to install the local `app/` package. Without that package install, imports depend on the current working directory or a manually configured `PYTHONPATH`, which is fragile in notebooks and IDE run buttons.

Preferred API server command:

```bash
cd backend
uv run uvicorn app.main:app --reload
```

Direct file execution also works:

```bash
cd backend
uv run python app/main.py
```

For Jupyter, install and select the backend kernel:

```bash
cd backend
uv run python -m ipykernel install --user --name document-copilot-backend --display-name "Document Copilot Backend"
```

Then notebooks can import backend modules:

```python
from app.config import settings
```

## Sample SEC data

From the repo root (stdlib-only script, no backend env needed):

```bash
uv run data/download.py
```
