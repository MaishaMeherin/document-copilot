# Retrieval

Finds the passages of the 10-K filings that best match a question. It runs two searches, by meaning and by keywords, and combines their results. No LLM is involved: the agent in [`app/assistant/`](../assistant/agent.py) calls this package and writes the answer.

## How a search works

This is `DocumentRetriever.search_each_filing`, which the agent uses:

```mermaid
flowchart TD
    Q["Question and filters"] --> C{"How many<br/>filings match?"}
    C -->|"none"| N["Empty list"]
    C -->|"1 to 10"| E["Search each filing<br/>on its own"]
    C -->|"more than 10"| T["Search them<br/>all together"]
    E --> both
    T --> both
    subgraph both["Both at the same time"]
        S["<b>By meaning</b><br/>pgvector<br/>best 50 chunks"]
        K["<b>By keywords</b><br/>Postgres full-text<br/>best 50 chunks"]
    end
    S --> F["Reciprocal rank<br/>fusion, k = 60"]
    K --> F
    F --> P["Keep up to 10<br/>passages"]
    P --> L["Load text, page<br/>and source link"]
```

1. **Find the filings** that the filters allow. Up to 10 are searched one by one, so that one company or year cannot crowd out the others.
2. **Search by meaning.** The question is embedded with the same local model as the chunks, and pgvector returns the closest ones. This finds passages that use other words than the question.
3. **Search by keywords.** Postgres returns chunks with *any* word of the question, ranked by how well they match. Requiring every word would find almost nothing. A question made only of common words, such as "what is it about", finds nothing here.
4. **Combine the two lists.** Each chunk scores `1 / (60 + position)` in each list, and the scores are added up. Only positions count, because the two searches' own scores cannot be compared.
5. **Pick the best.** When filings are searched one by one, the best passage of each comes first, then the second best of each, and so on.
6. **Load the passages** with everything needed to cite them.

`DocumentRetriever` has two other methods:

- `search` always searches all matching filings together. It does steps 2 to 4, then returns the top 10.
- `read_surrounding` returns the chunks just before and after one, for when the answer starts or ends outside it.

### Passages per filing

With the default limits, each filing gives `min(5, 10 // number of filings)` passages:

| Filings that match | Passages from each |
| --- | --- |
| 1 or 2 | 5 |
| 3 | 3 |
| 4 or 5 | 2 |
| 6 to 10 | 1 |
| More than 10 | No fixed number: the best 10 overall |

A search of one filing therefore returns 5 passages, not 10. With no filters, all 25 filings match, so they are searched together.

## Default settings

### Search

| Setting | Default | Where | What it does |
| --- | --- | --- | --- |
| `limit` | 10 | [`retriever.py`](retriever.py) | Most passages to return, and most filings to search one by one |
| `per_filing` | 5 | [`retriever.py`](retriever.py) | Most passages from one filing, in `search_each_filing` |
| `CANDIDATES` | 50 | [`queries.py`](queries.py) | Chunks that each search passes on to be combined |
| `RANK_CONSTANT` | 60 | [`fusion.py`](fusion.py) | The `k` of reciprocal rank fusion. A higher value narrows the gap between a first place and a tenth |
| `ADJUST_FOR_LENGTH` | 1 | [`queries.py`](queries.py) | Makes `ts_rank` divide by 1 + log(length), so that long passages do not win by size alone |
| `hnsw.iterative_scan` | `strict_order` | [`queries.py`](queries.py) | Keeps the vector index looking until enough chunks pass the filters |
| `hnsw.ef_search` | 100 | [`queries.py`](queries.py) | Chunks the vector index considers at a time. pgvector's own default is 40 |
| Text search language | `english` | [`queries.py`](queries.py) | Word stems and common words to ignore. The `search_vector` column must use the same one |

The agent passes its own `limit` and `per_filing`, currently also 10 and 5. To change what the agent gets, edit `PASSAGES_PER_SEARCH` and `PASSAGES_PER_FILING` in [`agent.py`](../assistant/agent.py).

### Filters

All are off by default, which searches everything. The choices for `section` are in [`passages.py`](passages.py):

| `section` | Items of the 10-K |
| --- | --- |
| `business` | 1 |
| `risk_factors` | 1A |
| `management_discussion` | 7 |
| `financial_statements` | 8 and 15, because NVIDIA's statements are in Item 15 |

To reach any other Item, leave `section` out.

### Embeddings

| Setting | Value | Where |
| --- | --- | --- |
| `EMBEDDING_MODEL` | `BAAI/bge-small-en-v1.5` | `.env` (required, no default in the code) |
| `EMBEDDING_DIMENSIONS` | 384 | `.env` (required, no default in the code) |
| `BATCH_SIZE` | 32 | [`embeddings.py`](embeddings.py), only used when embedding the filings |

The model runs locally through `fastembed`, without an API key. It silently cuts off texts over 512 tokens, so the chunks are made to fit.

## Before you change something

- **The embedding model or its dimensions:** this needs a migration, and all chunks embedded again. Questions and chunks must use the same model.
- **Any other search setting:** score the search before and after, from `backend/`:

  ```bash
  uv run evals/evaluate_retrieval.py                       # scores and misses, read-only
  uv run pytest -m "not integration" tests/retrieval       # fast tests, no network
  ```

  The scores cover the two searches and their combination, but not `search_each_filing`, so they do not show the effect of `per_filing`.
- **Adding a reranker:** one was measured and left out, because it found less of the evidence for the client's questions. See [the numbers](../../../docs/plans/retrieval.md#the-reranker).

## In your own code

Loading the model and opening a connection are slow, so keep one `DocumentRetriever` for as long as the program runs.

```python
from app.database.engine import create_search_engine
from app.retrieval.embeddings import load_model
from app.retrieval.passages import SearchFilters, Section
from app.retrieval.retriever import DocumentRetriever

retriever = DocumentRetriever(create_search_engine(), load_model())
passages = await retriever.search_each_filing(
    "Why did iPhone net sales increase?",
    SearchFilters(tickers=["AAPL"], fiscal_years=[2025], section=Section.MANAGEMENT_DISCUSSION),
)
```

## More detail

- [Assistant README](../assistant/README.md): the whole pipeline in diagrams, from the question to the checked answer
- [Retrieval plan](../../../docs/plans/retrieval.md): why it works this way, and how it scored
- [Ingestion plan](../../../docs/plans/ingestion.md): how the chunks were made
