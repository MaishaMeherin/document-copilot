from sqlalchemy import Table, UniqueConstraint
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateIndex, CreateTable

from app.config import settings
from app.database.models import Base, ChatMessage, DocumentChunk, MessageCitation, SourceDocument


def unique_columns(table: Table) -> set[tuple[str, ...]]:
    return {
        tuple(column.name for column in constraint.columns)
        for constraint in table.constraints
        if isinstance(constraint, UniqueConstraint)
    }


def test_reingesting_cannot_create_duplicates() -> None:
    assert ("accession_number",) in unique_columns(SourceDocument.__table__)
    assert ("document_id", "chunk_index") in unique_columns(DocumentChunk.__table__)


def test_chunk_columns_match_the_embedding_model_and_search() -> None:
    ddl = str(CreateTable(DocumentChunk.__table__).compile(dialect=postgresql.dialect()))
    assert f"embedding VECTOR({settings.embedding_dimensions}) NOT NULL" in ddl
    assert "GENERATED ALWAYS AS (to_tsvector('english', content)) STORED" in ddl


def test_chunks_are_indexed_for_both_searches() -> None:
    indexes = {
        str(CreateIndex(index).compile(dialect=postgresql.dialect()))
        for index in DocumentChunk.__table__.indexes
    }
    assert indexes == {
        "CREATE INDEX ix_document_chunks_search_vector ON document_chunks "
        "USING gin (search_vector)",
        "CREATE INDEX ix_document_chunks_embedding ON document_chunks "
        "USING hnsw (embedding vector_cosine_ops)",
    }


def test_messages_and_citations_keep_one_order() -> None:
    assert ("thread_id", "position") in unique_columns(ChatMessage.__table__)
    assert ("message_id", "position") in unique_columns(MessageCitation.__table__)


def test_deletes_cascade_except_for_cited_chunks() -> None:
    rules = {
        f"{table.name}.{key.parent.name}": key.ondelete
        for table in Base.metadata.tables.values()
        for key in table.foreign_keys
    }
    assert rules == {
        "document_chunks.document_id": "CASCADE",
        "chat_threads.user_id": "CASCADE",
        "chat_messages.thread_id": "CASCADE",
        "message_citations.message_id": "CASCADE",
        "message_citations.chunk_id": "RESTRICT",
    }
