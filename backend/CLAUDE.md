# Backend — agent notes

This is the FastAPI service for Document Copilot. Read [../CLAUDE.md](../CLAUDE.md) first — universal building rules live there. This file adds backend-specific conventions.

## Stack

- Python 3.12+
- FastAPI + uvicorn
- Pydantic v2 + pydantic-settings
- `httpx` for outbound HTTP
- `pytest` for tests
- Supabase Python client for auth, and for chat data except saving an answer
- SQLAlchemy (async) for searching the filings, and for saving a question with its answer, citations and usage in one transaction (`save_turn` in `app/database/chats.py`), both through `app/database/engine.py`
- SQLAlchemy models + Alembic migrations for database schema changes
- PydanticAI with its Groq integration (`pydantic-ai-slim[groq]`) for the LLM. Run the agent only through `answer_question` in `app/assistant/agent.py`, which applies its limits. Groq refuses any request over 8,000 tokens, so what the model sees is limited in `app/assistant/context.py`, which also makes a refused request smaller and sends it again, and the caps and waiting are in `app/assistant/groq_limits.py`
- `fastembed` for local embeddings. It is CPU-bound and synchronous, so run it in a worker thread in request-path code
- Supabase `pgvector` for semantic search and Postgres full-text search for keyword retrieval. Hybrid search should run vector and full-text queries separately, then fuse ranked results in Python with Reciprocal Rank Fusion. Do not add a reranker to the app: it was [measured and left out](../docs/plans/retrieval.md#the-reranker), and exists only in `evals/evaluate_retrieval.py --rerank`.
- `structlog` for logging
- `uv` for dependency + project management

## Dependency policy

See universal policy in [../CLAUDE.md](../CLAUDE.md). Backend-specific:

- **Prefer stdlib:** `pathlib`, `datetime`, `uuid`, `enum`, `dataclasses`, `asyncio`, `collections`, `itertools`, `json`, `urllib`.
- **Not OK without justification:** `python-dateutil`, `toolz`, `funcy`, `more-itertools`, small JSON/string micro-libs, "ergonomic" wrappers on top of declared SDKs.
- Dev deps (test/lint/build) have a looser bar but still pick widely-used, low-footprint tools (`pytest`, `ruff`, `httpx`).

## Layout

```text
backend/
├── alembic/
│   ├── env.py           # Imports app database metadata for autogenerate
│   └── versions/        # Reviewed migration files
├── alembic.ini
├── app/
│   ├── main.py          # FastAPI entrypoint
│   ├── config.py        # Pydantic settings — single source of truth for env
│   ├── api/             # FastAPI routers (chat, ingest, auth)
│   ├── auth/            # Supabase JWT verification + current user dependency
│   ├── chat/            # turn orchestration, AI SDK message conversion, streaming
│   ├── assistant/       # PydanticAI agent, deps, outputs, instructions (its README.md explains the whole pipeline, with diagrams)
│   ├── retrieval/       # embedding model, pgvector/full-text queries, RRF fusion, source passage lookup
│   ├── grounding/       # citation validation and answer grounding checks, including repeating its calculations, looking up its quotes and repairing three small slips, run on every answer by check_answer in assistant/agent.py (see its README.md)
│   ├── database/        # SQLAlchemy models, Supabase client wrapper, async engine for search and saving answers, chat queries
│   └── prompts/         # prompt/instruction templates if not colocated with assistant
├── ingest/              # one-off ingestion scripts (chunking, embedding, Supabase writes; Markdown conversion and parsing live in ../data/)
├── evals/               # questions with their expected pages, the script that scores the search against them, ask.py to ask the agent one question, chat_without_groq.py to run the app with a stand-in model, and in answers/ the saved results of the brief's 10 questions
├── notebooks/           # for reading results; chunking.ipynb checks the chunks, saved_chunks.ipynb the saved rows, evaluation_questions.ipynb the expected pages, search_scores.ipynb the search's scores and misses, research_pipeline.ipynb one question through search, agent and grounding check, with live Groq calls, brief_questions.ipynb the answers to the brief's 10 questions with a verdict for each
├── tests/
└── pyproject.toml
```

## Code style (backend-specific)

- **Type hints on public functions and module-level things.** Don't annotate every local.
- **Async by default in request-path code.** Don't run blocking I/O on the event loop. Tempfile + small synchronous file reads are OK (they're fast); network calls must be async.
- **Use `async def` for all route handlers** and any I/O service function.
- **Validate at boundaries only.** HTTP input is validated by Pydantic models. External API responses are validated when parsed. Internal callers are trusted.

## Configuration

- `app.config.settings` is the single source of truth. Import settings where needed; never call `os.getenv` in app code, never call `load_dotenv`.
- If a third-party SDK reads `os.environ` directly, add the mirror in `config.py` — don't sprinkle `setdefault` elsewhere.
- Fail fast on startup when required env vars are missing.

## Database migrations

- Alembic is the source of truth for schema changes. Do not change production tables manually in the Supabase dashboard.
- SQLAlchemy models describe normal tables and columns. Alembic autogenerate creates candidate migrations, but every generated migration must be reviewed before applying.
- Supabase/Postgres-specific features belong in explicit migration operations: `create extension vector`, generated `tsvector` columns, HNSW/GIN indexes, RLS enablement, and RLS policies.
- Alembic must use the direct/session database connection, not the Supabase transaction pooler URL.
- Run migrations from `backend/` with `uv run alembic upgrade head`.

## Tests

- **Prefer unit over integration.** Mock at the service boundary.
- Fast suite (`pytest -m "not integration"`) must stay green and hit no network / no DB.
- Integration tests go behind `@pytest.mark.integration` and may require live Supabase credentials.
- `tests/conftest.py` blocks Groq in every test. Use Pydantic AI's `FunctionModel`, or a `GroqModel` with an `httpx.MockTransport`, as in `tests/assistant/test_agent.py`. Try the chat with `evals/chat_without_groq.py`, which never calls Groq. Try live questions with `evals/ask.py`, and ask the user first, because they use up the daily limit.
- Tests live next to what they test (`retrieval/retriever.py` → `tests/retrieval/test_retriever.py`).
- Required test coverage: ingestion logic, retrieval, citation extraction, grounding enforcement.

## Anti-patterns (rejected)

- `os.getenv` / `load_dotenv` in modules.
- Wrapping FastAPI responses in custom envelope classes.
- Over-catching `Exception` just to log and re-raise; let it propagate.
- Shared state through globals instead of FastAPI `app.state` or DI.
- Silent fallbacks that hide real config errors.
- Mocking the LLM in unit tests without also testing the grounding contract — the prompt is the product.
