import asyncio
import threading
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from uuid import UUID

import pytest

from app.retrieval import retriever as retriever_module
from app.retrieval.passages import SearchFilters, Section
from app.retrieval.retriever import DocumentRetriever

FILTERS = SearchFilters(tickers=["AAPL"])
SHARED = UUID(int=0)
ONLY_BY_MEANING = [UUID(int=number) for number in range(1, 21)]
ONLY_BY_KEYWORDS = [UUID(int=number) for number in range(101, 121)]


class StandInEngine:
    """Hands out numbered connections, and records which are open."""

    def __init__(self) -> None:
        self.opened = 0
        self.open: set[int] = set()

    @asynccontextmanager
    async def connect(self) -> AsyncIterator[int]:
        self.opened += 1
        connection = self.opened
        self.open.add(connection)
        yield connection
        self.open.remove(connection)


@pytest.fixture
def engine(monkeypatch: pytest.MonkeyPatch) -> StandInEngine:
    """Replace the queries and the embedding model. Loading a passage returns its ID."""
    engine = StandInEngine()
    both_started = asyncio.Barrier(2)

    def embed_question(model: str, question: str) -> list[str]:
        assert threading.current_thread() is not threading.main_thread()
        return [model, question]

    async def search_by_meaning(
        connection: int, embedding: list[str], searches: Sequence[SearchFilters]
    ) -> list[list[UUID]]:
        assert (embedding, searches) == (["model", "Why?"], [FILTERS])
        await both_started.wait()
        assert len(engine.open) == 2
        return [[*ONLY_BY_MEANING, SHARED]]

    async def search_by_keywords(
        connection: int, question: str, filters: SearchFilters
    ) -> list[UUID]:
        assert (question, filters) == ("Why?", FILTERS)
        await both_started.wait()
        return [*ONLY_BY_KEYWORDS, SHARED]

    async def load_passages(connection: int, chunk_ids: Sequence[UUID]) -> list[UUID]:
        assert engine.open == {connection}
        return list(chunk_ids)

    for stand_in in (embed_question, search_by_meaning, search_by_keywords, load_passages):
        monkeypatch.setattr(retriever_module, stand_in.__name__, stand_in)
    return engine


def search(engine: StandInEngine, **options: int) -> list[UUID]:
    async def run() -> list[UUID]:
        # If the searches ran one after the other, the first would wait for the second forever.
        async with asyncio.timeout(5):
            return await DocumentRetriever(engine, "model").search("Why?", FILTERS, **options)

    return asyncio.run(run())


def test_search_runs_both_searches_at_once_and_fuses_them(engine: StandInEngine) -> None:
    assert (
        search(engine)
        == [
            SHARED,
            *(
                chunk_id
                for pair in zip(ONLY_BY_MEANING[:5], ONLY_BY_KEYWORDS[:5], strict=True)
                for chunk_id in pair
            ),
        ][:10]
    )
    assert engine.open == set()


def test_search_returns_as_many_passages_as_asked(engine: StandInEngine) -> None:
    assert search(engine, limit=3) == [SHARED, ONLY_BY_MEANING[0], ONLY_BY_KEYWORDS[0]]


class StandInRankings:
    """Finds ten chunks in each filing, numbered from 1000 times its place in the list."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, *filings: tuple[str, int]) -> None:
        self.filings = filings
        self.searched: list[SearchFilters] = []
        self.embedded = 0
        for name in (
            "find_filings",
            "embed_question",
            "search_by_meaning",
            "search_by_keywords",
            "load_passages",
        ):
            monkeypatch.setattr(retriever_module, name, getattr(self, name))

    async def find_filings(
        self, connection: int, filters: SearchFilters
    ) -> Sequence[tuple[str, int]]:
        return self.filings

    def embed_question(self, model: str, question: str) -> list[str]:
        self.embedded += 1
        return [question]

    async def search_by_meaning(
        self, connection: int, embedding: list[str], searches: Sequence[SearchFilters]
    ) -> list[list[UUID]]:
        return [self.find_chunks(filters) for filters in searches]

    def find_chunks(self, filters: SearchFilters) -> list[UUID]:
        self.searched.append(filters)
        if len(filters.tickers) != 1:
            return [UUID(int=number) for number in range(1, 51)]
        place = self.filings.index((filters.tickers[0], filters.fiscal_years[0])) + 1
        return [UUID(int=place * 1000 + number) for number in range(10)]

    async def search_by_keywords(
        self, connection: int, question: str, filters: SearchFilters
    ) -> list[UUID]:
        return []

    async def load_passages(self, connection: int, chunk_ids: Sequence[UUID]) -> list[int]:
        return [chunk_id.int for chunk_id in chunk_ids]


def search_each(filters: SearchFilters) -> tuple[list[int], StandInEngine]:
    engine = StandInEngine()
    retriever = DocumentRetriever(engine, "model")
    return asyncio.run(retriever.search_each_filing("Why?", filters)), engine


def test_searches_each_filing_alone_and_puts_the_best_of_each_first(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rankings = StandInRankings(monkeypatch, ("AAPL", 2024), ("AAPL", 2025), ("NVDA", 2025))
    filters = SearchFilters(["AAPL", "NVDA"], section=Section.BUSINESS)
    found, engine = search_each(filters)
    assert found == [1000, 2000, 3000, 1001, 2001, 3001, 1002, 2002, 3002]
    assert rankings.searched == [
        SearchFilters(["AAPL"], [2024], Section.BUSINESS),
        SearchFilters(["AAPL"], [2025], Section.BUSINESS),
        SearchFilters(["NVDA"], [2025], Section.BUSINESS),
    ]
    # However many filings there are: one to list them, one for each search, and one to load.
    assert engine.opened == 4
    assert rankings.embedded == 1


def test_one_filing_gives_at_most_five_passages(monkeypatch: pytest.MonkeyPatch) -> None:
    StandInRankings(monkeypatch, ("AAPL", 2025))
    assert search_each(SearchFilters(["AAPL"], [2025]))[0] == [1000, 1001, 1002, 1003, 1004]


def test_ten_filings_give_one_passage_each(monkeypatch: pytest.MonkeyPatch) -> None:
    filings = [(ticker, year) for ticker in ("AAPL", "NVDA") for year in range(2021, 2026)]
    StandInRankings(monkeypatch, *filings)
    found, _ = search_each(SearchFilters(["AAPL", "NVDA"]))
    assert found == [place * 1000 for place in range(1, 11)]


def test_more_filings_than_passages_are_searched_together(monkeypatch: pytest.MonkeyPatch) -> None:
    rankings = StandInRankings(monkeypatch, *(("AAPL", year) for year in range(2015, 2026)))
    assert search_each(SearchFilters())[0] == list(range(1, 11))
    assert rankings.searched == [SearchFilters()]


def test_finds_nothing_when_no_filing_matches(monkeypatch: pytest.MonkeyPatch) -> None:
    rankings = StandInRankings(monkeypatch)
    assert search_each(SearchFilters(["TSLA"]))[0] == []
    assert rankings.searched == []
