"""These tests read the live database and change nothing. They expect all 25 filings."""

import asyncio
from collections.abc import Awaitable, Callable, Iterator
from uuid import UUID

import pytest
from fastembed import TextEmbedding
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.database.engine import create_search_engine
from app.retrieval.embeddings import embed_question, load_model
from app.retrieval.passages import SearchFilters, Section, SourcePassage
from app.retrieval.queries import (
    CANDIDATES,
    load_passages,
    search_by_keywords,
    search_by_meaning,
)

pytestmark = pytest.mark.integration

IPHONE_QUESTION = "Why did iPhone net sales increase in 2025?"
APPLE_2025 = SearchFilters(tickers=["AAPL"], fiscal_years=[2025])


type Search = Callable[[AsyncConnection], Awaitable[list[UUID]]]


class Finder:
    """Runs searches on one engine, because opening a connection takes seconds."""

    def __init__(self, runner: asyncio.Runner, engine: AsyncEngine, model: TextEmbedding) -> None:
        self.runner = runner
        self.engine = engine
        self.model = model

    def by_meaning(self, question: str, filters: SearchFilters) -> list[SourcePassage]:
        embedding = embed_question(self.model, question)

        async def search(connection: AsyncConnection) -> list[UUID]:
            [found] = await search_by_meaning(connection, embedding, [filters])
            return found

        return self.find(search)

    def by_keywords(self, question: str, filters: SearchFilters) -> list[SourcePassage]:
        return self.find(lambda connection: search_by_keywords(connection, question, filters))

    def find(self, search: Search) -> list[SourcePassage]:
        async def run() -> list[SourcePassage]:
            async with self.engine.connect() as connection:
                return await load_passages(connection, await search(connection))

        return self.runner.run(run())


@pytest.fixture(scope="module")
def finder() -> Iterator[Finder]:
    engine = create_search_engine()
    with asyncio.Runner() as runner:
        yield Finder(runner, engine, load_model())
        runner.run(engine.dispose())


def test_both_searches_put_the_iphone_paragraph_first(finder: Finder) -> None:
    for passages in (
        finder.by_meaning(IPHONE_QUESTION, APPLE_2025),
        finder.by_keywords(IPHONE_QUESTION, APPLE_2025),
    ):
        assert {(passage.ticker, passage.fiscal_year) for passage in passages} == {("AAPL", 2025)}
        assert passages[0].page == 23
        assert passages[0].text.startswith("iPhone net sales increased during 2025")


@pytest.mark.parametrize(
    "filters",
    [
        SearchFilters(),
        SearchFilters(tickers=["AAPL", "NVDA"]),
        APPLE_2025,
        SearchFilters(section=Section.RISK_FACTORS),
    ],
    ids=["none", "two companies", "one filing", "one section"],
)
def test_filters_do_not_leave_semantic_search_short(finder: Finder, filters: SearchFilters) -> None:
    passages = finder.by_meaning(IPHONE_QUESTION, filters)
    assert len({passage.chunk_id for passage in passages}) == CANDIDATES


def test_financial_statements_are_found_for_nvidia(finder: Finder) -> None:
    filters = SearchFilters(["NVDA"], [2025], Section.FINANCIAL_STATEMENTS)
    passages = finder.by_keywords("total assets", filters)
    assert any("Item 15." in passage.section for passage in passages)


@pytest.mark.parametrize("question", ["third-party suppliers", "Apple's R&D", "a | (b & !c) 'd"])
def test_keyword_search_accepts_punctuation(finder: Finder, question: str) -> None:
    assert finder.by_keywords(question, APPLE_2025)


def test_only_common_words_find_nothing_by_keyword(finder: Finder) -> None:
    assert finder.by_keywords("what is it about", SearchFilters()) == []
