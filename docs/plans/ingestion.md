# Ingestion plan: chunk, embed and save the filings

Written 2026-12-23 for Phase 5 of the [checklist](../todo.md). The checklist tracks progress; this file explains how to build it. **None of the code below exists yet.**

## Goal

Turn the 25 parsed filings into rows in `document_chunks`. Each row holds one passage, its embedding, and the page and section to cite.

```mermaid
flowchart LR
    A["data/parsed<br/>25 JSON files"] --> B["Prepare tables,<br/>skip unwanted parts"]
    B --> C["Split with<br/>HybridChunker"]
    C --> D["Merge short neighbours<br/>on the same page"]
    D --> E["Add company, year<br/>and section"]
    E --> F["Embed<br/>locally"]
    F --> G[("document_chunks")]
```

## Decisions

**Agreed with the user on 2026-12-23**

1. Chunk the parsed filings in `data/parsed/`, not the Markdown.
2. Put the company, fiscal year and section in front of each chunk before embedding it.
3. Leave out the contents page, exhibit index and signatures.
4. Keep link text and drop link addresses.
5. Save one chunk first, then one filing, then all 25.

**Proposed in this plan. Confirm them with the user before building.**

1. **`content` holds only the filing's own words.** The company, year and section go into the text that is embedded, and into their own columns, but not into `content`. Citations then show the real passage, and the Phase 7 check that a quoted figure appears in the passage cannot be fooled by a year we added. The cost is that keyword search does not see them. Filters cover company and year. If section words turn out to matter in Phase 6, a migration can add `section` to `search_vector`.
2. **The cover page stays.** It has facts such as market value and shares outstanding. It has no printed page number, so its `page` is null.
3. **A chunk never crosses a page,** so every citation has one page. Chunks do not overlap either; Phase 6 fetches neighbouring chunks when more context is needed.
4. **The command is a dry run unless `--save` is given.** `DATABASE_URL` is the live database.

## Files

| File | Contents |
| --- | --- |
| `backend/ingest/chunking.py` | Turns one parsed filing into a list of chunks. No network or database access, and the tokenizer is passed in |
| `backend/ingest/load_chunks.py` | The command: reads the manifest, prints the dry run, embeds and saves |
| `backend/app/retrieval/embeddings.py` | Loads the model, `embed_passages`, `embed_question`. In `app/` because Phase 6 embeds questions with it |
| `backend/tests/ingest/test_chunking.py`, `test_load_chunks.py` | Unit tests |
| `backend/tests/retrieval/test_embeddings.py` | Unit test with a stand-in model |
| `backend/tests/data/test_filing_structure.py` | Step 2's missing tests for page and section detection. Add `pythonpath = ["../data"]` to pytest's settings so that they can import the scripts in `data/` |

No new dependency is needed. Docling is a dev dependency, which is enough because ingestion only runs locally.

## How a filing becomes chunks

