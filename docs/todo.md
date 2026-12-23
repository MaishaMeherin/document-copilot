# Document Copilot: build checklist

**Order: follows the tutorial.** The chat is built before ingestion and retrieval, so it gives a placeholder reply until Phase 8, never an uncited model answer.

Finish each phase's **Done when** check before starting the next.

## Current status

**In progress: Phase 5, Ingestion (video 1:34:49).** All 25 filings are converted to Markdown in `data/markdown/` and loaded into `source_documents`. Next: page numbers, sections and chunking, starting from those files. Phases 0 to 4 are complete: you can sign in and chat, and every reply is the placeholder text until Phase 8. Public sign-up is off, and one confirmed user exists for testing sign-in. The Supabase database has all six tables, their indexes and access rules (migration `0002`), and the 25 filings, but no chunks yet. The frontend type check, lint and build pass (lint gives three harmless warnings about shadcn's own files). The test user has three test conversations in the live database.

To resume, check the starting point from `backend/`: `uv sync`, then `uv run pytest -m "not integration"` (60 tests should pass) and `uv run alembic current` (should print `0002 (head)`). Day-to-day commands are in the [backend README](../backend/README.md).

- `backend/.env` is filled in. Groq (including tool calling) and the Supabase connection were both tested with it on 2026-12-23.
- Every new table needs RLS and `REVOKE ALL ... FROM anon, authenticated` in its migration, because Supabase grants those roles everything by default. `0002_restrict_access.py` shows the pattern.
- Signed-in users can only read their own rows. All writes, and all reads of filings and chunks, go through the backend's service role.
- A filing cannot be deleted while a saved answer cites one of its chunks.
- The chat endpoints and stream format are described under Streaming Contract in [architecture.md](architecture.md#streaming-contract).
- `POST /chat/stream` needs `threadId`, but `useChat` sends `id` by default, so set the body with `prepareSendMessagesRequest`. Only the last message is used. Do not offer "regenerate": it would save the question twice.
- The frontend has AI SDK 7 while the backend encodes for version 6 (`AI_SDK_VERSION` in `streaming.py`). Text and error events were tested and work together; test again when Phase 8 adds citation parts.
- `retryAnswer` in `frontend/src/lib/chat.ts` checks whether an answer was already saved before asking again. Keep that check when the real agent arrives.
- `DATABASE_URL` uses Supabase's session pooler (port 5432), which is fine for migrations.
- Tests import `app.config`, so `backend/.env` must exist to run them. A CI job would need placeholder values.
- Groq allows 100 requests/day and 8,000 tokens/minute, so keep live LLM calls out of the fast test suite.
- `data/markdown/` is gitignored. Recreate it from the repo root with `uv run --project backend data/convert_to_markdown.py` (about 30 seconds). Docling is a backend dev dependency. After regenerating it, run `uv run ingest/load_documents.py` from `backend/` to update the database.
- Do not rerun `data/download.py` after 2026: its years are relative to today, and it deletes the existing downloads first.

## Phase 0: Accounts and tools

*Video: 4:32 to 43:42*

- [x] Download the sample corpus (25 10-Ks: 5 companies, 2021–2025)
- [x] Commit the current `CLAUDE.md` rename
- [x] Install pnpm
- [x] Create the Supabase project ([guide](guides/supabase-setup.md))
- [x] Switch the docs and env templates from OpenAI to Groq plus local embeddings
- [x] Create a [Groq API key](https://console.groq.com/keys) and put it in `backend/.env` (limits: 100 requests/day, 8,000 tokens/minute)
- [x] Copy `backend/.env.example` to `backend/.env` and fill it in

**Done when:** `backend/.env` has real values and `git status` does not list it.

## Phase 1: Backend skeleton

*Video: 43:42*

- [x] Create `app/__init__.py` and add the `[build-system]` and hatch wheel sections to `pyproject.toml` (snippet in the [backend guide](guides/backend-setup.md))
- [x] Install the dependencies with the guide's `uv add` commands (tested in a scratch copy on Python 3.12)
- [x] `app/config.py`: typed settings for every variable in `backend/.env.example`, failing at startup if one is missing. `ALLOWED_ORIGINS` is comma-separated, but pydantic-settings expects JSON for list fields, so parse it explicitly
- [x] `app/main.py`: FastAPI app, CORS, structlog, `GET /health`
- [x] Set up pytest with an `integration` marker, and ruff

**Done when:** `/health` returns 200, and removing a required env var stops the app from starting.

## Phase 2: Database

*Video: 43:42*

Table contents are described under Data Model and Schema Management in [architecture.md](architecture.md). Notes for later migrations:

- `DATABASE_URL` points at the live Supabase project; there is no local database. Show each migration to the user before running `alembic upgrade head`.
- In `alembic/env.py`, build the engine directly from `app.config.settings`. Passing the URL through `config.set_main_option` breaks if the password contains `%`, which URL-encoded passwords do.
- `users` references Supabase's `auth.users`, which our models don't define. Write that foreign key by hand in the migration.
- Alembic's own `alembic_version` table is also in the `public` schema, so it needs RLS too.

- [x] Initialise Alembic and read the database URL from `app.config`
- [x] Connect through SQLAlchemy. `.env` has a plain `postgresql://` URL, so convert it to `postgresql+psycopg://` in `app/config.py` to select the installed driver
- [x] Models: `source_documents`, `document_chunks`
- [x] Models: `users`, `chat_threads`, `chat_messages`, `message_citations`
- [x] Migration: `vector` extension, `vector(384)` column, generated `tsvector` column, HNSW and GIN indexes
- [x] Migration: enable RLS on **every** table, with policies so users only reach their own chats

**Done when:** `alembic upgrade head` works on the empty database, and the anon key alone cannot read any table.

## Phase 3: Chat API

*Video: 1:08:15*

- [x] Verify the Supabase JWT and expose `get_current_user`
- [x] Create the user's row in `users` when they create their first thread (threads can't be saved without it)
- [x] Allow only Driftwood accounts: turn off public sign-up and invite users (add them in the Supabase dashboard under Authentication → Users)
- [x] Endpoints to create, list and read threads (another user's thread returns 403)
- [x] `POST /chat/stream` in AI SDK format, with a placeholder reply until Phase 8
- [x] Save messages after a successful run
- [x] Return the error codes listed in the architecture doc

**Done when:** `curl` with a real token streams the placeholder reply and saves it, and without a token gets 401.

## Phase 4: Frontend

*Video: 1:08:15*

- [x] Scaffold Vite, Tailwind and shadcn, plus React Router and the Supabase client ([guide](guides/frontend-setup.md))
- [x] Install the AI SDK UI packages (`ai`, `@ai-sdk/react`) and fill in `frontend/.env`
- [x] `lib/env.ts`, `lib/supabase.ts`, `lib/http.ts`, `lib/api.ts`
- [x] Sign-in page, protected routes, sign out
- [x] Send signed-out visitors to the sign-in page, whatever address they open
- [x] Verify auth end to end:
  - [x] Sign in with a real account, stay signed in after a refresh, and sign out
  - [x] Public sign-up is refused (Supabase reports `disable_signup: true`), so there is no sign-up page. Add users in the Supabase dashboard
  - [x] The token reaches the backend: `GET /chat/threads` works when signed in, and returns 401 with no token or an invalid one
- [x] Sidebar with past conversations
- [x] Chat with `useChat` pointed at FastAPI

**Done when:** you can sign in, send a message, refresh, and still see the chat. `pnpm tsc -b` and `pnpm lint` pass.

## Phase 5: Ingestion

*Video: 1:34:49*

Build chunking on one Apple filing first: `data/markdown/2025/aapl_10-k_2025-10-31_0000320193-25-000079.md`. Run all 25 only when that one looks right. Notes:

- `data/markdown/manifest.json` lists every filing with its ticker, form, dates, accession number, source URL and local path. It is the same as the one in `data/downloads/`, except that `local_path` points to the `.md` file. It has no company name, which `source_documents.company` requires, so supply one for each ticker.
- The manifest has no fiscal year either. For these five companies it is the year of `report_date`.
- The target tables are described in `backend/app/database/models/source_document.py` and `document_chunk.py`. `search_vector` fills itself in; never write to it.
- `document_chunks.page` allows null for pages with no printed number, but citations depend on it, so keep nulls rare.
- What the Markdown looks like:
  - **Tables:** compact (`| - Total net sales | $416,161 | 6% | $391,035 |`), written by `data/filing_tables.py`. This replaces the earlier decision of 2026-12-23 to leave them as Docling exports them. Each leading `- ` on a row label is one level of the filing's indentation. Totals are often indented further than the rows they add up, so a deeper level does not always mean "part of the row above". A heading over several columns is repeated in each. 259 of the 2,709 tables are still over 512 tokens.
  - **Images:** only `<!-- image -->` remains. Alphabet's stock performance charts have no data table, so those figures are not in the Markdown.
  - **Headings:** almost none, because the filings do not use heading tags. Section titles are plain text (`Item 7.`, `ITEM 7.`) or, for Amazon, table rows.
  - **Pages:** page-break markers are gone, but the printed page number stays on its own line. It looks like `Apple Inc. | 2025 Form 10-K | 10` for Apple, `11` for Microsoft, NVIDIA and Amazon, and for Alphabet `2` up to fiscal 2022 and `2.` from 2023.

- [x] Choose an HTML parser and justify it in the commit message (Docling)
- [x] Convert filing HTML to Markdown, with compact tables
  - `data/convert_to_markdown.py` converts all 25. A comparison with the HTML found every table value in the right column and no missing text.
- [x] Load all 25 filings into `source_documents`
  - Loaded with `backend/ingest/load_documents.py` on 2026-12-23. All 25 rows match the Markdown files and the manifest.
- [ ] Capture page numbers from the printed page-number lines, whose format differs by company
- [ ] Detect sections (Item 1, 1A Risk Factors, 7 MD&A, 8 Financial Statements)
- [ ] Chunk without splitting table rows or crossing pages, so each chunk has one citable page
- [ ] Attach metadata: ticker, company, form, fiscal year, filing date, accession number, page, section, source URL
- [ ] Keep chunks under the embedding model's 512-token limit; longer text is silently cut off
- [ ] Embed in batches and write to Supabase; rerunning must not create duplicates
- [ ] Unit tests for page extraction, table handling and chunking
- [ ] Ingest all 25 filings

**Done when:** 10 random chunks, including 3 tables, match the original filing's text and page number.

## Phase 6: Retrieval

*Video: 1:59:52*

- [ ] Semantic search (pgvector) with ticker, fiscal year and section filters
- [ ] Full-text search with the same filters
- [ ] Reciprocal Rank Fusion in Python, with unit tests
- [ ] Fetch neighbouring chunks
- [ ] Write an evaluation set: the brief's 10 questions plus about 15 simple lookups, each with its expected filing and page
- [ ] Script that reports how often the expected page appears in the results

**Done when:** at least 90% of the simple lookups have the right page in the top 10. Fix chunking or search here, not later in the prompt.

## Phase 7: Grounded answers

*Video: 1:59:52*

- [ ] Typed outputs: `GroundedAnswer`, `Citation`, `SourcePassage`
- [ ] `instructions.md`: answer only from passages, cite every claim, admit missing evidence, give no stock advice
- [ ] PydanticAI agent with `search_filings`, `read_chunk` and `read_surrounding_chunks`
- [ ] Keep each run within Groq's tokens-per-minute limit, and show a clear error when it is hit
- [ ] Allow several searches per question, with a cap (the brief's questions span companies and years)
- [ ] Grounding validator: every citation maps to a passage retrieved for this request, otherwise return a controlled failure
- [ ] Check that quoted text and figures appear in the cited passage (a valid citation can still sit beside a wrong number)
- [ ] Unit tests for citation extraction and grounding
- [ ] Add questions that must be refused: outside the corpus, stock picks, "did AI improve margins?"

**Done when:** you have checked all 10 brief questions by hand, with no invented facts and correct refusals.

## Phase 8: Cited answers in the chat

*Video: 2:20:05*

- [ ] Replace the placeholder reply with the agent from Phase 7
- [ ] Validate **before** sending answer text; stream progress such as "Searching filings…" meanwhile. Streaming raw model text would show claims that validation may then reject
- [ ] Save citations and token usage with each answer
- [ ] Clickable citations that open the passage with company, filing, date, page and a link to the SEC source
- [ ] Empty, loading, error and "not enough evidence" states

**Done when:** you can ask a question, verify a citation in one click, refresh, and still see the cited answer.

## Phase 9: Deploy

*Video: 2:50:17 to 3:45:00*

- [ ] Deploy the backend and frontend services on Railway with their env vars
- [ ] Give the backend enough memory for the embedding model (about 425 MB peak in a local test) and include the model in the build
- [ ] Confirm Railway can reach the database (on an IPv4-only network, use the session pooler)
- [ ] Set production CORS origins and Supabase redirect URLs
- [ ] Turn email confirmation back on
- [ ] Fill in "Running locally" in the README

**Done when:** a second person can sign in at the live URL, get a cited answer, and cannot see your chats.

## Phase 10: Pilot

*Video: 3:45:00*

- [ ] Thumbs up/down with an optional comment on each answer
- [ ] Rerun the evaluation set and fix failures
- [ ] Record how long intake takes analysts today, so time saved can be measured
- [ ] Run a one-week pilot with 5 analysts and review every flagged answer

**Done when:** the pilot reports at least 3 hours saved per analyst per week. This is the brief's definition of done.

## Before the firm-wide rollout

The brief asks for 10-Ks **and 10-Qs** for the S&P 500, 2020–2025. The sample covers 5 companies, 10-Ks only, from 2021.

- [ ] Add 10-Qs and fiscal 2020 for the 5 companies
- [ ] Re-check retrieval quality with the larger corpus
- [ ] Estimate storage and embedding cost, then expand company by company
