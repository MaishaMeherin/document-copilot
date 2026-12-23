"""These tests read the live database and change nothing. They expect all 25 filings."""

import asyncio
from collections.abc import Iterator
from datetime import date
from uuid import UUID

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine

from app.database.engine import create_search_engine
from app.database.models import DocumentChunk, SourceDocument
from app.retrieval.embeddings import load_model
from app.retrieval.passages import SearchFilters
from app.retrieval.retriever import DocumentRetriever

pytestmark = pytest.mark.integration

IPHONE_QUESTION = "Why did iPhone net sales increase in 2025?"
APPLE_2025 = SearchFilters(tickers=["AAPL"], fiscal_years=[2025])


@pytest.fixture(scope="module")
def runner() -> Iterator[asyncio.Runner]:
    with asyncio.Runner() as runner:
        yield runner


@pytest.fixture(scope="module")
def engine(runner: asyncio.Runner) -> Iterator[AsyncEngine]:
    engine = create_search_engine()
    yield engine
    runner.run(engine.dispose())


@pytest.fixture(scope="module")
def retriever(engine: AsyncEngine) -> DocumentRetriever:
    return DocumentRetriever(engine, load_model())


@pytest.fixture(scope="module")
def apple_2025_chunks(runner: asyncio.Runner, engine: AsyncEngine) -> list[UUID]:
    """The IDs of the filing's chunks, in reading order."""

    async def run() -> list[UUID]:
        query = (
            select(DocumentChunk.id)
            .join(SourceDocument, SourceDocument.id == DocumentChunk.document_id)
            .where(SourceDocument.ticker == "AAPL", SourceDocument.fiscal_year == 2025)
            .order_by(DocumentChunk.chunk_index)
        )
        async with engine.connect() as connection:
            return list(await connection.scalars(query))

    return runner.run(run())


def test_search_returns_complete_passages(
    runner: asyncio.Runner, retriever: DocumentRetriever
) -> None:
    passages = runner.run(retriever.search(IPHONE_QUESTION, APPLE_2025))
    assert len({passage.chunk_id for passage in passages}) == 10
    best = passages[0]
    assert best.text.startswith("iPhone net sales increased during 2025")
    assert (best.ticker, best.company, best.fiscal_year) == ("AAPL", "Apple Inc.", 2025)
    assert (best.page, best.filing_date) == (23, date(2025, 10, 31))
    assert "Item 7." in best.section
    assert best.source_url.startswith("https://www.sec.gov/Archives/edgar/data/320193/")


def test_search_without_filters_finds_the_same_answer(
    runner: asyncio.Runner, retriever: DocumentRetriever
) -> None:
    passages = runner.run(retriever.search(IPHONE_QUESTION, SearchFilters(), limit=5))
    assert len(passages) == 5
    assert (passages[0].ticker, passages[0].fiscal_year, passages[0].page) == ("AAPL", 2025, 23)


def test_reads_the_chunks_just_before_and_after(
    runner: asyncio.Runner, retriever: DocumentRetriever, apple_2025_chunks: list[UUID]
) -> None:
    def read_around(index: int) -> list[UUID]:
        passages = runner.run(retriever.read_surrounding(apple_2025_chunks[index]))
        return [passage.chunk_id for passage in passages]

    assert read_around(91) == [apple_2025_chunks[90], apple_2025_chunks[92]]
    # The first and last chunks have one neighbour, and none from another filing.
    assert read_around(0) == [apple_2025_chunks[1]]
    assert read_around(-1) == [apple_2025_chunks[-2]]


def test_a_question_about_five_years_gets_passages_from_each(
    runner: asyncio.Runner, retriever: DocumentRetriever
) -> None:
    question = "AWS operating income by segment"
    amazon = SearchFilters(tickers=["AMZN"])
    passages = runner.run(retriever.search_each_filing(question, amazon))
    assert [passage.fiscal_year for passage in passages] == [2021, 2022, 2023, 2024, 2025] * 2
    # The best for each year is the same as when that filing is searched alone.
    only_2023 = SearchFilters(tickers=["AMZN"], fiscal_years=[2023])
    [best] = runner.run(retriever.search(question, only_2023, limit=1))
    assert passages[2] == best
