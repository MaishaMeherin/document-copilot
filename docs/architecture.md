# Document Copilot Architecture

## Purpose

Document Copilot is an internal research assistant for analysts who need grounded answers from a curated SEC filing corpus. The architecture must optimize for trust: every answer is generated from retrieved source passages, every factual claim is citable, and the system fails clearly when the corpus does not support an answer.

This document describes the target architecture for the chat experience, LLM orchestration, and the communication layer between the React SPA, Supabase, and FastAPI backend.

## High-Level Architecture

The best opening diagram is a service-level view that shows the two core paths: the live chat path that serves users, and the ingestion path that prepares SEC filings for retrieval.

```mermaid
flowchart LR
    user[Analyst] --> browser[Browser<br/>React chat app]

    subgraph railway[Railway]
        frontend[Frontend service<br/>Vite build]
        backend[Backend service<br/>FastAPI + PydanticAI<br/>local query embeddings]
    end

    subgraph supabase[Supabase]
        auth[Auth<br/>email session]
        db[(Postgres<br/>chats, documents, chunks<br/>pgvector + full-text)]
    end

    groq[Groq<br/>LLM]
    corpus[SEC filing corpus]
    ingestion[Ingestion pipeline<br/>download, parse, chunk, embed locally]

    frontend -->|serves app| browser
    browser -->|sign in| auth
    auth -->|JWT session| browser
    browser -->|chat request + JWT| backend
    backend -->|verify user| auth
    backend -->|retrieve passages<br/>persist chats + citations| db
    backend -->|generate grounded answer| groq
    backend -->|stream answer + citations| browser

    corpus --> ingestion
    ingestion -->|store documents + chunks| db
```

## Architectural Goals

- Keep the browser thin: it renders chat state, manages the user's Supabase session, and streams assistant responses.
- Keep the backend authoritative: retrieval, grounding, citation checks, tool execution, and database writes happen in FastAPI.
- Use Supabase for identity and durable product state: users, chat threads, source documents, chunks, embeddings, and citation metadata.
- Use Supabase `pgvector` for semantic retrieval and Postgres full-text search for keyword retrieval.
- Make the LLM path typed and testable by using PydanticAI agents with explicit dependencies, outputs, and tool boundaries.
- Preserve a simple deployment model on Railway: one frontend service, one stateless backend service, and hosted Supabase.

## Stack

Frontend:

- Vite + React SPA + TypeScript
- React Router for routing
- Tailwind CSS and shadcn/ui for UI
- `@supabase/supabase-js` for browser auth
- Vercel AI SDK UI packages for chat state and streaming client behavior

Backend:

- Python 3.12+
- FastAPI + Uvicorn
- Pydantic v2 + pydantic-settings
- PydanticAI for typed LLM orchestration
- Groq for generation, through PydanticAI
- `fastembed` for local embeddings (`BAAI/bge-small-en-v1.5`, 384 dimensions, 512-token input limit)
- Supabase Python client for auth, and for reading and creating chats
- SQLAlchemy for searching the filings and loading them, because the Supabase client cannot sort by vector distance, and for saving an answer, because that client can only write to one table at a time
- SQLAlchemy models + Alembic migrations for schema management
- Supabase `pgvector` for semantic search
- Postgres full-text search for lexical retrieval
- `httpx` for outbound HTTP
- `structlog` for structured logs

Persistence:

- Supabase Auth for email login
- Supabase Postgres for user records, chat threads, chat messages, source documents, chunks, embeddings, full-text search vectors, and citation metadata

## System Boundaries

The frontend is responsible for user interaction, local UI state, and sending the authenticated user's request to the backend. It should never hold service-role credentials, run retrieval logic, call Groq directly, or write privileged records to Supabase.

The backend is responsible for request authorization, retrieval, prompt construction, LLM execution, citation validation, streaming responses, and durable persistence. It owns all privileged credentials and is the only service allowed to use the Supabase service-role key.

