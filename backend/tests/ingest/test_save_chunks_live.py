"""These tests write to the live database, but roll everything back."""

from collections.abc import Iterator
from datetime import date

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.exc import IntegrityError, NoResultFound
from sqlalchemy.orm import Session

from app.config import settings
from app.database.models import DocumentChunk, SourceDocument
from ingest.load_chunks import save_chunks

pytestmark = pytest.mark.integration


@pytest.fixture
def session() -> Iterator[Session]:
    engine = create_engine(settings.database_url.get_secret_value())
    with Session(engine) as session:
        session.add_all([build_document("test-1"), build_document("test-2")])
        session.flush()
        yield session
        session.rollback()
    engine.dispose()


def build_document(accession_number: str) -> SourceDocument:
    return SourceDocument(
        ticker="TEST",
        company="Test Inc.",
        form="10-K",
        fiscal_year=2025,
        report_date=date(2025, 9, 27),
        filing_date=date(2025, 10, 31),
        accession_number=accession_number,
        source_url="https://example.com",
        markdown="Test.",
    )


def build_test_row(index: int, content: str) -> dict:
    return {
        "chunk_index": index,
        "page": 23,
        "section": "PART II > Item 7. MD&A",
        "content": content,
        "token_count": 5,
        "chunk_metadata": {"ticker": "TEST", "item": "7"},
        "embedding": [1.0] + [0.0] * (settings.embedding_dimensions - 1),
    }


def read_chunks(session: Session, accession_number: str) -> list[tuple[int, str]]:
    query = (
        select(DocumentChunk.chunk_index, DocumentChunk.content)
        .join(SourceDocument, SourceDocument.id == DocumentChunk.document_id)
        .where(SourceDocument.accession_number == accession_number)
        .order_by(DocumentChunk.chunk_index)
    )
    return [tuple(row) for row in session.execute(query)]


def test_saves_every_column_and_fills_the_search_vector(session: Session) -> None:
    row = build_test_row(0, "Net sales increased.")
    save_chunks(session, "test-1", [row], None)
    query = select(DocumentChunk).where(DocumentChunk.chunk_metadata["ticker"].astext == "TEST")
    chunk = session.scalars(query).one()
    saved = {name: getattr(chunk, name) for name in row}
    assert saved | {"embedding": list(saved["embedding"])} == row
    question = func.plainto_tsquery("english", "sales increase")
    assert session.scalar(
        select(DocumentChunk.search_vector.op("@@")(question)).where(DocumentChunk.id == chunk.id)
    )


def test_saving_a_filing_again_replaces_only_its_own_chunks(session: Session) -> None:
    save_chunks(session, "test-2", [build_test_row(0, "Other filing.")], None)
    save_chunks(session, "test-1", [build_test_row(n, "Old.") for n in range(3)], None)
    save_chunks(session, "test-1", [build_test_row(n, "New.") for n in range(2)], None)
    assert read_chunks(session, "test-1") == [(0, "New."), (1, "New.")]
    assert read_chunks(session, "test-2") == [(0, "Other filing.")]


def test_saving_one_chunk_again_keeps_the_others(session: Session) -> None:
    save_chunks(session, "test-1", [build_test_row(n, "Old.") for n in range(3)], None)
    save_chunks(session, "test-1", [build_test_row(1, "New.")], 1)
    assert read_chunks(session, "test-1") == [(0, "Old."), (1, "New."), (2, "Old.")]


def test_a_failed_save_keeps_the_old_chunks(session: Session) -> None:
    save_chunks(session, "test-1", [build_test_row(0, "Old.")], None)
    twice = [build_test_row(0, "New."), build_test_row(0, "New.")]
    with pytest.raises(IntegrityError), session.begin_nested():
        save_chunks(session, "test-1", twice, None)
    assert read_chunks(session, "test-1") == [(0, "Old.")]


def test_fails_if_the_filing_is_not_loaded(session: Session) -> None:
    with pytest.raises(NoResultFound):
        save_chunks(session, "test-3", [build_test_row(0, "Text.")], None)
