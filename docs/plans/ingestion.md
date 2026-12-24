# Ingestion: how filings become searchable chunks

The plan for Phase 5 of the [checklist](../todo.md), and a guide to the code that exists. The checklist tracks progress; this file explains how it works and why. Written and last checked against the code on 2026-12-23.

| Step | Status |
| --- | --- |
| 2. Find pages and sections in the filings | Built and tested |
| 3. Split the filings into chunks | Built and tested. The user approved the Apple 2025 chunks |
| 4. Embed and save one chunk | Built and tested |
| 5. Save one filing | Done, with Apple 2025 |
| 6. Save all 25 | Done. `document_chunks` holds all 6,958 chunks |

**Changing something later?** Start with [When you upgrade](#when-you-upgrade).

## Goal

Turn the 25 filings into rows in `document_chunks`. Each row holds one passage, its embedding, and the page and section to cite.

```mermaid
flowchart LR
    A["data/downloads<br/>25 HTML files"] --> B["Find pages<br/>and sections"]
    B --> C["data/parsed<br/>25 JSON files"]
    C --> D["Prepare tables,<br/>find parts to skip"]
    D --> E["Split, then merge<br/>short neighbours"]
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

**Proposed in this plan, and approved by the user on 2026-12-23**

1. **`content` holds only the filing's own words.** The company, year and section go into the text that is embedded, and into their own columns, but not into `content`. Citations then show the real passage, and the Phase 7 check that a quoted figure appears in the passage cannot be fooled by a year we added. The cost is that keyword search does not see them. Filters cover company and year. If section words turn out to matter in Phase 6, a migration can add `section` to `search_vector`.
2. **The cover page stays.** It has facts such as market value and shares outstanding. It has no printed page number, so its `page` is null.
3. **A chunk never crosses a page,** so every citation has one page. Chunks do not overlap either; Phase 6 fetches neighbouring chunks when more context is needed.
4. **The command is a dry run unless `--save` is given.** `DATABASE_URL` is the live database.

**Added while building**

| Change | Why |
| --- | --- |
| Units such as `(in millions)` are copied into the table's first cell | In the first dry run, 180 table pieces had amounts without units, including Apple's income statement |
| We split long tables ourselves, and repeat the subheading as well as the header | Docling repeats only the header, which left rows such as `Diluted \| 15,004,697` with no sign that they count shares |
| Separator lines, and lines with only the units, are skipped | They carry no information, or repeat the table below |
| Microsoft page headers that name several Items, such as `Item 9, 9A`, count as page furniture | They ended up in the text (parser) |
| `&` in tables is no longer written as `&amp;` | It would have been embedded and shown in citations (parser) |
| An amount is never treated as a heading over two columns | Microsoft 2024's goodwill table (page 78) had `(28)` twice. The filing puts the `)` in the column that other rows use for the footnote `(a)` (parser) |

## Files

| File | Contents | Status |
| --- | --- | --- |
| [data/parse_filings.py](../../data/parse_filings.py) | Command: HTML in `data/downloads/` to JSON in `data/parsed/` | Built |
| [data/filing_structure.py](../../data/filing_structure.py) | Finds page numbers, running headers and headings | Built |
| [data/filing_tables.py](../../data/filing_tables.py) | Compacts the tables. The Markdown conversion uses it too | Built |
| [backend/ingest/chunking.py](../../backend/ingest/chunking.py) | `chunk_filing` turns one parsed filing into chunks. No network or database access | Built |
| [backend/ingest/load_chunks.py](../../backend/ingest/load_chunks.py) | Command: the dry run, and with `--save` the embedding and saving | Built |
| [backend/notebooks/chunking.ipynb](../../backend/notebooks/chunking.ipynb) | Shows a filing's chunks with real tables, what was skipped, and the checks for all 25 | Built |
| [backend/notebooks/saved_chunks.ipynb](../../backend/notebooks/saved_chunks.ipynb) | Compares the saved rows of all 25 filings with a dry run and with the original HTML, and one filing in more detail. Reads the live database, but cannot change it | Built |
| [backend/app/retrieval/embeddings.py](../../backend/app/retrieval/embeddings.py) | `load_model`, `embed_passages`, `embed_question`. In `app/` because Phase 6 embeds questions with it | Built |

Tests are in `backend/tests/`: `data/test_filing_structure.py` and `data/test_filing_tables.py` for the parser, `ingest/test_chunking.py` and `ingest/test_load_chunks.py` for the chunks, and `retrieval/test_embeddings.py`. `ingest/test_save_chunks_live.py` saves to the live database and rolls everything back. The parser tests import the scripts in `data/` through `pythonpath` in pytest's settings.

No new dependency was needed. Docling is a dev dependency, which is enough because ingestion only runs locally.

## From HTML to parsed filing

Filings have page breaks and headings, but only as styling, which Docling ignores. `parse_filing` therefore works around the conversion:

1. **Before Docling,** `mark_structure` splits the HTML at its page breaks and reads the printed number from each page's last line. It sets aside running headers, which are lines that open at least 5 pages (ignoring their numbers). It turns bold, italic and centred lines into headings.
2. **Docling** converts the HTML.
3. **After Docling,** `compact_tables` writes each amount once and rejoins `$` and `%` with their numbers. Each level of indentation in a row label becomes a leading `- `. `apply_marks` then gives every item its page number.

It stops with an error if the page numbers have gaps, or if the Items found differ from those on the contents page.

What the JSON looks like is described in the [checklist's notes](../todo.md#notes-for-this-phase).

## From parsed filing to chunks

`chunk_filing` calls these functions in order. It changes the document in memory only, so `data/parsed/` stays a faithful copy of the filing.

| Function | What it does |
| --- | --- |
| `prepare_tables` | Drops link addresses, which occur only in tables. Marks the header rows, which Docling joins into one, such as `Years ended - September 27, 2025`. Copies the units into the first cell |
| `find_skipped` | Lists the paragraphs and tables to leave out, each with a reason |
| `split` | Makes one piece per paragraph or table, and several if it is over the limit. Puts the context line and headings in front of each piece to make the text to embed |
| `merge_neighbours` | Joins neighbouring pieces with the same headings and page while they fit the limit. A blank line goes between them, because Markdown would read text below a table as another row |
| `check_nothing_is_lost` | Stops with an error if a paragraph or table row outside the skipped parts is in no chunk |

The text that is embedded, for Apple 2025 chunk 91. Only the last line is `content`:

```text
Apple Inc. | Fiscal year 2025 | 10-K
PART II
Item 7. Management's Discussion and Analysis of Financial Condition and Results of Operations
Products and Services Performance
iPhone
iPhone net sales increased during 2025 compared to 2024 due to higher net sales of Pro models.
```

The second part of a split table, from Apple 2025 chunk 121. The first three lines are repeated from the first part (header shortened here):

```text
| (In millions, except number of shares, ...) | Years ended - September 27, 2025 | September 28, 2024 | September 30, 2023 |
| - | - | - | - |
| Shares used in computing earnings per share: |  |  |  |
| - Diluted | 15,004,697 | 15,408,095 | 15,812,547 |
```

### Rules, tested on all 25 filings

| Rule | How it works | Result |
| --- | --- | --- |
| Contents page | Before the first heading, the table with more than 10 rows containing `Item <number>`, and everything else on its printed page. Apple's has no page number, so there only the table and a line that says `Table of contents` or `Index` | One table per filing, plus up to 4 lines |
| Exhibit index | In Part IV, everything from the first table with `Exhibit Number`, `Exhibit No.`, `Exhibit Description` or `Incorporated by Reference` in its first three rows, or from a line that says only `Exhibit Index`, up to the next Item | Only exhibit lists and their footnotes are skipped |
| Signatures | Everything under the headings `Signatures` and `Power of Attorney`, in any capitals | These are always the last sections |
| Separator lines | Text without a letter or digit, such as a row of underscores | 162 lines, up to 92 tokens each |
| Units | Taken from the last paragraph before the table, if it has them. Not added to percentage tables, one-row tables or tables that state their own. A table without a header row gets one to hold them | A line with only the units, such as `(In millions)`, is then skipped: 95 lines |
| Header rows | Count rows from the top until one has a number that is not a bare year, or one has only a label after a row with column values. If the count is over 4, or no such row exists, use 1 | 0 to 4 header rows. 47 tables start with an amount and have none |
| Subheadings | A subheading is a row with only a label. It covers the rows indented as far as the first one below it, up to and including their total, which is indented further. Anything after that is under none, because a wrong subheading misleads more than a missing one | 84 of the 147 later parts repeat one. The other 63 start with a grand total, a new section or a row under no subheading |
| One-row tables | Written as plain text, because they are bullet points or footnotes that the filing lays out as a table | 375 tables |

**Never skip the whole of Item 15 to remove the exhibits.** NVIDIA's financial statements and notes are in Item 15, not Item 8.

### Settings that matter

| Setting | Value | Why |
| --- | --- | --- |
| `MODEL_LIMIT` in `load_chunks.py` | 512 | The embedding model silently cuts off anything longer |
| `SPECIAL_TOKENS` in `chunking.py` | 2 | The model adds a start and an end token, which Docling does not count. The tokenizer's own limit is therefore 510 |
| `merge_peers` | `False` | Docling's own merge ignores pages. `merge_neighbours` replaces it |
| `FilingChunker` | Our subclass of `HybridChunker` | Splits long tables between rows, with the header and subheadings |
| `PassageTableSerializer` | Our table format | Docling's default rewrites tables as `row, column = value` sentences |

The context line and headings count towards the limit. `HybridChunker` runs Docling's `HierarchicalChunker` first, so only the hybrid one needs setting up.

## What each row contains

`build_row` in `load_chunks.py` returns every column except `embedding`, which `build_embedded_rows` adds, `document_id`, which `save_chunks` adds, and `id` and `search_vector`, which the database fills in.

| Column | Value |
| --- | --- |
| `document_id` | Found by matching the manifest's accession number in `source_documents` |
| `chunk_index` | 0, 1, 2… in reading order within the filing |
| `page` | The printed page number. Null for 68 chunks, on covers and unnumbered contents pages |
| `section` | The headings joined with ` > `. Null for 73 chunks, all before the first heading |
| `content` | The passage, without the context line and headings |
| `token_count` | Tokens in the embedded text, including the model's 2. Never above 512 |
| `metadata` | `ticker`, `company`, `form`, `fiscal_year`, `filing_date`, `accession_number`, `source_url`, and `item` (such as `7` or `1A`) for filtering. `item` is null for 115 chunks outside any Item |
| `embedding` | 384 numbers from the embedding model |
| `search_vector` | Fills itself in from `content`. Never write to it |

Company names come from `COMPANIES` in `ingest/load_documents.py`. The fiscal year is the year of `report_date`, as in that script.

## Commands

Run from `backend/`.

```bash
uv run ingest/load_chunks.py                                          # dry run, all 25 (about 20 seconds)
uv run ingest/load_chunks.py --ticker AAPL --year 2025                # dry run, one filing
uv run ingest/load_chunks.py --ticker AAPL --year 2025 --chunk 91     # print one chunk in full
```

For each filing, the dry run prints the number of chunks, the largest token count, chunks without a page, how many tables and paragraphs were split, and what was skipped. For a single filing it adds the spread of token counts and three sample chunks. `--chunk` needs `--ticker` and `--year`.

**With `--save`, the command writes to the live database:**

```bash
uv run ingest/load_chunks.py --ticker AAPL --year 2025 --chunk 91 --save   # embed and save that chunk
uv run ingest/load_chunks.py --ticker AAPL --year 2025 --save              # embed and save the filing
uv run ingest/load_chunks.py --save                                        # embed and save all 25
```

- Saving a filing deletes its old chunks and inserts the new ones in one transaction, so a rerun cannot leave duplicates and a failure changes nothing.
- Saving a single chunk replaces only that chunk, so it cannot wipe a filing that is already loaded.
- The filing must already be in `source_documents`, or the command stops with an error.
- Embedding happens before the transaction opens, in batches of 32 to limit memory use. A progress line follows each batch, and the last line says how long embedding and saving took.
- With several filings, each one has its own transaction. After a failure, the filings before it are saved, and it is safe to run the command again.

## Build order

The step numbers match the checklist. Do not start a step until the check before it passes.

### Step 2: Pages and sections (done)

**Result on 2026-12-23:** no gaps in the page numbers and every Item found, in all 25 filings. The unit tests use small made-up HTML pages.

### Step 3: Chunk only (done)

**Check:** read through Apple 2025 with the user, including one split table, then run all 25. The user approved the Apple 2025 chunks on 2026-12-23.

**Result on 2026-12-23:** 6,958 chunks, none over 512 tokens. 139 tables and 35 paragraphs were split, close to the estimates of 134 and 36. A separate comparison with the untouched parsed files found every table cell and paragraph outside the skipped parts in a chunk on its own page.

Chunks per filing, to compare with after a change:

| Fiscal year | 2021 | 2022 | 2023 | 2024 | 2025 | Total |
| --- | --- | --- | --- | --- | --- | --- |
| Apple | 223 | 215 | 212 | 215 | 210 | 1,075 |
| Microsoft | 310 | 306 | 305 | 325 | 287 | 1,533 |
| NVIDIA | 263 | 271 | 290 | 291 | 294 | 1,409 |
| Amazon | 237 | 242 | 259 | 254 | 258 | 1,250 |
| Alphabet | 335 | 331 | 330 | 355 | 340 | 1,691 |

What guards the result:

| Problem | Caught by |
| --- | --- |
| A chunk over the limit, or missing text | The command stops with an error |
| A table row too wide for one chunk | The same error, because half a row would separate amounts from their label. No table has one today |
| A chunk over two pages | The merge only joins pieces from one page. A unit test and the notebook check it |
| A split table without its header | A unit test and the notebook |
| Skipping too much or too little | Unit tests for each rule. The notebook lists everything skipped |

The unit tests use Docling itself, but a stand-in tokenizer that counts words, so they need no network.

### Step 4: Embed and save one chunk (done)

This used Apple 2025 chunk 91, the iPhone paragraph on page 23.

**Check:** the row has the right filing, page, section and text, 384 numbers and a filled `search_vector`. The embedding is closer to "Why did iPhone sales grow in 2025?" than to an unrelated question. Saving again still leaves one row.

**Result on 2026-12-23:** passed. The similarity is 0.85 for that question, and 0.51 and 0.47 for two unrelated ones. The text was also found in the original HTML, on page 23.

### Step 5: One filing (done)

This saved Apple 2025, the first whole filing, and replaced the chunk 91 row.

**Check:** the table has 210 rows for Apple 2025, as in the dry run, and 5 random chunks match the text and page in the original HTML in `data/downloads/`.

**Result on 2026-12-23:** passed, for all 210 rows. `saved_chunks.ipynb` finds the pages in the HTML without using the parser's code, and every line and table row is on its page. The rows equal the dry run, and embedding the chunks again gives the same embeddings.

Embedding took 5.8 seconds and saving 8.4. SQLAlchemy sends the rows with `executemany`, one set of values per chunk. In a test with 210 rows that took 2 to 15 seconds, and one multi-row statement took 3 to 4. The difference is mostly the connection, so the insert was left alone.

### Step 6: All 25 (done)

**Check:** row counts match the dry run for every filing, and 10 random chunks, including 3 tables, match the original filing's text and page.

**Result on 2026-12-23:** passed, for all 6,958 rows. They equal the dry run, and every line and table row is on its page in the original HTML. 100 chunks, four per filing, were embedded again and matched.

It took 4.5 minutes, with three companies at a time, each in its own process:

```bash
printf '%s\n' GOOGL MSFT NVDA AMZN AAPL | xargs -P 3 -I{} uv run ingest/load_chunks.py --ticker {} --save
```

Before this run, the parser was fixed so that it no longer writes an amount twice. Of all 25 filings, only one row of Microsoft 2024 changed, both here and in the Markdown.

## When you upgrade

After any change below:

1. Run `uv run pytest -m "not integration"` from `backend/`.
2. Run the dry run on all filings, and compare it with the [chunk counts](#step-3-chunk-only-done). A difference is fine if you can explain it.
3. Run the notebook. Its last section should say "all pass" for every filing.
4. Read the split tables and the skipped parts of one filing per company.
5. Save the chunks again with `--save`, and check them with `saved_chunks.ipynb`. Then run `evaluation_questions.ipynb`: the "pages without evidence" column in its overview should be empty. Rerun the search scores too, once [step 4 of the retrieval plan](retrieval.md#step-4-measure-and-tune) has built them.
6. Update the numbers in this file.

The advice on new companies, 10-Qs and other models comes from reading the code. None of it has been tried.

| Change | What to do | Watch out for |
| --- | --- | --- |
| **The chunking rules** | Edit `chunking.py`, and add a test for the new case | Chunk numbers shift. A chunk that a saved answer cites cannot be deleted, so first [delete the chats that cite them](chat.md#known-limits) |
| **A new fiscal year** | Download, convert to Markdown, run `load_documents.py`, parse, then chunk. A chunk needs its filing in `source_documents` | `data/download.py` deletes the existing downloads and picks its years relative to today. Change that first |
| **A new company** | Add it to `TICKERS` in `data/download.py` and `COMPANIES` in `load_documents.py` | The parser knows five companies' styles: see `PAGE_NUMBER` and `heading_level` in `filing_structure.py`. The fiscal year is not the year of `report_date` for every company |
| **10-Qs** | Add the quarter to the context line and metadata | The fiscal year is not always the year of `report_date`: Apple's quarter that ends in December belongs to the next fiscal year. Item numbers start again in Part II, so `item` alone is ambiguous. The exhibits are in Part II, but the skip rule only looks in Part IV |
| **Another embedding model** | Change `EMBEDDING_MODEL` and `EMBEDDING_DIMENSIONS` in `.env`, then check `MODEL_LIMIT` and `SPECIAL_TOKENS`. The tokenizer follows the setting | Embed every chunk again, because vectors from two models cannot be compared. A different number of dimensions also needs a migration |
| **A new Docling version** | Parse again, then follow the list above | `FilingChunker.segment` replaces a Docling method and expects a table as Markdown lines: header, separator, rows. Checked with docling 2.159.0 and docling-core 2.110.0 |
| **A new column or metadata field** | Edit `build_row`, and add a migration for a column | A test in `test_load_chunks.py` fails if the table has a column that `build_row` does not fill |

## Known limits

- **Headings with nothing under them.** 136 headings have no text of their own, such as `Item 6. [Reserved]` and NVIDIA's `Risks Related to Our Industry and Markets`. They are in no chunk.
- **Rows that belong to a row with amounts.** Only rows without amounts count as subheadings. Amazon's `Weighted average interest rate` (page 31, fiscal 2021 and 2022) can therefore start a part without the row it belongs to.
- **Chunks that contain only `(a)`.** Microsoft's Item 15 starts with this list marker, in fiscal 2023 to 2025. These three rows have an empty `search_vector`, so keyword search never returns them.
- **Charts.** Alphabet's stock performance charts are images without a data table, so their figures are in no chunk.

## Things that can go wrong

- **Embeddings that differ slightly.** `fastembed` uses a compressed version of the model, whose numbers depend a little on the other texts in the batch. The same chunk can differ by up to 0.0004 per number, with a cosine similarity that still rounds to 1. Compare embeddings by similarity, not for equality.
- **Text cut off without warning.** `fastembed` shortens anything over 512 tokens, and its `token_count` counts the shortened text, so it never reports more than 512. Our counts come from the Docling tokenizer instead. They match `fastembed`'s count for all 6,958 chunks, so nothing is cut off today.
- **First run needs the internet.** On a new computer, the tokenizer files for `BAAI/bge-small-en-v1.5` are downloaded first. The embedding model is already on this one, but in the system's temporary folder, so it may need downloading again (67 MB).

## For Phase 6

The [retrieval plan](retrieval.md) builds on this one.

- Its section filter uses `item` in the metadata. A filter on Item 8 misses NVIDIA's financial statements, which are in Item 15.
- `embed_question` takes the model as an argument. Load it once, when the app starts, and call `embed_question` in a worker thread.
- `embed_question` adds nothing to the question, and neither does `fastembed`. The model's authors suggest an optional instruction in front of questions. Test it with the evaluation set. It does not affect the saved chunks.
