"""Split the parsed filings in data/parsed/ into chunks, and report on the result.

This is a dry run: it embeds nothing and does not touch the database. Run from backend/ with:
    uv run ingest/load_chunks.py                                        # all filings
    uv run ingest/load_chunks.py --ticker AAPL --year 2025              # one filing
    uv run ingest/load_chunks.py --ticker AAPL --year 2025 --chunk 91   # one chunk in full

Add --save to also embed the chunks and write them to document_chunks, in the database in
DATABASE_URL. This replaces the filing's old chunks, or with --chunk only that one.
"""

import argparse
import json
from collections import Counter
from datetime import date
from pathlib import Path
from time import perf_counter
from typing import Any

from docling_core.transforms.chunker.tokenizer.base import BaseTokenizer
from docling_core.transforms.chunker.tokenizer.huggingface import HuggingFaceTokenizer
from docling_core.types.doc import DoclingDocument
from fastembed import TextEmbedding
from sqlalchemy import create_engine, delete, insert, select
from sqlalchemy.orm import Session

from app.config import settings
from app.database.models import DocumentChunk, SourceDocument
from app.retrieval.embeddings import BATCH_SIZE, embed_passages, load_model
from ingest.chunking import SPECIAL_TOKENS, Chunk, ChunkedFiling, chunk_filing
from ingest.load_documents import COMPANIES

PARSED_DIR = Path(__file__).resolve().parents[2] / "data" / "parsed"

# The embedding model silently cuts off anything longer.
MODEL_LIMIT = 512
TOKEN_SIZES = [(0, 99), (100, 199), (200, 299), (300, 399), (400, MODEL_LIMIT)]


def main() -> None:
    parser = argparse.ArgumentParser(description="Split the parsed filings into chunks.")
    parser.add_argument("--ticker", type=str.upper, choices=COMPANIES)
    parser.add_argument("--year", type=int, help="fiscal year")
    parser.add_argument("--chunk", type=int, help="only this chunk; needs --ticker and --year")
    parser.add_argument("--save", action="store_true", help="embed and write to the database")
    args = parser.parse_args()
    if args.chunk is not None and not (args.ticker and args.year):
        parser.error("--chunk needs --ticker and --year")

    manifest = json.loads((PARSED_DIR / "manifest.json").read_text(encoding="utf-8"))
    filings = select_filings(manifest["filings"], args.ticker, args.year)
    if not filings:
        parser.error("no filing matches --ticker and --year")

    tokenizer = load_tokenizer()
    if args.save:
        model = load_model()
        engine = create_engine(settings.database_url.get_secret_value())
    total = 0
    for filing in filings:
        document = DoclingDocument.load_from_json(PARSED_DIR / filing["local_path"])
        result = chunk_filing(document, build_context(filing), tokenizer)
        chunks = dict(enumerate(result.chunks))
        if args.chunk is None:
            print_summary(filing, result)
        elif args.chunk in chunks:
            chunks = {args.chunk: chunks[args.chunk]}
            print_chunk(filing, args.chunk, chunks[args.chunk])
        else:
            parser.error(f"--chunk must be from 0 to {len(chunks) - 1}")

        if args.save:
            started = perf_counter()
            rows = build_embedded_rows(filing, chunks, model)
            embedded = perf_counter()
            # One transaction, so a failure leaves the filing's old chunks in place.
            with Session(engine) as session, session.begin():
                save_chunks(session, filing["accession_number"], rows, args.chunk)
            print(
                f"Saved {len(rows)} chunk(s) of {filing['ticker']} {get_fiscal_year(filing)}: "
                f"embedding took {embedded - started:.1f} s, "
                f"saving {perf_counter() - embedded:.1f} s",
                flush=True,
            )
        elif args.chunk is None and len(filings) == 1:
            print_details(filing, result.chunks)
        total += len(chunks)
    if len(filings) > 1:
        print(f"Total: {total} chunks")


def select_filings(
    filings: list[dict[str, str]], ticker: str | None, year: int | None
) -> list[dict[str, str]]:
    return [
        filing
        for filing in filings
        if ticker in (None, filing["ticker"]) and year in (None, get_fiscal_year(filing))
    ]


