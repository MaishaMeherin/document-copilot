from dataclasses import replace

import pytest

from app.database.models import DocumentChunk
from ingest import load_chunks
from ingest.chunking import Chunk
from ingest.load_chunks import (
    build_context,
    build_embedded_rows,
    build_row,
    select_filings,
)

FILING = {
    "ticker": "NVDA",
    "cik": "0001045810",
    "form": "10-K",
    "filing_date": "2025-02-26",
    "report_date": "2025-01-26",
    "accession_number": "0001045810-25-000023",
    "source_url": "https://www.sec.gov/nvda-20250126.htm",
    "local_path": "2025/nvda.json",
}
CHUNK = Chunk(
    content="Revenue grew.",
    headings=("PART II", "Item 7. MD&A", "Revenue"),
    page=38,
    sources=("#/texts/1",),
    embedded_text="NVIDIA Corporation | Fiscal year 2025 | 10-K\nRevenue grew.",
    token_count=15,
)


def test_builds_the_context_line() -> None:
    assert build_context(FILING) == "NVIDIA Corporation | Fiscal year 2025 | 10-K"


def test_builds_a_row_with_metadata_for_filtering() -> None:
    assert build_row(FILING, 4, CHUNK) == {
        "chunk_index": 4,
        "page": 38,
        "section": "PART II > Item 7. MD&A > Revenue",
        "content": "Revenue grew.",
        "token_count": 15,
        "chunk_metadata": {
            "ticker": "NVDA",
            "company": "NVIDIA Corporation",
            "form": "10-K",
            "fiscal_year": 2025,
            "filing_date": "2025-02-26",
            "accession_number": "0001045810-25-000023",
            "source_url": "https://www.sec.gov/nvda-20250126.htm",
            "item": "7",
        },
    }


def test_a_row_only_lacks_the_columns_that_saving_adds() -> None:
    columns = set(DocumentChunk.__mapper__.column_attrs.keys())
    missing = columns - build_row(FILING, 0, CHUNK).keys()
    assert missing == {"id", "document_id", "embedding", "search_vector"}


def test_embeds_the_context_and_headings_with_each_chunk(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(load_chunks, "embed_passages", lambda _, texts: [[t] for t in texts])
    other = replace(CHUNK, content="Costs grew.", embedded_text="Costs with headings")
    rows = build_embedded_rows(FILING, {4: CHUNK, 9: other}, model=None)
    assert rows == [
        build_row(FILING, 4, CHUNK) | {"embedding": [CHUNK.embedded_text]},
        build_row(FILING, 9, other) | {"embedding": ["Costs with headings"]},
    ]


def test_prints_progress_after_each_batch_and_at_the_end(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(load_chunks, "embed_passages", lambda _, texts: [[t] for t in texts])
    monkeypatch.setattr(load_chunks, "BATCH_SIZE", 2)
    build_embedded_rows(FILING, dict.fromkeys(range(5), CHUNK), model=None)
    assert capsys.readouterr().out.splitlines() == [
        "  embedded 2 of 5",
        "  embedded 4 of 5",
        "  embedded 5 of 5",
    ]


def test_selects_filings_by_ticker_and_year() -> None:
    older = FILING | {"report_date": "2024-01-28"}
    apple = FILING | {"ticker": "AAPL", "report_date": "2025-09-27"}
    filings = [FILING, older, apple]
    assert select_filings(filings, None, None) == filings
    assert select_filings(filings, "NVDA", None) == [FILING, older]
    assert select_filings(filings, None, 2025) == [FILING, apple]
    assert select_filings(filings, "NVDA", 2024) == [older]
