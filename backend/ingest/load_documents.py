"""Load the Markdown filings from data/markdown/ into the source_documents table.

Writes to the database in DATABASE_URL. Run from backend/ with:
    uv run ingest/load_documents.py
"""

import json
from datetime import date
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine
from sqlalchemy.dialects.postgresql import Insert, insert

from app.config import settings
from app.database.models import SourceDocument

MARKDOWN_DIR = Path(__file__).resolve().parents[2] / "data" / "markdown"

# The manifest only has tickers.
COMPANIES = {
    "AAPL": "Apple Inc.",
    "MSFT": "Microsoft Corporation",
    "NVDA": "NVIDIA Corporation",
    "AMZN": "Amazon.com, Inc.",
    "GOOGL": "Alphabet Inc.",
}


def read_documents(markdown_dir: Path) -> list[dict[str, Any]]:
    manifest = json.loads((markdown_dir / "manifest.json").read_text(encoding="utf-8"))
    return [build_document(filing, markdown_dir) for filing in manifest["filings"]]


def build_document(filing: dict[str, str], markdown_dir: Path) -> dict[str, Any]:
    markdown = (markdown_dir / filing["local_path"]).read_text(encoding="utf-8")
    if not markdown.strip():
        raise ValueError(f"{filing['local_path']} is empty")

    report_date = date.fromisoformat(filing["report_date"])
    return {
        "ticker": filing["ticker"],
        "company": COMPANIES[filing["ticker"]],
        "form": filing["form"],
        # True for these five companies, but not for every company.
        "fiscal_year": report_date.year,
        "report_date": report_date,
        "filing_date": date.fromisoformat(filing["filing_date"]),
        "accession_number": filing["accession_number"],
        "source_url": filing["source_url"],
        "markdown": markdown,
    }


def upsert_document(document: dict[str, Any]) -> Insert:
    """Insert a filing, or update it in place (keeping its ID) if it is already loaded."""
    updates = {name: value for name, value in document.items() if name != "accession_number"}
    return (
        insert(SourceDocument)
        .values(document)
        .on_conflict_do_update(index_elements=["accession_number"], set_=updates)
    )


def main() -> None:
    documents = read_documents(MARKDOWN_DIR)
    engine = create_engine(settings.database_url.get_secret_value())
    # One transaction, so a failure part-way saves nothing.
    with engine.begin() as connection:
        for document in documents:
            connection.execute(upsert_document(document))
            print(f"Loading {document['ticker']} {document['fiscal_year']}")
    print(f"Saved {len(documents)} filing(s) to source_documents")


if __name__ == "__main__":
    main()
