# Ingest

Turns the 10-K filings into rows the search can use. It saves each filing as Markdown, splits it into short passages (chunks), embeds them with a local model, and writes everything to the database. No LLM is involved, and the app never runs this code: you run it by hand when the filings or the rules change.

| File | What it does |
| --- | --- |
| [`load_documents.py`](load_documents.py) | Command: saves the Markdown filings to `source_documents` |
| [`load_chunks.py`](load_chunks.py) | Command: chunks the parsed filings and, with `--save`, embeds them and saves them to `document_chunks` |
| [`chunking.py`](chunking.py) | The chunking rules. Uses no network or database |

## How the pipeline works

```mermaid
flowchart TD
    H["data/downloads<br/>HTML from the SEC"] -->|"data/convert_to_markdown.py"| M["data/markdown"]
    H -->|"data/parse_filings.py"| J["data/parsed<br/>JSON with pages<br/>and headings"]
    M --> LD["<b>load_documents.py</b><br/>insert or update each filing"]
    LD --> SD[("source_documents")]
    J --> LC
    subgraph chunk[" "]
        LC["<b>load_chunks.py</b><br/>one filing at a time"] --> P["Prepare the tables<br/>header rows, units,<br/>no link addresses"]
        P --> K["Find the parts to skip<br/>contents page, exhibits,<br/>signatures"]
        K --> S["Split<br/>one piece per paragraph<br/>or table, more if it is<br/>over the limit"]
        S --> G["Merge short neighbours<br/>same headings, same page"]
        G --> C["Check<br/>nothing too long,<br/>nothing lost"]
        C --> D{"--save?"}
        D -->|"no"| R["Dry run<br/>print a report"]
        D -->|"yes"| E["Embed locally<br/>32 chunks at a time"]
        E --> W["Replace the filing's<br/>old chunks<br/>in one transaction"]
    end
    W --> DC[("document_chunks")]
    SD -.->|"document_id"| W
```

The scripts in [`data/`](../../data/README.md) prepare the input. Then:

1. **Save the filings.** `load_documents.py` writes one row per filing. A filing that is already there is updated and keeps its ID.
2. **Prepare the tables.** Link addresses are dropped, header rows are marked, and units such as "(in millions)" are copied from the paragraph above into the table.
3. **Skip the noise.** The contents page, exhibit index, signatures, separator lines and repeated units are left out.
4. **Split.** Each paragraph or table becomes one piece. One that is over the limit becomes several, and each part of a long table repeats its header and subheadings.
5. **Merge.** Neighbours with the same headings and page are joined while they fit. A chunk never crosses a page, so every citation points to one page.
6. **Check.** The command stops with an error if a chunk is over the limit, or if text that was not skipped is missing.
7. **Embed and save**, only with `--save`. If saving fails, the filing's old chunks stay in place.

Each chunk has two versions of its text. For example, chunk 91 of Apple 2025:

```text
Apple Inc. | Fiscal year 2025 | 10-K
PART II
Item 7. Management's Discussion and Analysis of Financial Condition and Results of Operations
Products and Services Performance
iPhone
iPhone net sales increased during 2025 compared to 2024 due to higher net sales of Pro models.
```

All of it is embedded, so that the search knows which company, year and section the passage is about. Only the last line is saved as `content`, because citations must show the filing's own words.

## Run it

From `backend/`, with `.env` filled in:

```bash
uv run ingest/load_documents.py                                       # writes to the database

uv run ingest/load_chunks.py                                          # dry run, all filings
uv run ingest/load_chunks.py --ticker AAPL --year 2025                # dry run, one filing
uv run ingest/load_chunks.py --ticker AAPL --year 2025 --chunk 91     # dry run, one chunk in full
uv run ingest/load_chunks.py --ticker AAPL --year 2025 --save         # embed and save one filing
```

- **`DATABASE_URL` is the live database.** `load_documents.py` has no dry run and always writes to it. `load_chunks.py` only does so with `--save`.
- **Load the filings first.** Saving chunks fails if their filing is not in `source_documents`.
- **Both commands are safe to run again.** Neither leaves duplicates.
- **The first run needs the internet**, to download the tokenizer and the embedding model.

A dry run of all 25 filings takes about 20 seconds and should end with `Total: 6958 chunks`.

## Default settings

### Command options

These belong to `load_chunks.py`. `load_documents.py` has none.

| Option | Default | What it does |
| --- | --- | --- |
| `--ticker` | All five companies | `AAPL`, `MSFT`, `NVDA`, `AMZN` or `GOOGL` |
| `--year` | All years | Fiscal year, which is the year of the filing's `report_date` |
| `--chunk` | All chunks | Only this chunk. Needs `--ticker` and `--year` |
| `--save` | Off | Embeds the chunks and writes them to the database |

### Chunking

| Setting | Default | Where | What it does |
| --- | --- | --- | --- |
| `MODEL_LIMIT` | 512 | [`load_chunks.py`](load_chunks.py) | Most tokens in a chunk, including the company line and headings. The model silently cuts off anything longer |
| `SPECIAL_TOKENS` | 2 | [`chunking.py`](chunking.py) | Start and end tokens that the model adds, which leaves 510 for the text |
| `merge_peers` | `False` | [`chunking.py`](chunking.py) | Turns off Docling's own merging, which ignores pages |
| `MAX_HEADER_ROWS` | 4 | [`chunking.py`](chunking.py) | If a table seems to have more header rows than this, only its first row counts as one |
| `MIN_CONTENTS_ROWS` | 10 | [`chunking.py`](chunking.py) | A table needs more rows than this to count as the contents page |

Chunks do not overlap, and there is no minimum size.

### Embedding

| Setting | Value | Where |
| --- | --- | --- |
| `EMBEDDING_MODEL` | `BAAI/bge-small-en-v1.5` | `.env` (required, no default in the code) |
| `EMBEDDING_DIMENSIONS` | 384 | `.env` (required, no default in the code) |
| `BATCH_SIZE` | 32 | [`embeddings.py`](../app/retrieval/embeddings.py) |

The model runs locally through `fastembed`, without an API key. The search embeds questions with the same one.

## Before you change something

- **The chunking rules:** run the tests and a dry run, and compare the totals. If you are happy with the result, save all chunks again.

  ```bash
  uv run pytest -m "not integration" tests/ingest
  ```

- **The embedding model:** embed every chunk again, because vectors from two models cannot be compared. Check `MODEL_LIMIT` and `SPECIAL_TOKENS` too. Other dimensions also need a migration.
- **A new company:** add it to `COMPANIES` in [`load_documents.py`](load_documents.py) and `TICKERS` in [`data/download.py`](../../data/download.py). The parser and the fiscal year rule were only tested on these five companies.

The full steps for each are in [When you upgrade](../../docs/plans/ingestion.md#when-you-upgrade).

## More detail

- [Ingestion plan](../../docs/plans/ingestion.md): every rule, why it exists, and how the result was checked
- [Retrieval README](../app/retrieval/README.md): how the saved chunks are searched