Supabase is responsible for authentication and durable product state. Browser access uses the anon key and user JWT. The backend uses the service-role key for chats, and a direct Postgres connection (`DATABASE_URL`) for searching the filings and saving answers. Both can reach every user's chats, so its code must tie every chat operation to the authenticated user.

## Request Flow

1. The user signs in with Supabase email auth in the React SPA.
2. The frontend stores the Supabase session through `@supabase/supabase-js`.
3. When the user opens a chat, the frontend loads the thread and prior messages through FastAPI, which checks that the user owns the thread.
4. The chat UI uses the Vercel AI SDK React primitives to manage message state and submit new user messages to the FastAPI chat endpoint.
5. The frontend sends the Supabase access token as `Authorization: Bearer <token>`.
6. FastAPI verifies the token with Supabase Auth before doing any retrieval or LLM work.
7. FastAPI creates the context for this question (`DocumentAgentDeps`): the shared search, a function that reports progress, and the passages that the model has been shown.
8. A PydanticAI agent retrieves relevant document chunks, generates a grounded answer, and returns typed output containing answer text and citations. Meanwhile, FastAPI streams its progress to the browser.
9. The grounding check compares the answer with those chunks. Three small slips are repaired. Any other answer that fails is corrected once, or replaced by an error message.
10. FastAPI saves the user message, assistant message, cited chunks, and token usage in Supabase, in one transaction.
11. Only then does FastAPI stream the answer with its evidence to the browser, in the format expected by the AI SDK client.

## Frontend Chat Layer

The frontend remains a plain Vite SPA. It should not adopt Next.js route handlers or server components. The AI SDK is used only for its React chat primitives and streaming client behavior.

The chat module should be organized around these responsibilities:

- `src/lib/env.ts` validates `VITE_API_BASE_URL`, `VITE_SUPABASE_URL`, and `VITE_SUPABASE_ANON_KEY`.
- `src/lib/supabase.ts` creates the browser Supabase client.
- `src/lib/http.ts` wraps `fetch`, applies the backend base URL, injects the Supabase bearer token, handles timeouts, and converts failures into typed API errors.
- `src/lib/api.ts` exposes product-level calls such as loading threads, creating threads, and fetching message history.
- `src/lib/chat.ts` creates the transport for `useChat`, and handles a failed question: before anything is asked again, it looks whether the question was saved after all.
- `src/lib/message.ts` describes the message parts that the backend sends: progress, evidence and text.
- `src/pages/chat/*` renders chat routes and delegates chat streaming to a focused chat component.
- `src/components/chat/*` renders messages, citations, source passages, empty states, and streaming status. `src/lib/citations.ts` turns the passage IDs in an answer into numbers.

The chat component should initialize with stored messages and then let the AI SDK manage in-flight UI state. The transport points to FastAPI, not to a frontend server route.

Conceptual shape:

```ts
const { messages, sendMessage, status, error } = useChat({
  id: threadId,
  messages: initialMessages,
  transport: new DefaultChatTransport({
    api: '/chat/stream',
    // Adds the base URL and the user's token, and turns refusals into messages.
    fetch: (path, init) => fetchAsUser(String(path), init),
    // The default body sends the thread as `id`; the backend expects `threadId`.
    prepareSendMessagesRequest: ({ id, messages }) => ({
      body: { threadId: id, messages: messages.slice(-1) },
    }),
  }),
});
```

The exact API surface should be verified during implementation against the installed AI SDK version. The architectural rule is stable: the browser streams to FastAPI with the user's Supabase token, and FastAPI owns the assistant run.

## Backend LLM Layer

PydanticAI is the backend's orchestration layer for answer generation: a typed agent instead of ad hoc prompt calls. The agent is built and can be tried [from the command line](../backend/README.md#ask-the-agent-a-question). The grounding validator checks the figures, calculations, quotes and citations of every answer, but **not claims in other words** ([open](todo.md#open-from-phase-7)). The chat runs it through `run_turn` in `chat/orchestrator.py`. The [assistant README](../backend/app/assistant/README.md) shows the whole pipeline in diagrams, and `backend/notebooks/research_pipeline.ipynb` runs it one step at a time.

Recommended backend modules:

