# Document Copilot: build checklist

**Order: backend first, frontend once answers can be trusted.** The product succeeds or fails on correct, cited answers, so ingestion, retrieval and grounding are proven from the terminal before any UI is built. This moves ingestion and retrieval ahead of the chat UI compared with the sequence in [architecture.md](architecture.md).

Finish each phase's **Done when** check before starting the next.

## Phase 0: Accounts and tools

- [x] Download the sample corpus (25 10-Ks: 5 companies, 2021–2025)
- [ ] Commit the current `CLAUDE.md` rename
- [ ] Install pnpm
- [ ] Create the Supabase project ([guide](guides/supabase-setup.md))
- [ ] Create an OpenAI API key and set a monthly spending limit
- [ ] Copy `backend/.env.example` to `backend/.env` and fill it in
- [ ] Pin the years in `data/download.py`. They are relative to today, so a rerun in 2027 would delete the 2021 filings and fetch 2022–2026

**Done when:** `backend/.env` has real values and `git status` does not list it.

## Phase 1: Backend skeleton

- [ ] Add the `[build-system]` and hatch wheel sections to `pyproject.toml` (the backend guide expects them, but they are missing)
- [ ] Install the dependencies in the [backend guide](guides/backend-setup.md)
- [ ] `app/config.py`: typed settings that fail at startup if a value is missing
- [ ] `app/main.py`: FastAPI app, CORS, structlog, `GET /health`
- [ ] Set up pytest with an `integration` marker, and ruff

**Done when:** `/health` returns 200, and removing a required env var stops the app from starting.

## Phase 2: Database

- [ ] Initialise Alembic and read the database URL from `app.config`
- [ ] Confirm the connection works. Use the `postgresql+psycopg://` scheme. If the direct host fails on an IPv4-only network, use Supabase's *session* pooler (port 5432), not the transaction pooler (port 6543)
- [ ] Models: `source_documents`, `document_chunks`
- [ ] Models: `profiles`, `chat_threads`, `chat_messages`, `message_citations`
- [ ] Migration: `vector` extension, `vector(1536)` column, generated `tsvector` column, HNSW and GIN indexes
- [ ] Migration: enable RLS on **every** table, with policies so users only reach their own chats

**Done when:** `alembic upgrade head` works on the empty database, and the anon key alone cannot read any table.

## Phase 3: Ingestion

Start with one Apple filing. Run all 25 only when that one looks right.

- [ ] Choose an HTML parser and justify it in the commit message
- [ ] Convert filing HTML to Markdown, keeping tables readable (most financial answers live in them)
- [ ] Capture page numbers: filings contain page-break markers, usually with the printed page number just before them
- [ ] Detect sections (Item 1, 1A Risk Factors, 7 MD&A, 8 Financial Statements)
- [ ] Chunk without splitting table rows or crossing pages, so each chunk has one citable page
- [ ] Attach metadata: ticker, company, form, fiscal year, filing date, accession number, page, section, source URL
- [ ] Embed in batches and write to Supabase; rerunning must not create duplicates
- [ ] Unit tests for page extraction, table handling and chunking
- [ ] Ingest all 25 filings

**Done when:** 10 random chunks, including 3 tables, match the original filing's text and page number.

## Phase 4: Retrieval

- [ ] Semantic search (pgvector) with ticker, fiscal year and section filters
- [ ] Full-text search with the same filters
- [ ] Reciprocal Rank Fusion in Python, with unit tests
- [ ] Fetch neighbouring chunks
- [ ] Write an evaluation set: the brief's 10 questions plus about 15 simple lookups, each with its expected filing and page
- [ ] Script that reports how often the expected page appears in the results

**Done when:** at least 90% of the simple lookups have the right page in the top 10. Fix chunking or search here, not later in the prompt.

## Phase 5: Grounded answers

- [ ] Typed outputs: `GroundedAnswer`, `Citation`, `SourcePassage`
- [ ] `instructions.md`: answer only from passages, cite every claim, admit missing evidence, give no stock advice
- [ ] PydanticAI agent with `search_filings`, `read_chunk` and `read_surrounding_chunks`
- [ ] Allow several searches per question, with a cap (the brief's questions span companies and years)
- [ ] Grounding validator: every citation maps to a passage retrieved for this request, otherwise return a controlled failure
- [ ] Check that quoted text and figures appear in the cited passage (a valid citation can still sit beside a wrong number)
- [ ] Unit tests for citation extraction and grounding
- [ ] Add questions that must be refused: outside the corpus, stock picks, "did AI improve margins?"

**Done when:** you have checked all 10 brief questions by hand, with no invented facts and correct refusals.

## Phase 6: Chat API

- [ ] Verify the Supabase JWT and expose `get_current_user`
- [ ] Allow only Driftwood accounts: turn off public sign-up and invite users
- [ ] Endpoints to create, list and read threads (another user's thread returns 403)
- [ ] `POST /chat/stream` in AI SDK format
- [ ] Validate **before** sending answer text; stream progress such as "Searching filings…" meanwhile. Streaming raw model text would show claims that validation may then reject
- [ ] Save messages, citations and token usage after a successful run
- [ ] Return the error codes listed in the architecture doc

**Done when:** `curl` with a real token streams a cited answer and saves it, and without a token gets 401.

## Phase 7: Frontend

- [ ] Scaffold Vite, Tailwind and shadcn ([guide](guides/frontend-setup.md)). The folder is not empty, so choose to **keep** existing files
- [ ] Install the AI SDK UI packages (not in the guide yet) and fill in `frontend/.env`
- [ ] `lib/env.ts`, `lib/supabase.ts`, `lib/http.ts`, `lib/api.ts`
- [ ] Sign-in page, protected routes, sign out
- [ ] Sidebar with past conversations
- [ ] Chat with `useChat` pointed at FastAPI
- [ ] Clickable citations that open the passage with company, filing, date, page and a link to the SEC source
- [ ] Empty, loading, error and "not enough evidence" states

**Done when:** you can sign in, ask a question, verify a citation in one click, refresh, and still see the chat. `pnpm tsc --noEmit` and `pnpm lint` pass.

## Phase 8: Deploy

- [ ] Deploy the backend and frontend services on Railway with their env vars
- [ ] Confirm Railway can reach the database (same IPv4 issue as Phase 2)
- [ ] Set production CORS origins and Supabase redirect URLs
- [ ] Turn email confirmation back on
- [ ] Fill in "Running locally" in the README

**Done when:** a second person can sign in at the live URL, get a cited answer, and cannot see your chats.

## Phase 9: Pilot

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
