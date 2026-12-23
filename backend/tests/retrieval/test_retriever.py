import asyncio
import threading
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from uuid import UUID

import pytest

from app.retrieval import retriever as retriever_module
from app.retrieval.passages import SearchFilters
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
        connection: int, embedding: list[str], filters: SearchFilters
    ) -> list[UUID]:
        assert (embedding, filters) == (["model", "Why?"], FILTERS)
        await both_started.wait()
        assert len(engine.open) == 2
        return [*ONLY_BY_MEANING, SHARED]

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