```text
backend/app/
├── api/
│   └── chat.py                 # FastAPI routes for chat threads and streaming
├── auth/
│   └── dependencies.py         # Supabase JWT verification and current user dependency
├── chat/
│   ├── orchestrator.py         # Coordinates one chat turn end-to-end
│   ├── messages.py             # Converts AI SDK messages to and from internal message types
│   ├── evidence.py             # The citations and calculations that go with an answer
│   └── streaming.py            # Emits AI SDK-compatible streaming events
├── assistant/
│   ├── agent.py                # The agent, its two tools, and answer_question
│   ├── context.py              # Which passages the model sees, so that they fit in one request
│   ├── groq_limits.py          # Groq's limits: caps, waiting, and counting tokens
│   ├── deps.py                 # What the tools need for one question
│   ├── progress.py             # What the user reads while the agent works
│   ├── outputs.py              # GroundedAnswer and Citation
│   └── instructions.md         # System instructions and product contract
├── retrieval/
│   ├── embeddings.py           # Local embedding model for passages and questions
│   ├── passages.py             # SourcePassage, and the filters a search accepts
│   ├── queries.py              # pgvector and full-text SQL queries
│   ├── fusion.py               # Reciprocal Rank Fusion for hybrid search
│   └── retriever.py            # Query-to-source-passage retrieval logic
├── grounding/
│   ├── calculations.py         # Repeats the calculations that the model gives
│   ├── figures.py              # Finds the figures in a text, with their unit, sign and citation
│   ├── quotes.py               # Looks up the words in quotation marks
│   ├── repairs.py              # Puts three small slips right, so that the model need not
│   └── validator.py            # Compares an answer's citations and figures with its passages
└── database/
    ├── supabase.py             # Supabase client construction
    ├── engine.py               # Async SQLAlchemy engine for search, and for saving answers
    ├── models/                 # SQLAlchemy models, one file per table, used by Alembic autogenerate
    └── chats.py                # Chat, thread, message, and citation persistence
```

These names should follow the product workflow rather than a generic service layer. `chat/orchestrator.py` owns the full turn lifecycle, `assistant/agent.py` owns the LLM boundary, `retrieval/` owns hybrid source-passage search, and `grounding/` owns the trust contract that answers must cite retrieved evidence.

The agent should receive explicit dependencies rather than reaching into globals:

```python
@dataclass
class DocumentAgentDeps:
    retriever: DocumentRetriever
    report: Callable[[str], None]  # called with a text for the user at each step
    passages: dict[str, SourcePassage]  # every passage shown to the model, by short ID
    visible: list[str]  # the IDs of those that it still sees, oldest first
    keep: list[str]  # what the model asked to keep with its last tool call
    cited: list[str]  # what an answer that failed the check cites
    dropped: list[list[str]]  # taken out of a request that Groq refused as too large
    has_failed_check: bool  # whether an answer already failed the check: only one correction


class Citation(BaseModel):
    passage_id: str  # "P3"


class GroundedAnswer(BaseModel):
    calculations: list[str]  # "24,631 / 90,757 = 27.1% [P5]", one for each calculated figure
    answer: str  # with a passage ID such as [P3] after each claim
    citations: list[Citation]
    answered: bool = True  # False if the filings do not answer it, or the model must decline
```

The model only ever sees and cites short IDs. The backend looks up the company, year, page and link in `passages`, so the model cannot invent them. Make a new `DocumentAgentDeps` for each question, or IDs from different questions mix.

The agent has two tools:

| Tool | Returns |
| --- | --- |
| `search_filings(query, keep, tickers, fiscal_years, section)` | Up to 10 passages in full. Up to 10 filings are searched [one by one](../backend/app/retrieval/README.md), so that each gets a share. If no filing matches the filters, a message saying which filings there are. `section` may be a name such as `risk_factors`, or "Item 1A" |
| `read_surrounding_chunks(passage_id, keep)` | The passages just before and after one that was already shown, because a figure is often in the table next to the text |

