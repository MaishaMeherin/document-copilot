# Data

Local data artifacts for development live here.

- `downloads/` holds raw source files fetched from SEC EDGAR, grouped by year.
- `markdown/` holds the same filings converted to Markdown, with the same year folders and a matching `manifest.json`. Tables are compacted by `filing_tables.py`; a leading `- ` on a row label is one level of indentation in the filing.
- Both folders are gitignored because the corpus can get large.
- Fetch a sample corpus with `uv run data/download.py`
- Convert it to Markdown with `uv run --project backend data/convert_to_markdown.py` from the repo root
