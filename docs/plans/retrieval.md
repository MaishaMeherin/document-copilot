# Retrieval plan: hybrid search and a basic agent

Written 2026-12-23 for Phase 6 of the [checklist](../todo.md), plus the basic part of Phase 7. The checklist tracks progress; this file explains how to build it. **Steps 1 to 3 are done.** Continue at [step 4](#step-4-measure-and-tune).

## Goal

Find the right passages for a question, measure how often the right page is found, and connect the search to a Pydantic AI agent that can be tried from the command line. The chat keeps its placeholder reply until Phase 8.

```mermaid
flowchart LR
    Q["Question<br/>and filters"] --> S["Semantic search<br/>pgvector, top 50"]
    Q --> K["Keyword search<br/>Postgres full-text, top 50"]
    S --> F["Reciprocal<br/>Rank Fusion"]
    K --> F
    F --> P["Top 10<br/>passages"]
    P --> A["Pydantic AI agent<br/>cited answer"]
```

Phase 5 is finished: `document_chunks` holds 6,958 chunks from all 25 filings, and the [ingestion plan](ingestion.md) describes [what each row contains](ingestion.md#what-each-row-contains). It also created `app/retrieval/embeddings.py`, which embeds the questions too.

## Decisions

### Agreed with the user on 2026-12-23

1. This plan covers Phase 6 and a basic agent. Citation validation and refusals stay in Phase 7, and the chat UI in Phase 8.
2. Measure a local reranker in the evaluation. Use it in the app only if it clearly helps.

### Proposed in this plan, and approved by the user on 2026-12-23

1. **Search uses SQLAlchemy, not the Supabase client.** The Supabase client cannot sort by vector distance without SQL functions stored in the database, and each tuning change would then be a live migration.
2. **One small dependency:** `sqlalchemy[asyncio]`, which adds `greenlet`. SQLAlchemy's async engine needs it.
3. **The model cites short IDs such as `P3`.** The backend looks up the company, page and link, so the model cannot invent them.
4. **`read_chunk` is dropped** from the checklist's three tools, because search already returns whole chunks.

## Patterns we follow

The search follows the [hybrid-retrieval tutorial](https://github.com/daveebbelaar/ai-cookbook/tree/main/knowledge/hybrid-retrieval):

| Tutorial | Here |
| --- | --- |
| `BM25Retriever` | Postgres full-text search on `search_vector` |
| `DenseRetriever` | pgvector cosine search, with `embed_question` from Phase 5 |
| `reciprocal_rank_fusion`, k = 60 | The same function, on chunk IDs |
| `hybrid_candidates`, 50 from each search, then the top 10 | `DocumentRetriever.search`, same numbers |
| Cohere rerank | Local `Xenova/ms-marco-MiniLM-L-6-v2` through `fastembed` (80 MB, no API key), in the evaluation only |
| `6-evaluate.py`, one row per method | The same table, on our own questions |

That tutorial does not use Pydantic AI. The agent follows its sibling, [agentic-rag](https://github.com/daveebbelaar/ai-cookbook/tree/main/knowledge/agentic-rag) (`5-structured-output.py` and `6-production.py`): typed output with citations, short tool results, errors the model can read, logged tool calls and a request cap.

## Where Postgres differs from BM25

Checked on 2026-12-23 with read-only queries, and again once all 6,958 chunks were in the database.

1. **Match any word, not every word.** Postgres's usual question parsers require every word. Four of five test questions then matched nothing, including "What were Apple's total net sales in fiscal 2025?". Join the words with OR instead, and let ranking sort the matches:

   ```sql
   replace(plainto_tsquery('english', :question)::text, '&', '|')::tsquery
   ```

2. **Ranking is weaker than BM25.** Postgres does not give rare words more weight. Start with `ts_rank(search_vector, query, 1)`, which adjusts for passage length. Of three options tried, only this one put the right passage first for "Why did iPhone net sales increase in 2025?". The evaluation decides whether it stays.
3. **A vector search can return too few chunks.** When Postgres uses the vector index, pgvector takes about 40 nearest chunks and only then applies filters. Set `hnsw.iterative_scan = 'strict_order'` and `hnsw.ef_search = 100` in each search transaction. The installed version, 0.8.2, supports both.

   | Filter | Default settings | With both settings |
   | --- | --- | --- |
   | None | 40 | 50 |
   | Two companies | 35 to 40 | 50 |
   | One company, one year, one filing or one Item | 50 | 50 |

   In the last row Postgres skips the index and compares every matching chunk, so nothing goes missing. It makes that choice itself, so always set both.

**First results on the full data.** Two questions with a known page, before any fusion or tuning. The numbers are the position of the first chunk from the right page:

| Question | Semantic, Apple 2025 | Keyword, Apple 2025 | Semantic, no filter | Keyword, no filter |
| --- | --- | --- | --- | --- |
| Why did iPhone net sales increase in 2025? (page 23) | 1 | 1 | 1 | 1 |
| How much did Apple spend on R&D in fiscal 2025? (page 24) | 1 | 1 | 2 | 1 |

A search took 0.2 to 0.5 seconds, and once 2.3. A question made only of common words, such as "what is it about", gives an empty keyword query, so that search must return nothing instead of failing.

## Files

All paths are in `backend/`.

| File | Contents | Status |
| --- | --- | --- |
| `app/database/engine.py` | `create_search_engine`: async SQLAlchemy engine from `settings.database_url` | Built |
| `app/retrieval/passages.py` | `SourcePassage` (chunk ID, ticker, company, fiscal year, filing date, page, section, text, URL), `SearchFilters` and `Section` | Built |
| `app/retrieval/queries.py` | The SQL: `search_by_meaning`, `search_by_keywords`, `load_passages`, `load_neighbours` | Built |
| `app/retrieval/fusion.py` | `reciprocal_rank_fusion` | Built |
| `app/retrieval/retriever.py` | `DocumentRetriever.search` and `.read_surrounding` | Built |
| `app/assistant/deps.py`, `outputs.py`, `agent.py`, `instructions.md` | The basic agent | Step 5 |
| `evals/retrieval_questions.json` | Questions with their expected filings and pages | Written, and approved by the user |
| `notebooks/evaluation_questions.ipynb` | Shows each question with its evidence highlighted, for the user's review | Built |
| `evals/evaluate_retrieval.py` | Prints the scores | Step 4 |
| `evals/ask.py` | Asks the agent one question | Step 5 |

Tests go in `tests/retrieval/`, `tests/evals/` and `tests/assistant/`. No migration is needed, because the columns and indexes already exist.

### Filters

- **Company and fiscal year** use `source_documents`, which is joined anyway for the citation details.
- **Section** uses `metadata->>'item'`. The choices are business (Item 1), risk factors (1A), management discussion (7) and financial statements. Search without a section to reach any other Item.
- **"Financial statements" means Items 8 and 15,** because NVIDIA's statements are in Item 15.

## Build order

Do not start a step until the check before it passes.

### Step 0: Update the checklist (done)

Phases 6 and 7 in the [checklist](../todo.md) match this plan. Steps 1 to 4 are Phase 6, and steps 5 and 6 are the first part of Phase 7.

### Step 1: The two searches (done)

Write the engine, `SourcePassage`, `SearchFilters` and both queries. Each query returns up to 50 ranked chunk IDs.

- Unit tests on the generated SQL: filters appear only when set, and "financial statements" covers both Items.
- Live tests: a semantic search of one filing returns all 50 candidates, and full-text search handles hyphens, apostrophes and a question made only of common words.

**Check:** "Why did iPhone net sales increase in 2025?", filtered to Apple 2025, finds page 23 with both searches.

### Step 2: Fusion and neighbours (done)

The two searches run at the same time, each on its own connection, because a connection runs one query at a time. Opening a connection takes almost 3 seconds, so keep one engine, and one `DocumentRetriever`, for as long as the program runs.

- `reciprocal_rank_fusion`. Unit tests: a chunk in both lists beats one that is first in a single list, empty lists work, and ties are stable.
- `DocumentRetriever.search(question, filters, limit=10)`: embed the question in a worker thread, run both searches, fuse them, and load the best passages.
- `DocumentRetriever.read_surrounding(chunk_id)`: the chunks just before and after, within the same filing. The chunk itself is not included, because the caller already has it.

**Check:** the same question returns complete passages with company, year, page and URL.

### Step 3: Evaluation set (done)

- 15 simple lookups, 3 per company, across all five years. Mix table figures, explanations and risk factors. For example: Apple's R&D expense in fiscal 2025 (pages 24, 29 and 47).
- The [brief's](../client-brief.md) 10 questions, each with the filings and pages that a full answer needs.
- Find the expected pages by reading the filings, never from search results. List every page that answers the question by itself, but not pages that only touch on it.
- Each lookup expects one filing. A later filing often repeats an earlier year's figure, so without filters a correct result from another year counts as a miss.
- Each entry in a question's `expected` list is one piece of evidence that the answer needs, and any one of its pages is enough. A lookup has one entry. The brief's questions have several, each with a `needs` label. `phrases` are exact words from the filing that show the evidence. Only the notebook uses them, to highlight it and to check that every page has it.
- For the brief's questions: a question about 2021 to 2025 expects evidence from each year's own filing, although later filings repeat some figures. Four questions expect fewer years. Question 6 (risk factors) compares the 2021 and 2025 filings and covers the clearest changes, not every one. Questions 8 (capital expenditures) and 9 (geographic exposure) expect only the 2025 filings, and question 10 (AI and margins) uses 2024 and 2025.
- Read the filings in `data/markdown/`, where each page ends with its printed number. The [checklist's notes](../todo.md#notes-for-this-phase) show how that line looks for each company. These are the same page numbers as in `document_chunks`.
- Store expected results as filing and page, not chunk ID, so they survive re-chunking.
- Add a notebook for the user's review, with the text of each expected page next to its question.

- After editing a question, or saving the chunks again, run the notebook. Its overview lists any expected page whose evidence is missing from the saved chunks.

**Check:** the user reviews the questions and pages before any tuning. Passed on 2026-12-23. Ask the user again before changing what a question expects, so that the target is not moved to fit the search.

### Step 4: Measure and tune

The script prints Hit@10 (how often the right page is in the top 10) and NDCG@10 (which also rewards a higher position) for keyword, semantic and hybrid search. `--rerank` adds hybrid search with the reranker. It also lists each miss. Unit tests cover the scoring. Show the scores and misses in a notebook too, because the user finds that easier to read than terminal output.

`DocumentRetriever` only returns fused results. For the keyword and semantic rows, call `search_by_keywords` and `search_by_meaning` directly.

Score with the company and year filters that the agent would use, which is what the target applies to. Also score without filters, for comparison.

If the target is missed, read the misses first. Then try one change at a time:

1. The full-text ranking options
2. The embedding model's suggested instruction in front of questions
3. The reranker
4. Section titles in `search_vector`, which needs a migration, so ask the user first

With only 15 lookups, one question is worth 7 points. Keep a change only if it fixes at least 2 lookups or is needed to reach the target. For the reranker, also record the time per search and the memory used, because the deployed backend will be small.

**Check (Phase 6 is done):** hybrid search has the right page in the top 10 for at least 14 of the 15 lookups. The brief's questions are reported too, as the share of their evidence found, but have no target until Phase 7.

### Step 5: Basic Pydantic AI agent

- An `Agent` with `GroqModel` (key from `settings`), `deps_type`, `output_type=GroundedAnswer` and `instructions.md`.
- Tool `search_filings(query, tickers, fiscal_years, section)`: returns the top 5 passages in full, or a message saying what the corpus contains.
- Tool `read_surrounding_chunks(passage_id)`.
- `evals/ask.py`: prints each tool call, the answer, its citations (company, year, page and link) and the token usage.
- Unit tests with Pydantic AI's stand-in models, so they make no Groq calls.

```python
@dataclass
class DocumentAgentDeps:
    retriever: DocumentRetriever
    passages: dict[str, SourcePassage]  # everything shown to the model, by short ID


class Citation(BaseModel):
    passage_id: str  # "P3"
    quote: str


class GroundedAnswer(BaseModel):
    answer: str
    citations: list[Citation]
```

- An unknown passage ID is an error. Phase 7's validator builds on `passages`.
- `instructions.md` must explain fiscal years: NVIDIA's fiscal 2025 ended in January 2025.

**Check:** ask three live questions: one lookup, one "why" question, and one that the filings cannot answer. The first two cite the right page, and the third says the evidence is missing.

### Step 6: Wrap up

- Add the commands to the [backend README](../../backend/README.md).
- Update [architecture.md](../architecture.md): the output types, and two tools instead of three. Its description of search is already up to date.
- Record the scores and the reranker decision in the [checklist](../todo.md).

## Commands

Run from `backend/`.

```bash
uv run pytest -m "not integration"             # fast tests, no network
uv run pytest -m integration tests/retrieval   # live searches, read-only
uv run evals/evaluate_retrieval.py             # scores and misses
uv run evals/evaluate_retrieval.py --rerank    # adds the reranker row
uv run evals/ask.py "How much did Apple spend on R&D in fiscal 2025?"
```

None of these commands writes to the database. Live agent questions count towards Groq's 100 requests a day, so keep them out of the test suite.

## Known limits

- **Groq's limits allow about one search per question.** The limit is 8,000 tokens a minute, and every step resends the earlier passages. The estimate is 5,000 to 6,000 tokens for one search and over 12,000 for two. The basic agent is therefore capped at 3 tool calls and 4 model requests, and shows a clear message when Groq refuses.
- **Open decision for the user, before Phase 7:** the brief's multi-company questions need either a higher Groq limit or built-in waiting.
- **A search over several years can return passages from only one of them.** The scores on the brief's questions will show how often. Fix it in Phase 7 if needed.