`keep` lists the earlier passages that the model still needs. When there is no room for new passages, the others are taken out of the conversation, oldest first, because Groq refuses any request over 8,000 tokens, however long you wait. New passages that still do not fit are left out. The model is told which filings they were from, and not to say that those lack something. Removed passages stay in `passages`, so one that is found again keeps its ID, but an answer may no longer cite them.

`answer_question` in `agent.py` is the only way to run the agent, because it applies the limits:

- **At most 6 tool calls and 9 model requests per question.** Groq allows 100 requests a day.
- **At most about 7,000 tokens per request.** Groq reports the size of each request, and the size of new passages is estimated. Room is also reserved for the tool calls that are left. A request to correct an answer is brought down to about 6,000, by removing passages that the answer does not cite, because the model has to write the whole answer again. Its earlier reasoning is left out too. **Groq counts requests as larger than this estimate,** so it still refuses some ([numbers](plans/grounding.md#the-size-that-groq-counts)).
- **A request that Groq refuses as too large is made smaller.** `make_smaller` in `context.py` reads from Groq's message how many tokens were too many, takes out passages with at least that many, and sends the request again, at most twice. Passages that the model did not `keep` go first, and those that a rejected answer cites always stay. The model is told which were taken out. If that is not possible, the user gets a message.
- **The last three requests are for the answer.** Each tool result says how many calls are left, and after the sixth, Groq is told to call the answer tool by name. Without this, the model used its last request for another search and gave no answer. One is to give it, one to correct it, and one is a spare, because Groq sometimes rejects an answer whose tool call is malformed.
- **It only returns an answer that passed the [grounding check](../backend/app/grounding/README.md).** The program repairs three small slips itself: a calculated result whose last digit is one off, a missing "(calculated)", and a calculation that leaves out a passage which the answer cites elsewhere. For anything else, the model may correct its answer once. If that fails too, the user gets a message instead of the answer.
- **Citations in round brackets are accepted.** Before the check, `use_square_brackets` in `grounding/repairs.py` writes `(P6)` as `[P6]`, for passages that the answer lists.
- **Each question is logged** as `question_asked`, because a question without an answer is not saved.
- **It waits for the limit per minute.** When Groq says to wait up to a minute, the agent does, logs `waiting_for_groq`, and sends the same request again, up to three times. The Groq library's own waiting is turned off, because it is silent. For a longer wait, which means the daily limit, the user gets a message instead.

The instructions, in `instructions.md`, encode the product contract:

- Answer only from retrieved passages.
- Cite every factual claim.
- Mark every calculated figure, and give its calculation.
- Search with the words of the filing's tables. For profit, margins, a summary and investments, the instructions have example searches, which were [chosen by measuring](plans/grounding.md#two-questions-about-nvidia-from-the-chat).
- Do not say that a filing lacks something when one of its passages was left out for lack of room.
- If the retrieved context is insufficient, say that the corpus does not contain enough evidence.
- Do not provide stock recommendations or investment advice.
- Keep answers concise enough for analyst review, but include enough cited passages to verify the answer.

Retrieval and grounding remain independent from PydanticAI. This keeps ingestion, retrieval tests, and citation validation testable without invoking the LLM.

## Retrieval Strategy

Document Copilot uses hybrid retrieval:

1. Embed the user's query with the configured local embedding model, the same one used at ingestion.
2. Run a semantic search over `document_chunks.embedding` with `pgvector`.
3. Run a lexical search over `document_chunks.search_vector` with Postgres full-text search.
4. Fuse the two ranked lists in Python with Reciprocal Rank Fusion.
5. Fetch the selected chunks, source document metadata, and optional neighboring chunks for grounding.

There is deliberately no reranking step after the fusion. A local cross-encoder was measured on 2026-12-24 and left out: it found the passage for one more of the 15 simple lookups, but only 35 instead of 46 of the 106 pieces of evidence that the client brief's questions need, because it prefers paragraphs to tables. The numbers are in the [retrieval plan](plans/retrieval.md#the-reranker).

This keeps the database responsible for efficient ranked retrieval and keeps the application responsible for product-specific ranking policy. The agent never writes SQL: it only has the [two tools above](#backend-llm-layer).

## Supabase and FastAPI Communication

Supabase Auth is the identity source. FastAPI must treat the browser's Supabase JWT as the request credential.

Frontend rules:

- Use the anon key only in the browser.
- Read the current session through the shared Supabase client.
- Send the access token to FastAPI through the shared API client.
- Never pass tokens through component props.
- Never expose the service-role key to the frontend.

Backend rules:

- Verify `Authorization: Bearer <token>` at the FastAPI boundary.
- Reject unauthenticated requests before retrieval or LLM work.
- Derive `user_id` and email from the verified Supabase user.
- Chat reads use the service role too. With the user's token, RLS would hide another user's thread, so the backend could not tell a 403 from a 404.
- A question, its answer, the cited chunks and the token usage are saved over the direct connection, in one transaction (`save_turn`), so that everything is saved or nothing.
- Every write needs the service role or that connection, because signed-in users have read-only access. This stops anyone forging an assistant answer or citation. Only the backend can read filings and chunks.
- Use the service-role key only on the backend. It bypasses RLS, so check ownership in code before using it on chat data.
- Always attach persisted chat records to the authenticated `user_id`.

The backend can verify the JWT by calling Supabase Auth's user endpoint or by validating the project's JWT signing keys. For the first implementation, calling Supabase Auth is simpler and avoids local JWT validation mistakes. If request volume grows, local JWT verification can be added inside `get_current_user`, without changing the endpoints.

Recommended backend units:

- `app/auth/dependencies.py` validates bearer tokens and exposes `get_current_user`.
- `app/database/supabase.py` creates the service-role Supabase client, shared by all requests through `app.state`.
- `app/database/chats.py` stores and reads chat threads, messages, and citation records.
- `app/main.py` creates the search engine and loads the embedding model once, at startup, and shares them as one `DocumentRetriever` through `app.state`.
- `app/database/engine.py` creates the direct Postgres connection that `app/retrieval/` searches with and `save_turn` writes with. It bypasses RLS too. That is safe for searches, because filings are the same for every user, and `save_turn` only runs after the check that the user owns the thread.

## Streaming Contract

The frontend should show progress while the agent works, because an answer can take minutes. The answer itself arrives once it is checked and saved. FastAPI should expose a streaming endpoint that emits AI SDK-compatible message parts.

Recommended endpoint:

```text
POST /chat/stream
Authorization: Bearer <supabase_access_token>
Content-Type: application/json
```

Request body:

```json
{
  "threadId": "uuid",
  "messages": []
}
```

The `messages` payload should use the AI SDK UI message format at the frontend boundary. `app/chat/messages.py` validates it: the last message must be a user message with text, at most 4,000 characters, and an `id` that is a UUID. The question is saved with this ID, so it cannot be saved twice. Earlier messages are ignored, because a browser could forge them; history comes from the database.

The other chat endpoints return JSON with camelCase fields:

| Endpoint | Returns |
| --- | --- |
| `POST /chat/threads` | The new thread (201). Also saves the user's row, which threads reference |
| `GET /chat/threads` | The user's threads, most recently used first |
| `GET /chat/threads/{id}` | One thread with its `messages`, ready to pass to `useChat` |

Streaming responsibilities:

- Send progress while the agent works, as `data-progress` parts, and repeat the last one after 15 quiet seconds, so that the connection stays open. The texts never contain anything that the model wrote. Send the answer's text only after it passed the grounding check. The model's raw text could show a claim that the check then refuses.
- Stop the run when the browser disconnects, so that it uses up no more of Groq's limit. Nothing is saved then.
- Send the citations and calculations as one `data-evidence` part, right before the text. The message's `parts` are saved exactly as they are sent, so a reload cannot look different. The [chat plan](plans/chat.md#what-the-backend-sends) has the format.
- Send clear error events for retrieval failures and grounding failures.
- Check the token, request body and thread before streaming starts, while an error status can still be sent. Later failures arrive as an `error` event: the message of an `AssistantError` as it is, and a generic one for anything else.
- Save the turn after the run succeeds but before sending the answer, so nobody sees an answer that disappears on refresh.
- Persist only after the assistant run completes successfully, unless a separate partial-message model is deliberately introduced later.

## Data Model

Supabase tables should be small and product-oriented:

- `users`: one row per authenticated user, keyed by Supabase `auth.users.id`.
- `chat_threads`: thread metadata, owner, title, timestamps.
- `chat_messages`: user and assistant messages in order, with AI SDK-compatible message JSON where useful.
- `message_citations`: normalized citation records linked to assistant messages. They stop a cited chunk from being deleted; the browser reads the citations from the message's `parts`.
- `source_documents`: original document records with filing metadata, source URL, and normalized Markdown content.
- `document_chunks`: chunk text, chunk metadata, embeddings, and generated full-text search vectors.

`source_documents` stores the normalized Markdown version of each filing, so the full text can be read without the downloaded HTML files. Chunks are not made from it, because it has no page numbers or section headings that a program can rely on. They come from the HTML, parsed into `data/parsed/` with both (see the [ingestion plan](plans/ingestion.md)). `document_chunks` stores retrieval-ready passages:

- chunk ID
- document ID
- chunk index
- printed page number and section headings
- chunk text, in the filing's own words
- embedding vector
- generated `tsvector` for full-text search
- token count
- metadata JSON for ticker, company, filing type, filing date, fiscal year, accession number, source URL, and Item number

Hybrid retrieval runs two bounded queries against `document_chunks`: a semantic `pgvector` query and a Postgres full-text query. The backend fuses those ranked lists with Reciprocal Rank Fusion, then fetches the selected chunks and neighboring context for grounding.

## Schema Management

Database schema changes are managed from the backend with SQLAlchemy models and Alembic migrations. Supabase is the hosted Postgres database, but the Supabase dashboard is not the source of truth for table definitions.

The workflow is:

1. Update the SQLAlchemy models in `app/database/models/`. Import any new model in its `__init__.py`, or Alembic will not see it.
2. Generate a candidate migration with `uv run alembic revision --autogenerate -m "<change>"`.
3. Review the generated migration file in `backend/alembic/versions/`.
4. Add explicit migration operations for Postgres/Supabase features that autogenerate cannot infer reliably.
5. Apply the migration locally or against the linked Supabase database with `uv run alembic upgrade head`.
6. Commit both the model changes and the migration file.

Normal tables and ordinary indexes should be represented in SQLAlchemy models where practical. The following should be written explicitly in migrations with `op.execute()` or carefully reviewed Alembic operations:

- `create extension if not exists vector`
- `vector(384)` embedding columns if the SQLAlchemy type renderer is not sufficient
- generated `tsvector` columns
- HNSW indexes for vector search
- GIN indexes for full-text search and JSON metadata
- RLS enablement and policies
- grants or Supabase role-specific permissions

Alembic must connect with Supabase's direct/session database connection string. Do not run migrations through the transaction pooler URL, because schema migrations, extension setup, and index creation require session-level database behavior.

## Grounding and Citation Policy

Grounding is part of the architecture, not a prompt preference.

The backend should enforce these invariants:

- Every assistant answer has at least one citation unless the answer explicitly says there is not enough evidence.
- Every citation maps to a retrieved source passage.
- Every figure is in the passage cited for it, or is marked as calculated.
- Every calculated figure is the result of a calculation that the backend has repeated, with figures from the cited passages.
- Words in quotation marks are in the passage cited for them.
- Cited passages include enough metadata for the frontend to show company, filing, date, page or section, and excerpt.
- The model cannot cite documents that were not retrieved for the current request.
- If citation validation fails, the backend returns a controlled failure instead of a polished unsupported answer.

`check_answer` in `assistant/agent.py` enforces this on every answer. It calls `find_problems` in `grounding/validator.py`, which compares the answer with the passages that the model still sees, repeats its calculations, and looks up the words in quotation marks. `repair_slips` in `grounding/repairs.py` puts three small slips right, and the result must pass the whole check. Otherwise the model may correct a failed answer once, and after that the run ends with an `AssistantError`. The model is not asked for quotes, because it shortened them, so the frontend shows the passage's own text. The [grounding README](../backend/app/grounding/README.md) explains the rules, and the [grounding plan](plans/grounding.md) has the decisions and next steps.

**Claims without figures are only checked for a citation.** So an answer can misstate a passage in words and still be shown, which [happened live](plans/grounding.md#round-3-the-fixes-and-the-check-of-quotes) in three answers on 2026-12-24. What to do about it is an [open decision](todo.md#open-from-phase-7), for after Phase 9. Until then, a note under each answer says so.

This policy should be covered by backend unit tests around retrieval, citation extraction, and grounding enforcement.

## Error Handling

Expected error classes:

- `401 Unauthorized`: missing, expired, or invalid Supabase token.
- `403 Forbidden`: authenticated user tries to access another user's thread.
- `404 Not Found`: thread or source document does not exist.
- `422 Unprocessable Entity`: invalid request payload.
- `502 Bad Gateway`: Supabase failed or could not be reached. A failure of the LLM arrives as an `error` event instead, because the stream has already started.
- `500 Internal Server Error`: unexpected backend failure.

`answer_question` raises `AssistantError` when it cannot give an answer: Groq's daily limit was reached, waiting for the limit per minute did not help, the question needs too much text, the agent ran out of requests, Groq rejected its answers, or an answer did not pass the grounding check, even after a correction. Its message is written for the user, so the chat shows it as it is. Other errors, such as a wrong API key, are not turned into messages.

The frontend should render friendly messages while preserving enough technical detail in logs for debugging. Network and CORS failures should be distinguishable from HTTP failures in the shared API client.

## Configuration

Each service must keep one settings module as the source of truth.

Frontend settings:

- `VITE_API_BASE_URL`
- `VITE_SUPABASE_URL`
- `VITE_SUPABASE_ANON_KEY`

Backend settings:

- `SUPABASE_URL`
- `SUPABASE_ANON_KEY`
- `SUPABASE_SERVICE_ROLE_KEY`
- `DATABASE_URL` for Alembic, ingestion, search and saving answers
- `GROQ_API_KEY`
- `GROQ_MODEL`
- `ALLOWED_ORIGINS`
- embedding model name and dimensions

Do not read environment variables directly from components, route handlers, or services. Frontend code should use `src/lib/env.ts`. Backend code should use `app/config.py`.

## Deployment Shape

Railway should run two services:

- Frontend: static Vite build served as a web app.
- Backend: FastAPI service running Uvicorn.

Supabase remains hosted and stores the durable retrieval data. The Railway backend can stay stateless because document chunks, embeddings, full-text search vectors, chats, and citations all live in Supabase Postgres. Raw downloaded filings remain gitignored local ingestion inputs unless a later workflow stores them in object storage.

## Implementation Sequence

1. Scaffold the frontend SPA and backend FastAPI app according to the repo conventions.
2. Add SQLAlchemy models and Alembic migration setup in the backend.
3. Add the initial Alembic migration for `pgvector`, source document, chunk, full-text, chat, and citation tables.
4. Add Supabase Auth in the frontend and token verification in FastAPI.
5. Add the shared frontend API client with automatic bearer-token injection.
6. Add the chat streaming endpoint with a stubbed assistant response.
7. Add AI SDK chat UI on the frontend pointed at FastAPI.
8. Add ingestion: Markdown, parsing, chunking, embeddings, and Supabase writes.
9. Add semantic search with `pgvector`.
10. Add Postgres full-text search and Python RRF fusion.
11. Add PydanticAI document agent with typed dependencies and typed answer output.
12. Add citation validation and grounding enforcement.
13. Add final UI for citations, source passages, empty states, and errors.

## Non-Goals

- No Next.js, SSR, server components, or frontend route handlers.
- No direct Groq calls from the browser.
- No separate managed vector database outside Supabase.
- No multi-tenant architecture.
- No external market/news data.
- No trading recommendations or generated stock picks.
