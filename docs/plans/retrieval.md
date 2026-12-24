# Retrieval plan: hybrid search and a basic agent

Written 2026-12-23 for Phase 6 of the [checklist](../todo.md), plus the basic part of Phase 7. The checklist tracks progress; this file explains how to build it. **Steps 1 to 4 are done, which completes Phase 6.** Hybrid search met the target without tuning, and [the reranker](#the-reranker) was measured and left out. [Step 5](#step-5-basic-pydantic-ai-agent-done), the basic agent, is done too, which completes this plan. What follows is in the [grounding plan](grounding.md).

## Goal

Find the right passages for a question, measure how often the right page is found, and connect the search to a Pydantic AI agent that can be tried from the command line. The chat kept its placeholder reply until Phase 8.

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
2. Measure a local reranker in the evaluation. Use it in the app only if it clearly helps. It did not, see below.

### Decided by the user on 2026-12-24

1. **The app does not use a reranker.** It found one more lookup's passage, but 11 fewer of the 106 pieces of evidence that the brief's questions need. [The measurements](#the-reranker) explain why. The evaluation script keeps it behind `--rerank`, so that it can be measured again.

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
| Cohere rerank | Local `Xenova/ms-marco-MiniLM-L-6-v2` through `fastembed` (80 MB, no API key), in the evaluation only. [It was measured and left out of the app](#the-reranker) |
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
| `app/retrieval/passages.py` | `SourcePassage` (chunk ID, ticker, company, kind of filing, fiscal year, filing date, page, section, text, URL), `SearchFilters` and `Section` | Built |
| `app/retrieval/queries.py` | The SQL: `search_by_meaning`, `search_by_keywords`, `load_passages`, `load_neighbours` | Built |
| `app/retrieval/fusion.py` | `reciprocal_rank_fusion` | Built |
| `app/retrieval/retriever.py` | `DocumentRetriever.search` and `.read_surrounding` | Built |
| `app/assistant/deps.py`, `outputs.py`, `agent.py`, `instructions.md` | The basic agent | Built |
| `evals/retrieval_questions.json` | Questions with their expected filings and pages | Written, and approved by the user |
| `notebooks/evaluation_questions.ipynb` | Shows each question with its evidence highlighted, for the user's review | Built |
| `evals/evaluate_retrieval.py` | Prints the scores and misses, with `--rerank` also for the reranker | Built |
| `notebooks/search_scores.ipynb` | Shows the scores, and each miss with the passage that has the answer | Built |
| `evals/ask.py` | Asks the agent one question | Built |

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
- Each entry in a question's `expected` list is one piece of evidence that the answer needs, and any one of its pages is enough. A lookup has one entry. The brief's questions have several, each with a `needs` label. `phrases` are exact words from the filing that show the evidence. The notebooks use them to highlight it and to check that every page has it, and the script in step 4 to count the passages that contain it.
- For the brief's questions: a question about 2021 to 2025 expects evidence from each year's own filing, although later filings repeat some figures. Four questions expect fewer years. Question 6 (risk factors) compares the 2021 and 2025 filings and covers the clearest changes, not every one. Questions 8 (capital expenditures) and 9 (geographic exposure) expect only the 2025 filings, and question 10 (AI and margins) uses 2024 and 2025.
- Read the filings in `data/markdown/`, where each page ends with its printed number. The [checklist's notes](../todo.md#notes-for-this-phase) show how that line looks for each company. These are the same page numbers as in `document_chunks`.
- Store expected results as filing and page, not chunk ID, so they survive re-chunking.
- Add a notebook for the user's review, with the text of each expected page next to its question.

- After editing a question, or saving the chunks again, run the notebook. Its overview lists any expected page whose evidence is missing from the saved chunks.

**Check:** the user reviews the questions and pages before any tuning. Passed on 2026-12-23. Ask the user again before changing what a question expects, so that the target is not moved to fit the search.

### Step 4: Measure and tune

The script prints Hit@10 (how often the right page is in the top 10) and NDCG@10 (which also rewards a higher position) for keyword, semantic and hybrid search. It also lists each miss. `--rerank` adds hybrid search with the reranker. Unit tests cover the scoring. Show the scores and misses in a notebook too, because the user finds that easier to read than terminal output.

`DocumentRetriever` only returns fused results. For the keyword and semantic rows, the script calls `search_by_keywords` and `search_by_meaning` directly. For the hybrid row it fuses those two lists with the app's `reciprocal_rank_fusion`, because calling `DocumentRetriever.search` as well took almost two minutes. The report was identical both ways, and a live test compares the two.

How it scores:

- **By page:** a result counts if it is on an expected page of the expected filing. The target, Hit@10 and NDCG@10 use this.
- **By passage:** the result must also contain one of the evidence's `phrases`. The user asked for this stricter count on 2026-12-23, because the agent only reads the passages that were found. It has no target.
- The script stops with an error if no saved chunk contains a piece of evidence, because every search would then seem to miss it.
- NDCG@10 looks only at the first right page, because one is enough: 1 for first place, 0.63 for second, 0.5 for third.
- The filters are the companies and years in a question's `expected` list. Every lookup names them, but for some of the brief's questions the agent will have to work them out, so its results there may be worse.

**First scores, before any tuning (2026-12-23).** The target is met.

| | Lookups, by page | NDCG@10 | Lookups, by passage | Brief's evidence, by page | Brief's evidence, by passage |
| --- | --- | --- | --- | --- | --- |
| Keyword, with filters | 14 of 15 | 0.70 | 13 of 15 | 38 of 106 (36%) | 34 of 106 (32%) |
| Semantic, with filters | 15 of 15 | 0.84 | 15 of 15 | 44 of 106 (42%) | 40 of 106 (38%) |
| Hybrid, with filters | 15 of 15 | 0.97 | 14 of 15 | 48 of 106 (45%) | 46 of 106 (43%) |
| Keyword, without filters | 9 of 15 | 0.48 | 8 of 15 | 28 of 106 (26%) | 26 of 106 (25%) |
| Semantic, without filters | 12 of 15 | 0.70 | 11 of 15 | 35 of 106 (33%) | 33 of 106 (31%) |
| Hybrid, without filters | 12 of 15 | 0.69 | 11 of 15 | 43 of 106 (41%) | 42 of 106 (40%) |

- By passage, hybrid with filters misses only Apple's R&D expense. Page 24 comes first, but with the sentence on why it grew. The first passage with the amount is at position 25. Semantic search has it at position 7, and keyword search not in its top 50, which pulls it down when they are combined.
- One company or year can crowd out the others. For question 7, all 10 of hybrid's results are NVIDIA's and none are Apple's.
- One search cannot find everything for the brief's questions. Question 6 alone needs about 22 different pages.

Score with the company and year filters that the agent would use, which is what the target applies to. Also score without filters, for comparison.

#### The reranker

Measured on 2026-12-24. **Decision: the app does not use it.** The user agreed the same day.

**What it is.** Semantic search compares two embeddings that were made separately, so the model never sees the question and a passage together. A reranker does: it reads them as one text and scores how well the passage answers the question. That is too slow for all 6,958 chunks, so it only sorts what the search already found. It can move a good passage up, but it cannot find a new one.

**How it was tested.** `--rerank` takes hybrid's 50 best passages, lets `Xenova/ms-marco-MiniLM-L-6-v2` score each one with the question, and sorts them by that score. The top 10 are then scored like those of the other searches.

| | Lookups, by page | NDCG@10 | Lookups, by passage | Brief's evidence, by page | Brief's evidence, by passage |
| --- | --- | --- | --- | --- | --- |
| Hybrid, with filters | 15 of 15 | 0.97 | 14 of 15 | 48 of 106 (45%) | 46 of 106 (43%) |
| Reranked, with filters | 15 of 15 | 0.87 | 15 of 15 | 40 of 106 (38%) | 35 of 106 (33%) |
| Hybrid, without filters | 12 of 15 | 0.69 | 11 of 15 | 43 of 106 (41%) | 42 of 106 (40%) |
| Reranked, without filters | 14 of 15 | 0.74 | 14 of 15 | 31 of 106 (29%) | 29 of 106 (27%) |

- **It helps the lookups a little.** With filters it finds the one missing passage, Apple's R&D expense, but puts the right page lower on average. Without filters it finds 3 more passages.
- **It hurts the brief's questions.** With filters it gains 6 pieces of evidence and loses 17. It prefers a paragraph about one part of the question to a table that covers all of it: over the ten questions, passages with a table fall from 27 to 14 of the 100 results. For question 5 (Alphabet's revenue lines), all five revenue tables drop out of the top 10.
- **Time:** 0.6 seconds per search on this computer (Apple M5), or 0.9 when limited to one core. A small server will probably be slower.
- **Memory:** about 180 MB more, from 256 to 434 MB in a process that also has the embedding model. That is with one passage at a time. Batches of 16 or 64 took over 630 MB and were no faster.
- **Input limit:** 512 tokens for the question and passage together, and the end of the passage is cut off. The company, year and headings go in front of the passage, as they do for the embeddings. 158 of the 1,250 candidates with filters are then too long, by 43 tokens at most.

Other ways to use it, with filters. These were tried once and are not in the script:

| | Lookups, by passage | NDCG@10 | Brief's evidence, by passage |
| --- | --- | --- | --- |
| Without the company, year and headings | 14 of 15 | 0.80 | 35 of 106 |
| Only hybrid's top 20 | 14 of 15 | 0.90 | 40 of 106 |
| Its order combined with hybrid's, using `reciprocal_rank_fusion` | 15 of 15 | 1.00 | 42 of 106 |

None of them finds as much of the brief's evidence as hybrid alone.

**Why it was left out.** The agreed rule was to use it only if it clearly helps, and it does not. The brief's questions are the ones the client asked for, and it loses far more of their evidence than it gains on the lookups. It also costs time and memory on a small server.

**What this means for Phase 7.** Hybrid's top 50 has 65 of the 106 pieces of evidence, so no reranker could find more than that. The other 41 need better or additional searches, such as one per company or year, and those are the agent's job.

**When to measure it again:** after a change to the chunks, the embedding model or the questions, or once the agent splits a question into several narrow searches. Those are more like the lookups, where it did better. Another model may also handle tables better: change `RERANKER` in the script to any that `fastembed` supports.

#### Tuning, if the target is missed

No tuning is needed now, because hybrid with filters finds 15 of 15. If a later change lowers the score below the target, read the misses first. Then try one change at a time:

1. The full-text ranking options
2. The embedding model's suggested instruction in front of questions
3. The reranker, best with its order combined with hybrid's. [It lowers the brief's evidence](#the-reranker), so weigh the two
4. Section titles in `search_vector`, which needs a migration, so ask the user first

With only 15 lookups, one question is worth 7 points. Keep a change only if it fixes at least 2 lookups or is needed to reach the target.

**Check (Phase 6 is done):** hybrid search has the right page in the top 10 for at least 14 of the 15 lookups. The brief's questions are reported too, as the share of their evidence found, but have no target until Phase 7. Passed on 2026-12-23, with 15 of 15. The reranker was measured on 2026-12-24 and left out, which finished step 4.

### Step 5: Basic Pydantic AI agent (done)

This is how it was first built. Phase 7 has since changed it: up to 10 passages per search, a `keep` argument, 6 tool calls instead of 3, waiting for Groq, no quotes, calculations that are repeated, and a [check of every answer](grounding.md). [architecture.md](../architecture.md#backend-llm-layer) describes the current agent.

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

**Check:** ask three live questions: one lookup, one "why" question, and one that the filings cannot answer. The first two cite the right page, and the third says the evidence is missing. Passed on 2026-12-24, after two rounds of fixes: the last request must be the answer, and the instructions name the tool for it.

### Step 6: Wrap up (done)

- Add the commands to the [backend README](../../backend/README.md#ask-the-agent-a-question).
- Update [architecture.md](../architecture.md): the output types, and two tools instead of three. Its description of search is already up to date.
- The scores and the reranker decision are already in the [checklist](../todo.md).

## Commands

Run from `backend/`.

```bash
uv run pytest -m "not integration"             # fast tests, no network
uv run pytest -m integration tests/retrieval tests/evals tests/assistant   # live searches, read-only
uv run evals/evaluate_retrieval.py             # scores and misses, in about 30 seconds
uv run evals/evaluate_retrieval.py --rerank    # adds the reranker, in about 80 seconds
uv run evals/ask.py "How much did Apple spend on R&D in fiscal 2025?"   # one live question: 2 to 9 Groq requests
```

None of these commands writes to the database. Live agent questions count towards Groq's 100 requests a day, so keep them out of the test suite.

## Known limits

- **Groq's limits allow about one simple question a minute.** The limit is 8,000 tokens a minute, and every step resends the earlier passages. Measured on 2026-12-24 with the basic agent and questions about one company and year: 3,600 to 5,100 tokens with one search, and 6,300 to 9,000 with four requests. Questions about several companies need more, so the agent now waits for the limit.
- **Cached tokens help a little.** Groq's docs say they do not count towards the limit, and they seem to be given back shortly after each request. Between none and most of a request was cached, so do not rely on it.
- **Decided by the user on 2026-12-24: stay on Groq's free plan, and build in waiting.** How that works is in [architecture.md](../architecture.md#backend-llm-layer).
- **One company or year can crowd out the others**, when they are searched together. `notebooks/search_scores.ipynb` lists which filings each top 10 came from. The agent therefore searches up to 10 filings one by one, see below.

### Searching each filing on its own

Measured on 2026-12-24, with a one-off script that only read the database: how many of the brief's 106 pieces of evidence are in the passages found, by passage.

| Search | Best passage of each filing | Best 2 | Best 3 | Best 5 |
| --- | --- | --- | --- | --- |
| Each filing, with the whole question | 33 | 54 | 61 | 69 |
| Each filing, one topic at a time | 71 | 90 | 96 | 98 |

For comparison, one search with the whole question finds 26 in its top 5 and 46 in its top 10.

- **One topic at a time matters most**, so the instructions ask for it. The topics here are the `needs` in the evaluation file, such as "Operating income by segment". The agent has to think of its own, so expect it to find less.
- **Two passages per filing** is what the agent gets for one company over five years. Three find a little more, but take about 40% more tokens.
- **Not everything fits.** The best 2 for every topic take 1,600 to 12,900 tokens per question, and about 5,000 fit in a request. That is why the model says which passages to keep.

### Searching faster

**Measured on 2026-12-24. Sending the settings once was built the same day, in Phase 8,** as the user had decided. Before that, a search of 10 filings took about 5 seconds, most of it waiting for the network. One round trip to the database takes about 0.18 seconds, and each kind of search goes through the filings one by one, on its own connection.

| Way to search 10 filings | Median | Range |
| --- | --- | --- |
| Before: 2 connections | 5.1 s | 4.8 to 6.5 s |
| The index settings (`SEARCH_UNTIL_ENOUGH`) sent once, and not for each filing | 3.0 s | 2.8 to 3.1 s |
| The same, with 4 connections | **1.8 s** | 1.6 to 2.4 s |
| The same, with 6 connections | 2.1 s | 1.9 to 2.8 s |

Three questions, each asked twice, for Apple and Amazon in all five years. The two searches gave the same chunks in the same order every time. The times leave out finding the filings and loading the passages.

- **Built: the settings are sent once.** `search_by_meaning` takes all the filters and sends them itself. Measured again on the finished code: a median of 2.9 instead of 4.8 seconds (range 2.8 to 3.3), and 4.7 instead of 6.3 with finding the filings and loading the passages. All three questions found the same chunks in the same order as before.
- **Not built: 4 connections.** In the last live questions, waiting for Groq took 31 to 106 seconds, so one second less for a search would hardly be noticed.
- **The catch of more connections:** each search then uses twice as many connections, which matters when several people use the chat. The database allows 60 in total.
- **Not worth running in parallel:** the requests to Groq, because each depends on the reply before it and the limit is tokens per minute, and the grounding check, which takes about 5 milliseconds.