def get_fiscal_year(filing: dict[str, str]) -> int:
    # The same rule as in load_documents.py.
    return date.fromisoformat(filing["report_date"]).year


def load_tokenizer() -> BaseTokenizer:
    return HuggingFaceTokenizer.from_pretrained(
        settings.embedding_model,
        max_tokens=MODEL_LIMIT - SPECIAL_TOKENS,
        # Without this it warns about each long table that is counted before being split.
        model_max_length=1_000_000,
    )


def build_context(filing: dict[str, str]) -> str:
    company = COMPANIES[filing["ticker"]]
    return f"{company} | Fiscal year {get_fiscal_year(filing)} | {filing['form']}"


def build_row(filing: dict[str, str], index: int, chunk: Chunk) -> dict[str, Any]:
    """Return the chunk's row in document_chunks, without its embedding and document ID."""
    return {
        "chunk_index": index,
        "page": chunk.page,
        "section": chunk.section,
        "content": chunk.content,
        "token_count": chunk.token_count,
        "chunk_metadata": {
            "ticker": filing["ticker"],
            "company": COMPANIES[filing["ticker"]],
            "form": filing["form"],
            "fiscal_year": get_fiscal_year(filing),
            "filing_date": filing["filing_date"],
            "accession_number": filing["accession_number"],
            "source_url": filing["source_url"],
            "item": chunk.item,
        },
    }


def build_embedded_rows(
    filing: dict[str, str], chunks: dict[int, Chunk], model: TextEmbedding
) -> list[dict[str, Any]]:
    embeddings = embed_passages(model, [chunk.embedded_text for chunk in chunks.values()])
    rows = []
    for (index, chunk), embedding in zip(chunks.items(), embeddings, strict=True):
        rows.append(build_row(filing, index, chunk) | {"embedding": embedding})
        if len(rows) % BATCH_SIZE == 0 or len(rows) == len(chunks):
            print(f"  embedded {len(rows)} of {len(chunks)}", flush=True)
    return rows


def save_chunks(
    session: Session, accession_number: str, rows: list[dict[str, Any]], only_index: int | None
) -> None:
    """Replace the filing's chunks with these rows, or only the chunk with `only_index`."""
    filing = select(SourceDocument.id).where(SourceDocument.accession_number == accession_number)
    document_id = session.scalars(filing).one()
    old_chunks = delete(DocumentChunk).where(DocumentChunk.document_id == document_id)
    if only_index is not None:
        old_chunks = old_chunks.where(DocumentChunk.chunk_index == only_index)
    session.execute(old_chunks)
    session.execute(insert(DocumentChunk), [row | {"document_id": document_id} for row in rows])


def print_summary(filing: dict[str, str], result: ChunkedFiling) -> None:
    chunks = result.chunks
    skipped = Counter(result.skipped.values())
    print(
        f"{filing['ticker']} {get_fiscal_year(filing)}: {len(chunks)} chunks, "
        f"largest {max(chunk.token_count for chunk in chunks)} tokens, "
        f"{sum(chunk.page is None for chunk in chunks)} without a page\n"
        f"  split: tables ({result.split_tables}), paragraphs ({result.split_paragraphs})\n"
        f"  skipped: {', '.join(f'{reason} ({count})' for reason, count in skipped.items())}"
    )


def print_details(filing: dict[str, str], chunks: list[Chunk]) -> None:
    print("  tokens per chunk:")
    for low, high in TOKEN_SIZES:
        print(f"    {low}-{high}: {sum(low <= c.token_count <= high for c in chunks)} chunks")
    for quarter in (1, 2, 3):
        index = len(chunks) * quarter // 4
        print_chunk(filing, index, chunks[index])


def print_chunk(filing: dict[str, str], index: int, chunk: Chunk) -> None:
    row = build_row(filing, index, chunk)
    print(f"\n=== Chunk {index} ===")
    for name in ("page", "section", "token_count", "chunk_metadata"):
        print(f"{name}: {row[name]}")
    print(f"--- embedded text ---\n{chunk.embedded_text}")


if __name__ == "__main__":
    main()
