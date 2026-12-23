# Data

Local data artifacts for development live here.

- `downloads/` holds raw source files fetched from SEC EDGAR, grouped by year.
- `markdown/` holds the same filings converted to Markdown, with the same year folders and a matching `manifest.json`. Tables are compacted by `filing_tables.py`; a leading `- ` on a row label is one level of indentation in the filing.
- `parsed/` holds the same filings as Docling documents (JSON) that keep page numbers and section headings, for the chunking step. `filing_structure.py` finds the pages and headings.
- All three folders are gitignored because the corpus can get large.
- Fetch a sample corpus with `uv run data/download.py`
- Convert it to Markdown with `uv run --project backend data/convert_to_markdown.py` from the repo root
- Parse it for chunking with `uv run --project backend data/parse_filings.py` from the repo root
