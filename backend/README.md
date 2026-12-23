# Document Copilot backend

FastAPI service. Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/). Run every command from `backend/`.

## Set up

```bash
uv sync
cp .env.example .env   # first time only, then fill in every value
```

The app won't start if a variable is missing or blank.

## Run

```bash
uv run uvicorn app.main:app --reload
```

- Health check: http://localhost:8000/health
- API docs: http://localhost:8000/docs

Press `Ctrl+C` to stop. Restart after changing `.env`; code changes reload automatically.

## Test and lint

```bash
uv run pytest -m "not integration"   # fast tests, no network
uv run ruff check .
uv run ruff format .
```

## Manage dependencies

```bash
uv add <package>
uv add --dev <package>
uv remove <package>
```

Commit `pyproject.toml` and `uv.lock` together. Read the dependency policy in [CLAUDE.md](../CLAUDE.md) before adding a runtime package.

## Add a setting

Add it to `app/config.py`, `.env.example` and your `.env`. A variable in `.env` that `config.py` doesn't define stops the app from starting. Also add it to `ENV` in `tests/test_config.py`.
