"""The SQL behind retrieval. The searches return chunk IDs, best match first."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import Select, Text, cast, func, select
from sqlalchemy.dialects.postgresql import TSQUERY
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.orm import aliased

from app.database.models import DocumentChunk, SourceDocument
from app.retrieval.passages import SECTION_ITEMS, SearchFilters, SourcePassage

CANDIDATES = 50

# By default the vector index finds about 40 chunks and only then applies the filters. These
# make it keep looking until there are enough. The "true" limits them to one transaction.
SEARCH_UNTIL_ENOUGH = select(
    func.set_config("hnsw.iterative_scan", "strict_order", True),
    func.set_config("hnsw.ef_search", "100", True),
)

# Tells ts_rank to divide by 1 + log(length), so that long passages do not win by size alone.
ADJUST_FOR_LENGTH = 1


async def search_by_meaning(
    connection: AsyncConnection, embedding: list[float], searches: Sequence[SearchFilters]
) -> list[list[UUID]]:
    """Search once with each of these filters, one after the other."""
    # Once for all of them, because each round trip to the database takes about 0.2 seconds.
    await connection.execute(SEARCH_UNTIL_ENOUGH)
    return [
        list(await connection.scalars(build_semantic_search(embedding, filters)))
        for filters in searches
    ]


async def search_by_keywords(
    connection: AsyncConnection, question: str, filters: SearchFilters
) -> list[UUID]:
    """Find chunks with any of the question's words. Common words alone find nothing."""
    return list(await connection.scalars(build_keyword_search(question, filters)))


async def find_filings(
    connection: AsyncConnection, filters: SearchFilters
) -> list[tuple[str, int]]:
    """Return the ticker and fiscal year of each filing that the filters allow."""
    return [
        (row.ticker, row.fiscal_year) for row in await connection.execute(build_filings(filters))
    ]


async def load_passages(
    connection: AsyncConnection, chunk_ids: Sequence[UUID]
) -> list[SourcePassage]:
    """Load the passages in the order of their IDs."""
    query = select_passages().where(DocumentChunk.id.in_(chunk_ids))
    passages = {passage.chunk_id: passage for passage in await read_passages(connection, query)}
    return [passages[chunk_id] for chunk_id in chunk_ids]


async def load_neighbours(connection: AsyncConnection, chunk_id: UUID) -> list[SourcePassage]:
    """Load the passages just before and after this one, in reading order."""
    return await read_passages(connection, build_neighbours(chunk_id))


async def read_passages(connection: AsyncConnection, query: Select) -> list[SourcePassage]:
    return [SourcePassage(**row) for row in (await connection.execute(query)).mappings()]


def build_semantic_search(embedding: list[float], filters: SearchFilters) -> Select[tuple[UUID]]:
    # Only the distance: sorting by anything else as well could bypass the vector index.
    return select_chunk_ids(filters).order_by(DocumentChunk.embedding.cosine_distance(embedding))


def build_keyword_search(question: str, filters: SearchFilters) -> Select[tuple[UUID]]:
    # Postgres would require every word of the question, which few passages contain. Joining
    # the words with "or" finds passages with any of them, and the ranking sorts them.
    every_word = func.plainto_tsquery("english", question)
    any_word = cast(func.replace(cast(every_word, Text), "&", "|"), TSQUERY)
    rank = func.ts_rank(DocumentChunk.search_vector, any_word, ADJUST_FOR_LENGTH)
    return (
        select_chunk_ids(filters)
        .where(DocumentChunk.search_vector.op("@@")(any_word))
        # Equal ranks are common. A fixed order for them keeps results repeatable.
        .order_by(rank.desc(), DocumentChunk.document_id, DocumentChunk.chunk_index)
    )


def select_chunk_ids(filters: SearchFilters) -> Select[tuple[UUID]]:
    query = (
        select(DocumentChunk.id)
        .join(SourceDocument, SourceDocument.id == DocumentChunk.document_id)
        .limit(CANDIDATES)
    )
    query = filter_filings(query, filters)
    if filters.section:
        item = DocumentChunk.chunk_metadata["item"].astext
        query = query.where(item.in_(SECTION_ITEMS[filters.section]))
    return query


def filter_filings(query: Select, filters: SearchFilters) -> Select:
    if filters.tickers:
        query = query.where(SourceDocument.ticker.in_(filters.tickers))
    if filters.fiscal_years:
        query = query.where(SourceDocument.fiscal_year.in_(filters.fiscal_years))
    return query


def build_filings(filters: SearchFilters) -> Select[tuple[str, int]]:
    query = select(SourceDocument.ticker, SourceDocument.fiscal_year)
    return filter_filings(query, filters).order_by(
        SourceDocument.ticker, SourceDocument.fiscal_year
    )


def build_neighbours(chunk_id: UUID) -> Select:
    chunk = aliased(DocumentChunk)
    return (
        select_passages()
        .join(chunk, chunk.document_id == DocumentChunk.document_id)
        .where(
            chunk.id == chunk_id,
            DocumentChunk.chunk_index.in_([chunk.chunk_index - 1, chunk.chunk_index + 1]),
        )
        .order_by(DocumentChunk.chunk_index)
    )


def select_passages() -> Select:
    """Select the fields of SourcePassage."""
    return select(
        DocumentChunk.id.label("chunk_id"),
        SourceDocument.ticker,
        SourceDocument.company,
        SourceDocument.form,
        SourceDocument.fiscal_year,
        SourceDocument.filing_date,
        DocumentChunk.page,
        DocumentChunk.section,
        DocumentChunk.content.label("text"),
        SourceDocument.source_url,
    ).join(SourceDocument, SourceDocument.id == DocumentChunk.document_id)
