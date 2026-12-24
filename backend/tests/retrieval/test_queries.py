import asyncio
from uuid import UUID

import pytest
from sqlalchemy import Select
from sqlalchemy.dialects.postgresql.base import PGDialect

from app.config import settings
from app.retrieval.passages import SearchFilters, Section
from app.retrieval.queries import (
    SEARCH_UNTIL_ENOUGH,
    build_filings,
    build_keyword_search,
    build_neighbours,
    build_semantic_search,
    search_by_meaning,
)

EMBEDDING = [0.5] * settings.embedding_dimensions


def write_sql(query: Select) -> str:
    """Return the SQL with its values filled in, as Python writes them."""
    # The base dialect, because the psycopg one adds a type cast to every value.
    dialect = PGDialect(paramstyle="pyformat")
    compiled = query.compile(dialect=dialect, compile_kwargs={"render_postcompile": True})
    return str(compiled) % {name: repr(value) for name, value in compiled.params.items()}


def read_conditions(filters: SearchFilters) -> list[str]:
    """Return the conditions that the filters add, after checking both searches add the same."""
    semantic = write_sql(build_semantic_search(EMBEDDING, filters))
    keyword = write_sql(build_keyword_search("Why?", filters))
    _, _, conditions = semantic.partition("WHERE ")
    conditions = conditions.partition("ORDER BY")[0].split(" AND ") if conditions else []
    conditions = [condition.strip() for condition in conditions]
    for condition in conditions:
        assert condition in keyword
    assert keyword.count(" AND ") == len(conditions)
    return conditions


def test_no_filters_means_no_conditions() -> None:
    assert read_conditions(SearchFilters()) == []


def test_each_filter_adds_only_its_own_condition() -> None:
    assert read_conditions(SearchFilters(tickers=["AAPL", "NVDA"])) == [
        "source_documents.ticker IN ('AAPL', 'NVDA')"
    ]
    assert read_conditions(SearchFilters(fiscal_years=[2024, 2025])) == [
        "source_documents.fiscal_year IN (2024, 2025)"
    ]
    assert read_conditions(SearchFilters(section=Section.RISK_FACTORS)) == [
        "(document_chunks.metadata ->> 'item') IN ('1A')"
    ]


def test_filters_combine() -> None:
    filters = SearchFilters(["AAPL"], [2025], Section.MANAGEMENT_DISCUSSION)
    assert read_conditions(filters) == [
        "source_documents.ticker IN ('AAPL')",
        "source_documents.fiscal_year IN (2025)",
        "(document_chunks.metadata ->> 'item') IN ('7')",
    ]


@pytest.mark.parametrize(
    ("section", "items"),
    [
        (Section.BUSINESS, "('1')"),
        (Section.RISK_FACTORS, "('1A')"),
        (Section.MANAGEMENT_DISCUSSION, "('7')"),
        # Item 15 is where NVIDIA puts its statements.
        (Section.FINANCIAL_STATEMENTS, "('8', '15')"),
    ],
)
def test_each_section_covers_its_items(section: Section, items: str) -> None:
    assert read_conditions(SearchFilters(section=section)) == [
        f"(document_chunks.metadata ->> 'item') IN {items}"
    ]


def test_semantic_search_sorts_by_cosine_distance_alone() -> None:
    sql = write_sql(build_semantic_search(EMBEDDING, SearchFilters()))
    _, _, order = sql.partition("ORDER BY ")
    # "<=>" is the only distance that the vector index supports.
    assert " ".join(order.split()) == f"document_chunks.embedding <=> {EMBEDDING} LIMIT 50"


def test_keyword_search_matches_any_word_and_ranks_by_length() -> None:
    sql = write_sql(build_keyword_search("third-party R&D", SearchFilters()))
    any_word = (
        "CAST(replace(CAST(plainto_tsquery('english', 'third-party R&D') AS TEXT), '&', '|') "
        "AS TSQUERY)"
    )
    assert f"document_chunks.search_vector @@ {any_word}" in sql
    _, _, order = sql.partition("ORDER BY ")
    assert " ".join(order.split()) == (
        f"ts_rank(document_chunks.search_vector, {any_word}, 1) DESC, "
        "document_chunks.document_id, document_chunks.chunk_index LIMIT 50"
    )


def test_neighbours_are_one_chunk_away_in_the_same_filing() -> None:
    chunk_id = UUID(int=1)
    sql = " ".join(write_sql(build_neighbours(chunk_id)).split())
    assert sql.endswith(
        "JOIN document_chunks AS document_chunks_1 "
        "ON document_chunks_1.document_id = document_chunks.document_id "
        f"WHERE document_chunks_1.id = {chunk_id!r}::UUID AND document_chunks.chunk_index IN "
        "(document_chunks_1.chunk_index - 1, document_chunks_1.chunk_index + 1) "
        "ORDER BY document_chunks.chunk_index"
    )


def test_lists_the_filings_that_the_filters_allow() -> None:
    # The section does not matter: every filing has all of them.
    sql = " ".join(
        write_sql(build_filings(SearchFilters(["AAPL"], [2025], Section.BUSINESS))).split()
    )
    assert sql == (
        "SELECT source_documents.ticker, source_documents.fiscal_year FROM source_documents "
        "WHERE source_documents.ticker IN ('AAPL') AND source_documents.fiscal_year IN (2025) "
        "ORDER BY source_documents.ticker, source_documents.fiscal_year"
    )
    assert "WHERE" not in write_sql(build_filings(SearchFilters()))


def test_search_by_meaning_sends_the_index_settings_once() -> None:
    sent: list[object] = []

    class StandInConnection:
        async def execute(self, query: object) -> None:
            sent.append(query)

        async def scalars(self, query: object) -> list[int]:
            sent.append(query)
            return [len(sent)]

    searches = [SearchFilters(fiscal_years=[year]) for year in (2023, 2024, 2025)]
    found = asyncio.run(search_by_meaning(StandInConnection(), EMBEDDING, searches))
    assert found == [[2], [3], [4]]
    assert sent[0] is SEARCH_UNTIL_ENOUGH
