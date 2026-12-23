import json
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy.dialects import postgresql

from ingest.load_documents import read_documents, upsert_document

FILING = {
    "ticker": "NVDA",
    "cik": "0001045810",
    "form": "10-K",
    "filing_date": "2025-02-26",
    "report_date": "2025-01-26",
    "accession_number": "0001045810-25-000023",
    "primary_document": "nvda-20250126.htm",
    "source_url": "https://www.sec.gov/nvda-20250126.htm",
    "local_path": "2025/nvda.md",
}


def write_corpus(folder: Path, markdown: str) -> None:
    (folder / "2025").mkdir()
    (folder / FILING["local_path"]).write_text(markdown, encoding="utf-8")
    (folder / "manifest.json").write_text(json.dumps({"filings": [FILING]}), encoding="utf-8")


def test_builds_a_row_from_the_manifest_and_file(tmp_path: Path) -> None:
    write_corpus(tmp_path, "R&D – 10%")
    assert read_documents(tmp_path) == [
        {
            "ticker": "NVDA",
            "company": "NVIDIA Corporation",
            "form": "10-K",
            "fiscal_year": 2025,
            "report_date": date(2025, 1, 26),
            "filing_date": date(2025, 2, 26),
            "accession_number": "0001045810-25-000023",
            "source_url": "https://www.sec.gov/nvda-20250126.htm",
            "markdown": "R&D – 10%",
        }
    ]


def test_rejects_an_empty_file(tmp_path: Path) -> None:
    write_corpus(tmp_path, "\n")
    with pytest.raises(ValueError, match="nvda.md is empty"):
        read_documents(tmp_path)


def test_reloading_updates_the_text_but_keeps_the_id(tmp_path: Path) -> None:
    write_corpus(tmp_path, "text")
    sql = str(upsert_document(read_documents(tmp_path)[0]).compile(dialect=postgresql.dialect()))
    updates = sql.split("ON CONFLICT (accession_number) DO UPDATE SET ")[1]
    updated_columns = {part.split(" = ")[0].strip() for part in updates.split(",")}
    assert "markdown" in updated_columns
    assert not updated_columns & {"id", "created_at", "accession_number"}