1. **Load** the JSON with `DoclingDocument.load_from_json`.
2. **Prepare the tables,** in memory only. `data/parsed/` stays a faithful copy of the filing.
   - Replace `[text](address)` with `text`. All links are in tables; ordinary text has none.
   - Mark the header rows with `column_header=True` ([rule below](#rules-tested-on-all-25-filings)). Docling then joins them into one header, such as `Years ended - September 27, 2025`, and repeats it on every part of a split table.
   - Write one-row tables as plain text. About 375 of them are bullet points or footnotes that the filing lays out as a table.
3. **Split** with `HybridChunker` and `merge_peers=False`. It gives one chunk per paragraph or table, and splits those over the limit.
4. **Skip** the contents page, exhibit index and signatures ([rules below](#rules-tested-on-all-25-filings)).
5. **Merge** neighbouring chunks that have the same headings and page, while they fit the limit. We write this step ourselves, because Docling's own merge ignores pages.
6. **Build the text to embed:** the context line, then `contextualize()`, which puts the headings above the passage.

```text
Apple Inc. | Fiscal year 2025 | 10-K
PART II
Item 7. Management's Discussion and Analysis of Financial Condition and Results of Operations
Products and Services Performance
iPhone
iPhone net sales increased during 2025 compared to 2024 due to higher net sales of Pro models.
```

### Chunker setup

Based on the installed source (docling-core 2.110.0). Not run yet.

```python
class FilingSerializerProvider(ChunkingSerializerProvider):
    def get_serializer(self, doc):
        return ChunkingDocSerializer(
            doc=doc,
            table_serializer=PassageTableSerializer(),  # MarkdownTableSerializer + the one-row case
            params=MarkdownParams(
                compact_tables=True,
                image_placeholder="",
                escape_underscores=False,
                escape_html=False,
            ),
        )


tokenizer = HuggingFaceTokenizer.from_pretrained(
    settings.embedding_model, max_tokens=510 - context_line_tokens
)
chunker = HybridChunker(
    tokenizer=tokenizer,
    serializer_provider=FilingSerializerProvider(),
    merge_peers=False,
)
```

- **Why 510:** the model reads 512 tokens and adds 2 of its own, which Docling does not count. The headings count towards the limit; the chunker handles those itself.
- **Both of Docling's chunkers are used.** `HybridChunker` runs `HierarchicalChunker` first, so only the hybrid one needs setting up.
- **The default table format must be replaced.** It rewrites tables as `row, column = value` sentences.

### Rules, tested on all 25 filings

| Rule | How to find it | Result |
| --- | --- | --- |
| Contents page | Before the first heading, the table with more than 10 rows containing `Item <number>`. Also drop a line that says only `Table of contents` or `Index` | One table per filing |
| Exhibit index | In Part IV, everything from the first table with `Exhibit Number`, `Exhibit No.`, `Exhibit Description` or `Incorporated by Reference` in its first three rows, up to the Item 16 heading | Only exhibit lists and their footnotes are skipped |
| Signatures | Everything under the headings `Signatures` and `Power of Attorney`, in any capitals | These are always the last sections |
| Header rows | Count rows from the top until one has a number that is not a bare year, or one has only a label after a row with column values. If the count is over 4, or no such row exists, use 1. If it is 0, mark nothing | 1 to 4 header rows; a sample looked right by eye |

**Never skip the whole of Item 15 to remove the exhibits.** NVIDIA's financial statements and notes are in Item 15, not Item 8.

## What each row contains

| Column | Value |
| --- | --- |
| `document_id` | Found by matching the manifest's accession number in `source_documents` |
| `chunk_index` | 0, 1, 2… in reading order within the filing |
| `page` | `prov[0].page_no` of the chunk's items: the printed page number. Null on the cover and on unnumbered contents pages |
| `section` | The headings joined with ` > `. Null before Part I |
| `content` | The passage, without the context line and headings |
| `token_count` | Tokens in the embedded text, including the model's 2. Never above 512 |
| `metadata` | `ticker`, `company`, `form`, `fiscal_year`, `filing_date`, `accession_number`, `source_url`, and `item` (such as `7` or `1A`) for filtering |
| `embedding` | 384 numbers from the embedding model |
| `search_vector` | Fills itself in. Never write to it |

Take company names from `COMPANIES` in `ingest/load_documents.py`, and the fiscal year from `report_date`, as that script does.

## Commands

Run from `backend/`.

```bash
uv run ingest/load_chunks.py                                          # dry run, all 25
uv run ingest/load_chunks.py --ticker AAPL --year 2025                # dry run, one filing
uv run ingest/load_chunks.py --ticker AAPL --year 2025 --chunk 42     # print one chunk in full
uv run ingest/load_chunks.py --ticker AAPL --year 2025 --chunk 42 --save   # embed and save that chunk
uv run ingest/load_chunks.py --ticker AAPL --year 2025 --save         # embed and save the filing
uv run ingest/load_chunks.py --save                                   # embed and save all 25
```

- The dry run prints, for each filing: number of chunks, largest token count, tables and paragraphs that were split, chunks without a page, and what was skipped.
- `--chunk` needs `--ticker` and `--year`.
- Saving a filing deletes its old chunks and inserts the new ones in one transaction, so a rerun cannot leave duplicates and a failure changes nothing.
- Saving a single chunk replaces only that chunk, so it cannot wipe a filing that is already loaded.
- Embed before opening the transaction, in batches of 32 to limit memory use.

## Build order

The step numbers match the checklist. Do not start a step until the check before it passes.

### Step 2: Finish the parser's unit tests

Use small made-up HTML pages: page numbers in each company's style, a missing page number, a running header, an Item split over table cells, and an Item missing from the body.

### Step 3: Chunk only

Write `chunking.py` and the dry run. The script stops with an error if any of these fail:

- A chunk is over the limit, counted with a tokenizer that does not cut text off.
- A chunk has items from two pages.
- Text is lost. Every paragraph and table row outside the skipped parts must be in a chunk (compare without spaces).

Unit tests: the token limit, no merging across pages or sections, repeated headers on a split table, link removal, one-row tables, each skip rule, and NVIDIA's Item 15 statements being kept. Tests must not use the network, so pass in a small stand-in tokenizer that counts words.

**Check:** read through the Apple 2025 dry run with the user, including one split table, then run all 25. Expect about 134 split tables (5 in Apple 2025) and 36 split paragraphs. Those are estimates from the table and paragraph sizes, so a small difference is fine and a large one is not.

### Step 4: Embed and save one chunk

Use the Apple 2025 iPhone chunk on page 23. This is the first write to `document_chunks`, so show the user the chunk before saving it.

**Check:** the row has the right filing, page, section and text, 384 numbers and a filled `search_vector`. The embedding is closer to "Why did iPhone sales grow in 2025?" than to an unrelated question. Saving again still leaves one row.

### Step 5: One filing

Save Apple 2025 and note the time taken. **Check:** the row count matches the dry run, and 5 random chunks match the filing's text and page.

### Step 6: All 25

Estimate the time from step 5, tell the user, then run it. Add the commands to the backend README. **Check:** row counts match the dry run for every filing, and 10 random chunks, including 3 tables, match the original filing's text and page.

## Things that can go wrong

- **Text cut off without warning.** `fastembed` shortens anything over 512 tokens, and its `token_count` counts the shortened text, so it never reports more than 512. Count with the Docling tokenizer instead. As a test that both agree, that count plus 2 should equal `token_count` for every chunk.
- **Tables split by column.** If one row is too wide for a chunk, Docling splits the table into groups of columns, and the later groups lose their row labels. No table needs this today. The lost-text check catches it, because the row is no longer whole.
- **First run needs the internet.** The tokenizer files for `BAAI/bge-small-en-v1.5` are not downloaded yet. The embedding model is, but in the system's temporary folder, so it may need downloading again (67 MB).
- **Chunks that are already cited.** From Phase 8, the database refuses to delete a chunk that a saved answer cites, so reloading a filing will fail. Settle the chunking rules before then.

## For Phase 6

- A filter on Item 8 misses NVIDIA's financial statements, which are in Item 15.
- `embed_question` adds nothing to the question, and neither does `fastembed`. The model's authors suggest an optional instruction in front of questions. Test it with the evaluation set. It does not affect the saved chunks.
