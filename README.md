# Document Copilot

An internal AI chatbot that lets analysts query a corpus of documents in plain English and get sourced, citable answers.

## The client

**Driftwood Capital** — fictional independent investment research firm. Their analysts spend half their week reading 10-Ks and 10-Qs before they can produce any original analysis. Document Copilot eats that intake work so they can skip straight to insight.

Full brief: [docs/client-brief.md](docs/client-brief.md)

## Stack

| Layer              | Choice                                               |
| ------------------ | ---------------------------------------------------- |
| Backend            | Python + FastAPI                                     |
| Frontend           | Vite + React SPA + TypeScript                        |
| Database           | Supabase Postgres (users, chats, documents, chunks)  |
| Migrations         | SQLAlchemy models + Alembic                          |
| Retrieval          | Supabase `pgvector` + Postgres full-text search      |
| Auth               | Supabase Auth (email only)                           |
| Hosting            | Railway                                              |
| LLM                | Groq (`openai/gpt-oss-120b`)                         |
| Embeddings         | Local `BAAI/bge-small-en-v1.5` via `fastembed`       |

## Repo layout

```text
document-copilot/
├── CLAUDE.md           # agent instructions (read first)
├── README.md           # this file
├── data/               # local corpus + download, conversion and parsing scripts (payloads gitignored)
├── docs/
│   └── client-brief.md # the client one-pager
├── backend/            # FastAPI service
└── frontend/           # React SPA (Vite)
```

## Prerequisites

Install these before setting up `backend/` or `frontend/`:

| Tool | Version | Used for | Install |
| ---- | ------- | -------- | ------- |
| [Python](https://www.python.org/downloads/) | 3.12+ | Backend runtime | OS package manager or python.org |
| [uv](https://docs.astral.sh/uv/getting-started/installation/) | latest | Backend deps + `data/download.py` | `curl -LsSf https://astral.sh/uv/install.sh \| sh` |
| [Node.js](https://nodejs.org/) | 22+ (LTS) | Frontend toolchain | nodejs.org or `nvm install --lts` |
| [pnpm](https://pnpm.io/installation) | latest | Frontend package manager | `corepack enable && corepack prepare pnpm@latest --activate` |

You also need accounts/keys for external services once the app is wired up. Start with [docs/guides/supabase-setup.md](docs/guides/supabase-setup.md) (account + project), then create a [Groq API key](https://console.groq.com/keys).

## Running locally

Run the backend and frontend in separate terminals; see the [backend README](backend/README.md) and [frontend README](frontend/README.md). You can sign in, and ask questions about the filings. The chat shows what the agent is doing, and then an answer with numbered citations. A click on a number opens the filing's own words, with the page and a link to sec.gov. An answer [can still be wrong in words](docs/plans/chat.md#known-limits), so check its passages.

Each question uses 2 to 9 of Groq's 100 free requests a day, so [try the chat without Groq](backend/README.md#run-without-groq) while you work on it. You can also [ask questions from the command line](backend/README.md#ask-the-agent-a-question). Progress is tracked in [docs/todo.md](docs/todo.md).

Setup guides:

- [Supabase](docs/guides/supabase-setup.md) — account, hosted project (dashboard or CLI)
- [Backend](docs/guides/backend-setup.md)
- [Frontend](docs/guides/frontend-setup.md)

## Sample SEC data

Use the standalone downloader to fetch a small local 10-K sample from SEC EDGAR.
Edit the params at the top of `data/download.py`, especially `USER_AGENT`, then run:

```bash
uv run data/download.py
```

By default this downloads the latest 5 10-K filings for AAPL, MSFT, NVDA, AMZN, and GOOGL into year folders under `data/downloads/` and writes a `manifest.json`.

To convert the filings to Markdown with [Docling](https://docling-project.github.io/docling/), run this from the repo root:

```bash
uv run --project backend data/convert_to_markdown.py
```

This writes `data/markdown/` with the same year folders and its own `manifest.json`.

To parse them with page numbers and section headings, for chunking, run:

```bash
uv run --project backend data/parse_filings.py
```

This writes `data/parsed/`. The next steps are in the [ingestion plan](docs/plans/ingestion.md).

Downloaded, converted and parsed files are gitignored; the `data/` folder itself stays in git for the scripts and notes.
