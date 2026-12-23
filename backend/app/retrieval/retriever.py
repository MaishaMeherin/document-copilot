import asyncio
from uuid import UUID

from fastembed import TextEmbedding
from sqlalchemy.ext.asyncio import AsyncEngine

from app.retrieval.embeddings import embed_question
from app.retrieval.fusion import reciprocal_rank_fusion
from app.retrieval.passages import SearchFilters, SourcePassage
from app.retrieval.queries import (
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
        rankings = await asyncio.gather(
            self._search_by_meaning(question, filters),
            self._search_by_keywords(question, filters),
        )
        best = reciprocal_rank_fusion(rankings)[:limit]
        async with self._engine.connect() as connection:
            return await load_passages(connection, best)

    async def read_surrounding(self, chunk_id: UUID) -> list[SourcePassage]:
        """Return the passages just before and after this one in its filing, without it."""
        async with self._engine.connect() as connection:
            return await load_neighbours(connection, chunk_id)

    # Each search has its own connection, because a connection runs one query at a time.

    async def _search_by_meaning(self, question: str, filters: SearchFilters) -> list[UUID]:
        # Embedding is CPU-bound, so a worker thread keeps other requests moving.
        embedding = await asyncio.to_thread(embed_question, self._model, question)
        async with self._engine.connect() as connection:
            return await search_by_meaning(connection, embedding, filters)

    async def _search_by_keywords(self, question: str, filters: SearchFilters) -> list[UUID]:
        async with self._engine.connect() as connection:
            return await search_by_keywords(connection, question, filters)
