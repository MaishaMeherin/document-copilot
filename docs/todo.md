# Document Copilot: build checklist

**Order: follows the tutorial.** The chat is built before ingestion and retrieval, so it gives a placeholder reply until Phase 8, never an uncited model answer.

Finish each phase's **Done when** check before starting the next.

## Current status

**In progress: the [Grounding part of Phase 7](#grounding).** The user decided on 2026-12-24 to stay on Groq's free plan and build in waiting. Waiting and several searches per question are done, and work with Groq.

**Next: avoid corrections that do not fit in a request to Groq,** and then go on with [step 3 of the grounding plan](plans/grounding.md#step-3-try-it-with-groq-with-the-users-permission), which asks Groq live questions. **Ask the user before sending any of those.**

1. Run the four checks under [To resume](#to-resume).
2. Read [what to build to finish this phase](plans/grounding.md#what-to-build-to-finish-this-phase): the program repairs small slips, and three small changes make corrections fit. It is recommended, so confirm it with the user. Then build it, without Groq calls.
3. Ask the 10 brief questions and one outside the filings with `evals/ask.py`. Only the Amazon question (number 2) was tried so far. Groq's daily limits may spread this over two days.
4. Check every figure and claim against the filings, put the results in a notebook, and go through them with the user. Then Phase 7 is done, and Phase 8 can start.

Where the grounding work stands:

- **Steps 1 and 2 are done** (2026-12-24): the check (`backend/app/grounding/validator.py`) runs on every answer (`check_answer` in `backend/app/assistant/agent.py`). The model may correct a failed answer once. If that fails too, the user gets an `AssistantError` and no answer.
- **Step 3 has started:** the Amazon question was asked twice. The first answer passed in 2 requests, but two of its 15 margins were 0.1 points too high, which the check could not see then. The second time, the new check found a wrong margin, but Groq refused the correction as too large (about 9,100 tokens), so there was no answer.
- **Calculations are now repeated** (2026-12-24, `backend/app/grounding/calculations.py`): the model gives a line for each, such as `24,631 / 90,757 = 27.1% [P5]`. The check finds both wrong margins, and tells the model the right values. The real model gave its 12 calculations in the right form.
- **Two rules that refused correct answers were changed** (2026-12-24, approved by the user): "(calculated)" may come later in the same sentence, if a calculation gives exactly that figure, and the usual expense rows may be used without their brackets. Both Apple questions that got no answer before now get a right one, each after one correction ([details](plans/grounding.md#the-two-rule-changes)). A right figure without any mark is still sent back once.
- **Seen to work with Groq since 2026-12-24:** `answered` set to false, for a question about buying a stock, and the request for a correction. Two corrected answers have passed. The log line `answer_failed_check` has the rejected answer, its calculations and its problems.
- **Room for a correction** (decided by the user on 2026-12-24): passages that the answer does not cite are removed, oldest first, and only if needed. This leaves 2,000 tokens for the new answer.
- **All questions about its rules are settled** with the user: what counts as a figure, rounding, minus signs, the mark for calculated figures, answers without citations, and what happens when an answer fails. They are in the [plan](plans/grounding.md#decisions).

What to know about the agent and the search:

- **Live results on 2026-12-24:** Apple's R&D in fiscal 2025 was right, in 2 requests, 4,025 tokens and 9 seconds. The brief's Amazon question (number 2) failed at first, and was right after three fixes, in 7 requests, 28,914 tokens and 2.5 minutes, most of it waiting. All 30 figures are in the passage cited, in the right row and year, and all 15 margins are calculated correctly. The answer is saved as a [test case](plans/grounding.md#the-saved-test-cases). Asked again after step 2 of the grounding plan, it took 2 requests and 8,609 tokens, and 2 of the 15 margins were wrong.
- **Quotes are not exact.** None of the Amazon answer's 6 quotes is on its page word for word. They leave out table columns, often without a mark, and one changes the order of the rows. So quotes are not compared, and analysts will see the passage itself.
- **Groq still rejects some responses:** 2 of 7 for the Amazon question. One was a search with `Item 8` as the section, which the tool's description now warns about. The same two kinds came back the next time, so the warning does not help.
- **The Amazon answer does not say that it calculated the margins**, although the instructions asked for it. They now ask for the mark "(calculated)", with examples, and the second live answer had it on all 15. The mark alone is no longer enough: each needs its calculation.
- **The agent:** `answer_question` in `backend/app/assistant/agent.py` applies the limits and turns Groq's refusals into messages for the user. Try it with `uv run evals/ask.py "<question>"` from `backend/`, which uses 2 to 9 of Groq's 100 requests a day. It is not connected to the chat.
- **Searching:** up to 10 filings are searched one by one, so that each gets a share of the 10 passages. In a test without the agent, that found 90 of the brief's 106 pieces of evidence when searching one topic at a time, instead of 46 ([numbers](plans/retrieval.md#searching-each-filing-on-its-own)). The real agent words its own searches, and has only been tried on one of the brief's questions, twice.
- **One request must stay under 8,000 tokens**, however long the agent waits. With each tool call the model lists the passages to `keep`, and the others are removed when room is needed (`backend/app/assistant/context.py`). The model does not always keep the right ones: in the Amazon question it let go of the 2021 and 2022 net sales, and was only saved by a later passage that covers three years.
- **Tokens, measured live:** about 3,600 to 5,100 for a question answered with one search, 6,300 to 9,000 for one with four requests, and 28,914 for the Amazon question with seven. Cached tokens seem to be given back shortly after each request, but only some requests had any.
- **Weak spots seen live, for the Grounding part:** asked for iPhone unit sales, the agent searched only the business section and then said the filing "does not disclose" them. That is true, but it had not checked enough to say so. The instructions now ask it to search once more first, which is not tested live. Its answers about NVIDIA also leave out when the fiscal year ended, although the instructions ask for it.
- **The last three requests are for the answer:** `choose_settings` forces it, because the model otherwise used its last request for another search and gave no answer. One is to give it, one to correct it, and one is a spare, in case Groq rejects one. The instructions name the `final_result` tool, because the model otherwise often called one named `json`, which Groq rejects.
- **Waiting:** when Groq's limit per minute is reached, the agent waits as long as Groq asks, up to a minute at a time, and logs `waiting_for_groq` (`backend/app/assistant/groq_limits.py`). The daily limit gives a message instead. Phase 8 should show the waiting in the chat.
- **To see it all:** `backend/notebooks/research_pipeline.ipynb` follows one question from the search to the checked answer, and `backend/app/assistant/README.md` explains it with diagrams. The agent now also logs each request to Groq and each answer that passed.
- **The search could be faster:** about 1.8 seconds for 10 filings instead of 5, with 4 connections. [Measured, not built](plans/retrieval.md#searching-faster). Recommended for Phase 8 or later, and waiting for the user's decision.
- **The search:** `DocumentRetriever` in `backend/app/retrieval/retriever.py` runs the hybrid search. `backend/evals/evaluate_retrieval.py` scores it against the 25 approved questions in `backend/evals/retrieval_questions.json`, and `backend/notebooks/search_scores.ipynb` shows the scores and misses.
- **Result:** hybrid search with filters finds the right page for all 15 lookups, so the target of 14 is met without tuning. For the brief's questions, one search finds 46 of the 106 pieces of evidence, so the agent makes several searches for those.
- **No reranker:** it was measured and left out, because it lowered those 46 pieces to 35. The [retrieval plan](plans/retrieval.md#the-reranker) has the numbers and when to try again.
- **How the user wants to work:** report after each part and wait. Ask before changing what a question expects, and before any migration. Only read the database, and make no Groq calls. Commit only when asked. For the agent, ask before sending any live question to Groq.

The chat does not call the agent yet. The [ingestion plan](plans/ingestion.md) explains how the chunks were made, and [what to do when changing them](plans/ingestion.md#when-you-upgrade).

- **Phases 0 to 6 are complete.** You can sign in and chat, and every reply is the placeholder text until Phase 8.
- **The live Supabase database** has all six tables with their indexes and access rules (migration `0002`), the 25 filings in `source_documents`, and their 6,958 chunks with embeddings in `document_chunks`. `backend/notebooks/saved_chunks.ipynb` checks the chunks against the original filings. The test user has three test conversations.
- **Sign-in:** public sign-up is off, and one confirmed user exists for testing.
- **The frontend** type check, lint and build pass. Lint gives three harmless warnings about shadcn's own files.

### To resume

Check the starting point from `backend/`:

1. `uv sync`
2. `uv run pytest -m "not integration"`: 403 tests should pass
3. `uv run alembic current`: should print `0002 (head)`
4. `uv run ingest/load_chunks.py`: should end with `Total: 6958 chunks`. This is a dry run and takes about 20 seconds

That does not look at the saved chunks. If you doubt them, run `notebooks/saved_chunks.ipynb` (about two minutes, read-only): every filing in section 5 should say "all pass".

Day-to-day commands are in the [backend README](../backend/README.md). Good to know:

- `backend/.env` is filled in. Groq (including tool calling) and the Supabase connection were both tested with it on 2026-12-23.
- Every new table needs RLS and `REVOKE ALL ... FROM anon, authenticated` in its migration, because Supabase grants those roles everything by default. `0002_restrict_access.py` shows the pattern.
- Signed-in users can only read their own rows. Everything else goes through the backend: chats with the service role, and searches of the filings with `DATABASE_URL`, whose `postgres` role also bypasses RLS.
- A filing cannot be deleted while a saved answer cites one of its chunks.
- The chat endpoints and stream format are described under Streaming Contract in [architecture.md](architecture.md#streaming-contract).
- `POST /chat/stream` needs `threadId`, but `useChat` sends `id` by default, so set the body with `prepareSendMessagesRequest`. Only the last message is used. Do not offer "regenerate": it would save the question twice.
- The frontend has AI SDK 7 while the backend encodes for version 6 (`AI_SDK_VERSION` in `streaming.py`). Text and error events were tested and work together; test again when Phase 8 adds citation parts.
- `retryAnswer` in `frontend/src/lib/chat.ts` checks whether an answer was already saved before asking again. Keep that check when the real agent arrives.
- `DATABASE_URL` uses Supabase's session pooler (port 5432). Migrations, the scripts in `backend/ingest/` and the search all use it.
- Tests import `app.config`, so `backend/.env` must exist to run them. A CI job would need placeholder values.
- Groq allows 100 requests/day and 8,000 tokens/minute, so keep live LLM calls out of the fast test suite.
- `data/markdown/` and `data/parsed/` are gitignored. Recreate them from the repo root with `uv run --project backend data/convert_to_markdown.py` (about 30 seconds) and `uv run --project backend data/parse_filings.py` (about 10 seconds). Docling is a backend dev dependency. After regenerating the Markdown, run `uv run ingest/load_documents.py` from `backend/` to update the database.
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

Turn the parsed filings into chunks, embed each chunk, and save them to `document_chunks`. Do the steps in order. Each one ends with a check, so problems show up before the full run.

### Done: Convert and load the filings

- [x] Choose an HTML parser and justify it in the commit message (Docling)
- [x] Convert filing HTML to Markdown, with compact tables
  - `data/convert_to_markdown.py` converts all 25. A comparison with the HTML found every table value in the right column and no missing text.
- [x] Load all 25 filings into `source_documents`
  - Loaded with `backend/ingest/load_documents.py` on 2026-12-23. All 25 rows match the Markdown files and the manifest.

### Step 1: Agree the plan

- [x] Write the ingestion plan: files, commands, rules and checks ([plan](plans/ingestion.md), 2026-12-23)
- [x] Choose the input for chunking: the original HTML, parsed into Docling documents (decided 2026-12-23)
- [x] Settle the open choices (agreed with the user on 2026-12-23):
  - Put the company, fiscal year and section in front of each chunk before embedding
  - Leave out the contents page, exhibit index and signatures
  - Keep link text and drop link addresses
- [x] Confirm the four decisions the plan proposes (approved by the user on 2026-12-23): `content` holds only the filing's words, the cover page stays, chunks never cross a page, and the command is a dry run unless `--save` is given

**Check:** the user has approved the plan.

### Step 2: Split filings into pages and sections

- [x] Capture page numbers from the printed page-number lines, whose format differs by company
- [x] Set aside text that repeats on every page, such as `Table of Contents` links and company names
- [x] Detect sections (Item 1, 1A Risk Factors, 7 MD&A, 8 Financial Statements), ignoring the contents page, and turn them into Docling headings
  - `data/parse_filings.py` does all three for all 25 filings, in about 10 seconds. The text and table rows of every numbered page match the Markdown, and each Item is on its printed page.
- [x] Unit tests for page and section detection
  - `backend/tests/data/test_filing_structure.py`, 18 tests on small made-up pages. Each of 25 deliberate mistakes in the parser made at least one test fail.

**Check:** in all 25 filings, page numbers have no gaps and every Item listed on the contents page is found. The script stops with an error if either fails. Passed on 2026-12-23.

### Step 3: Chunk, without embedding or saving

- [x] Set up Docling's `HybridChunker` with the embedding model's own tokenizer and Markdown tables
- [x] Mark table header rows, so that every part of a split table keeps its years
  - Units such as `(in millions)` go into the table's first cell too. Without this, 180 table pieces had amounts with no units, including Apple's income statement.
  - The later parts of a split table also repeat the subheading they fall under, such as `Shares used in computing earnings per share`.
- [x] Skip the contents page, exhibit index and signatures, but keep NVIDIA's financial statements, which are in Item 15
- [x] Chunk without splitting table rows or crossing pages, so each chunk has one citable page
- [x] Keep chunks under the embedding model's 512-token limit; longer text is silently cut off
- [x] Attach the page, section and metadata listed in the plan
- [x] Add a dry run that prints chunk counts, token sizes and sample chunks
- [x] Unit tests for the token limit and table handling
  - Each of 40 deliberate mistakes in the chunker made at least one test fail.
- [x] Notebook for reading the chunks and running the checks: `backend/notebooks/chunking.ipynb`

**Check:** a dry run on Apple 2025 (`data/parsed/2025/aapl_10-k_2025-10-31_0000320193-25-000079.json`) looks right. Then a dry run on all 25 shows no chunk over the limit and no lost text. Passed on 2026-12-23: the user approved the Apple 2025 chunks.

### Step 4: Embed and save one chunk

- [x] Embedding function using `EMBEDDING_MODEL`, in `app/` so that Phase 6 embeds questions the same way
- [x] Save chunks to `document_chunks`, replacing a filing's old chunks in one transaction so that rerunning cannot create duplicates
- [x] Option to process a single chunk
- [x] Run it for one Apple 2025 chunk (number 91, the iPhone paragraph on page 23)
- [x] Check that `fastembed` counts the same tokens as the dry run (all 6,958 chunks match)

**Check:** the saved row has the right filing, page, section and text, a 384-number embedding and a filled `search_vector`. A similarity search finds it, and running it again still leaves one row. Passed on 2026-12-23.

### Step 5: Embed and save one filing

- [x] Embed in batches, and print progress
  - `--save` prints a line after every 32 chunks, then how long embedding and saving took.
  - The filing's rows still go in together, in one transaction. A single multi-row statement was no faster in a test, so the insert stays as it was.
- [x] Run Apple 2025 in full (210 chunks), and note how long it takes
  - Embedding took 5.8 seconds and saving 8.4. It replaced the chunk 91 row from step 4.
- [x] Notebook that checks a saved filing: `backend/notebooks/saved_chunks.ipynb`

**Check:** the number of rows matches the dry run, and 5 random chunks match the filing's text and page. Passed on 2026-12-23, for all 210 chunks and not only 5: every line and table row is on its page in the original HTML.

### Step 6: Embed and save all 25 filings

- [x] Fix the parser first: one amount in Microsoft 2024's goodwill table (page 78) was written twice
  - Parsing all 25 again changed only that row. The Markdown had the same mistake, so `source_documents` was updated too. New tests are in `backend/tests/data/test_filing_tables.py`.
- [x] Run all 25
  - It took 4.5 minutes, with three companies at a time in separate processes.
- [x] Compare the row count for each filing with the dry run: all 25 match, 6,958 rows in total
- [x] Add the commands to the backend README

**Done when:** 10 random chunks, including 3 tables, match the original filing's text and page number. Passed on 2026-12-23, for all 6,958 chunks: every line and table row is on its page in the original HTML.

### Notes for this phase

How the chunkers, skip rules and database rows work is in the [ingestion plan](plans/ingestion.md).

**The parsed filings** (`data/parsed/`, one JSON file per filing)

- `data/parsed/manifest.json` lists every filing. Use its accession number to find the filing's `document_id` in `source_documents`.
- **Pages:** each item's `prov[0].page_no` is the printed page number. It is empty on the cover, and on the contents page if that has no number. The boxes in `prov` are placeholders, because HTML has no positions.
- **Headings:** a Part is the title level, an Item is level 1, and headings within an Item are levels 2 to 5, taken from the filing's own bold, italic and centred text.
- **Page furniture:** running headers and page numbers are still in the file, but marked as furniture, so Docling leaves them out of exports and chunks.
- Links are written as Markdown (`[text](address)`) and occur only in tables.
- Contents pages can be wrong: NVIDIA's are one page out for Item 12 in fiscal 2021 and Items 9A and 10 in 2023. Ours are the printed pages.

**The Markdown files** (what `source_documents` stores, with the same text as the parsed filings)

- **Pages:** the printed number is on its own line at the bottom of each page, and the sequence has no gaps in any of the 25 filings. It looks like `Apple Inc. | 2025 Form 10-K | 10` for Apple, `11` for Microsoft, NVIDIA and Amazon, and for Alphabet `2` up to fiscal 2022 and `2.` from 2023. The cover has no number, so it runs into the first numbered page.
- **Headings:** almost none, because the filings do not use heading tags. Section titles are plain text (`Item 7.`, `ITEM 7.`) or, for Amazon, table rows. The contents page lists the same titles, so each one appears twice. NVIDIA has one false heading, a footnote that starts with `# In accordance`.
- **Tables:** compact (`| - Total net sales | $416,161 | 6% | $391,035 |`), written by `data/filing_tables.py`. This replaces the earlier decision of 2026-12-23 to leave them as Docling exports them. Each leading `- ` on a row label is one level of the filing's indentation. Totals are often indented further than the rows they add up, so a deeper level does not always mean "part of the row above". A heading over several columns is repeated in each. 259 of the 2,709 tables are still over 512 tokens. The parsed filings have only 2,194 tables, mainly because Alphabet's page headers and Amazon's Item titles are laid out as tables, and the parser turns them into page furniture and headings.
- **Images:** only `<!-- image -->` remains. Alphabet's stock performance charts have no data table, so those figures are not in the Markdown.

**The database**

- The target table is described in `backend/app/database/models/document_chunk.py`. `search_vector` fills itself in; never write to it.
- `document_chunks.page` allows null for pages with no printed number, but citations depend on it, so keep nulls rare.
- Replace chunks by deleting and inserting, not by updating them in place, which would change the text behind a saved citation. From Phase 8 on, the database refuses to delete a chunk that a saved answer cites.
- Embeddings run locally, so they cost computer time, not money.

## Phase 6: Retrieval

*Video: 1:59:52*

Follow the [retrieval plan](plans/retrieval.md), which has the decisions, files and details for each step. The step numbers match. Do the steps in order, and do not start one until the check before it passes.

### Step 1: The two searches

- [x] Add `sqlalchemy[asyncio]` and the async engine (approved by the user on 2026-12-23; the commit message must justify the dependency)
  - It adds one package, `greenlet`.
- [x] `SourcePassage` and `SearchFilters`: company, fiscal year and section
  - The section filter offers business, risk factors, management discussion and financial statements.
- [x] Semantic search (pgvector) and full-text search, both with the filters and up to 50 results
- [x] Unit tests on the generated SQL, and live read-only tests
  - Each of 23 deliberate mistakes in the queries and filters made at least one unit test fail.

**Check:** "Why did iPhone net sales increase in 2025?", filtered to Apple 2025, finds page 23 with both searches. Passed on 2026-12-23: both put the paragraph that answers it first.

### Step 2: Fusion and neighbours

- [x] Reciprocal Rank Fusion in Python, with unit tests
- [x] `DocumentRetriever.search`: both searches, fused, returning the top 10 passages
  - It takes about 1.6 seconds from this computer, mostly waiting on the network, and longer the first time because it opens the connections.
- [x] `DocumentRetriever.read_surrounding`: the chunks just before and after, in the same filing
  - Each of 16 more deliberate mistakes, in this step's code, made at least one unit test fail.

**Check:** the same question returns complete passages with company, year, page and URL. Passed on 2026-12-23: the paragraph on page 23 comes first, with or without filters.

### Step 3: Evaluation set

- [x] 15 simple lookups, 3 per company, across all five years, each with its expected filing and pages
  - They are in `backend/evals/retrieval_questions.json`. Each company and each year has one figure, one explanation and one risk question.
  - Checked on 2026-12-23: in the saved chunks, the words that answer each question are on exactly the expected pages.
- [x] The brief's 10 questions, each with the filings and pages a full answer needs
  - In the same file. They need 106 pieces of evidence in total, from 5 for Apple's product mix or Alphabet's revenue lines to 23 for the risk-factor changes. Each piece lists the pages that give it, and any one of them is enough.
  - Checked on 2026-12-23: every listed page has its evidence in the saved chunks.
- [x] Notebook for reviewing them, with the text of each expected page next to its question: `backend/notebooks/evaluation_questions.ipynb`
  - It highlights the evidence on each page, using the `phrases` stored with it, and lists any page where they are missing. There are none, and it caught two wrong pages planted in a copy.

**Check:** the user has reviewed the questions and pages, before any tuning. Passed on 2026-12-23: the user approved all 25 without changes.

### Step 4: Measure and tune

- [x] Script that reports Hit@10 and NDCG@10 for keyword, semantic and hybrid search, and lists the misses: `backend/evals/evaluate_retrieval.py`
  - First scores, on 2026-12-23, before any tuning. Lookups found with filters: keyword 14 of 15, semantic 15, hybrid 15 (NDCG@10: 0.70, 0.84, 0.97). Without filters: 9, 12 and 12.
  - The brief's questions, with filters: hybrid finds 48 of the 106 pieces of evidence (45%), keyword 38 and semantic 44.
  - The target counts pages. The script also counts passages, which is stricter: the result must contain the words that show the evidence. By passage, hybrid with filters finds 14 of the 15 lookups and 46 of the 106 pieces (43%). It misses Apple's R&D expense: page 24 comes first, but the first passage with the amount is at position 25. Semantic search alone has it at position 7.
- [x] Notebook for reading the scores and misses: `backend/notebooks/search_scores.ipynb`
  - It uses the script's own functions, and its numbers matched the script's on 2026-12-23. For each miss it shows the passage that has the answer and what the search returned first.
- [x] Measure the local reranker: its scores, time per search and memory. Then decide with the user whether the app should use it
  - Measured on 2026-12-24 with `--rerank`, and shown in the notebook. With filters, it finds the passage for all 15 lookups (hybrid: 14), but only 35 of the brief's 106 pieces of evidence (hybrid: 46). It takes 0.6 seconds per search and about 180 MB of memory.
  - It prefers paragraphs to tables, and the brief's questions often need the tables. For Alphabet's revenue lines, all five revenue tables drop out of the top 10.
  - Decided by the user on 2026-12-24: the app does not use it. The [retrieval plan](plans/retrieval.md#the-reranker) has the full results, the other setups that were tried, and when to measure it again.

No tuning is needed, because the target is met.

**Done when:** hybrid search has the right page in the top 10 for at least 14 of the 15 lookups. Fix chunking or search here, not later in the prompt. Passed on 2026-12-23 with 15 of 15.

## Phase 7: Grounded answers

*Video: 1:59:52*

### Basic agent (steps 5 and 6 of the [retrieval plan](plans/retrieval.md))

- [x] Typed outputs: `GroundedAnswer` and `Citation`, citing passages by short IDs such as `P3`
- [x] `instructions.md`: answer only from passages, cite every claim, admit missing evidence, give no stock advice, and explain fiscal years
- [x] PydanticAI agent with `search_filings` and `read_surrounding_chunks`
- [x] Cap each run at 3 tool calls and 4 model requests, and show a clear error when Groq's limit is hit
- [x] `evals/ask.py`, to ask one question from the command line
- [x] Update the backend README and [architecture.md](architecture.md)

**Check:** of three live questions, a lookup and a "why" question cite the right page, and one that the filings cannot answer says so. Passed on 2026-12-24.

### Grounding

- [x] **Decision for the user first:** the brief's multi-company questions need more than one search, which Groq's 8,000 tokens a minute barely allow. Either raise the Groq limit or build in waiting
  - Decided by the user on 2026-12-24: stay on the free plan, and build in waiting.
- [x] Allow several searches per question, with a cap (the brief's questions span companies and years)
  - Built on 2026-12-24: at most 6 tool calls and 8 requests, waiting for Groq, one search per filing, and removing passages that are no longer needed. The tests pass, and each deliberate mistake made at least one fail.
  - Tried with Groq on 2026-12-24: the brief's Amazon question got a cited answer, and every figure was checked against the filings.
- [x] Grounding validator: every citation maps to a passage retrieved for this request, otherwise return a controlled failure ([plan](plans/grounding.md))
  - Runs on every answer since 2026-12-24, with one correction and then an `AssistantError`. Tested with a stand-in model. With Groq, one answer passed on the first try, and the correction of another did not fit in a request (step 3).
- [x] Check that every figure appears in the cited passage or is marked as calculated (a valid citation can still sit beside a wrong number)
  - Decided by the user on 2026-12-24: quotes are not compared. Analysts see the passage's own text instead.
  - Built and tested with the item above. The model marked all 15 margins of its next live answer.
  - Two of those margins were wrong, so since 2026-12-24 the model also gives each calculation, and the check repeats it. It found a wrong margin in the next live answer.
- [x] Unit tests for citation extraction and grounding
- [x] Notebook that follows one question through the search, the agent and the check, with live Groq calls: `backend/notebooks/research_pipeline.ipynb`
- [x] README with diagrams of the whole pipeline: `backend/app/assistant/README.md`
- [x] Stop refusing [correct answers](plans/grounding.md#correct-answers-that-were-refused): where "(calculated)" goes, and expenses in brackets
  - Built and tested on 2026-12-24, and confirmed with Groq on two questions about Apple, in 7 requests. All their figures were checked against the filings.
- [ ] Add questions that must be refused: outside the corpus, stock picks, "did AI improve margins?"

**Done when:** you have checked all 10 brief questions by hand, with no invented facts and correct refusals.

## Phase 8: Cited answers in the chat

*Video: 2:20:05*

- [ ] Replace the placeholder reply with the agent from Phase 7: `answer_question`, whose `AssistantError` messages are written for the user
- [ ] Validate **before** sending answer text; stream progress such as "Searching filings…" meanwhile. Streaming raw model text would show claims that validation may then reject
- [ ] Save citations, calculations and token usage with each answer
- [ ] Clickable citations that open the passage, in the filing's own words and not the model's quote, with company, filing, date, page and a link to the SEC source
- [ ] Show the calculation behind each figure marked "(calculated)", from the answer's `calculations`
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
