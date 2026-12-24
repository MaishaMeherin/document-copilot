import asyncio
from collections.abc import Sequence
from dataclasses import replace
from itertools import zip_longest
from typing import Annotated
from uuid import UUID

from fastapi import Depends, Request
from fastembed import TextEmbedding
from sqlalchemy.ext.asyncio import AsyncEngine

from app.retrieval.embeddings import embed_question
from app.retrieval.fusion import reciprocal_rank_fusion
from app.retrieval.passages import SearchFilters, SourcePassage
from app.retrieval.queries import (
    find_filings,
    load_neighbours,
    load_passages,
    search_by_keywords,
    search_by_meaning,
)


class DocumentRetriever:
    """Finds passages in the filings. Keep one for as long as the program runs."""

    def __init__(self, engine: AsyncEngine, model: TextEmbedding) -> None:
        self._engine = engine
        self._model = model

    async def search(
        self, question: str, filters: SearchFilters, limit: int = 10
    ) -> list[SourcePassage]:
        """Return the best passages from both searches combined, best first."""
        [ranking] = await self._rank(question, [filters])
        return await self._load(ranking[:limit])

    async def search_each_filing(
        self, question: str, filters: SearchFilters, limit: int = 10, per_filing: int = 5
    ) -> list[SourcePassage]:
        """Search each filing that the filters allow on its own, so that none crowds out another.

        The best passage of every filing comes first, then every second best, and so on. If there
        are more filings than passages to return, they are searched together instead.
        """
        async with self._engine.connect() as connection:
            filings = await find_filings(connection, filters)
        if not filings:
            return []
        if len(filings) > limit:
            return await self.search(question, filters, limit)
        rankings = await self._rank(
            question,
            [replace(filters, tickers=[ticker], fiscal_years=[year]) for ticker, year in filings],
        )
        count = min(per_filing, limit // len(filings))
        places = zip_longest(*(ranking[:count] for ranking in rankings))
        return await self._load([chunk_id for place in places for chunk_id in place if chunk_id])

    async def read_surrounding(self, chunk_id: UUID) -> list[SourcePassage]:
        """Return the passages just before and after this one in its filing, without it."""
        async with self._engine.connect() as connection:
            return await load_neighbours(connection, chunk_id)

    async def _load(self, chunk_ids: Sequence[UUID]) -> list[SourcePassage]:
        async with self._engine.connect() as connection:
            return await load_passages(connection, chunk_ids)

    async def _rank(self, question: str, searches: Sequence[SearchFilters]) -> list[list[UUID]]:
        """Run both searches with each of these filters, and combine the two for each."""
        by_meaning, by_keywords = await asyncio.gather(
            self._search_by_meaning(question, searches),
            self._search_by_keywords(question, searches),
        )
        return [reciprocal_rank_fusion(pair) for pair in zip(by_meaning, by_keywords, strict=True)]

    # Each kind of search has its own connection, because a connection runs one query at a time.
    # It is used for all the filters, because the database allows few connections.

    async def _search_by_meaning(
        self, question: str, searches: Sequence[SearchFilters]
    ) -> list[list[UUID]]:
        # Embedding is CPU-bound, so a worker thread keeps other requests moving.
        embedding = await asyncio.to_thread(embed_question, self._model, question)
        async with self._engine.connect() as connection:
            return await search_by_meaning(connection, embedding, searches)

    async def _search_by_keywords(
        self, question: str, searches: Sequence[SearchFilters]
    ) -> list[list[UUID]]:
        async with self._engine.connect() as connection:
            return [await search_by_keywords(connection, question, each) for each in searches]


def get_retriever(request: Request) -> DocumentRetriever:
    return request.app.state.retriever


Retriever = Annotated[DocumentRetriever, Depends(get_retriever)]
