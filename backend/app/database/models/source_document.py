from datetime import date, datetime
from uuid import UUID

from sqlalchemy import DateTime, text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.models.base import Base


class SourceDocument(Base):
    """One SEC filing."""

    __tablename__ = "source_documents"

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))
    ticker: Mapped[str]
    company: Mapped[str]
    form: Mapped[str]
    fiscal_year: Mapped[int]
    # Last day of the period covered, which can fall in a different calendar year from filing_date.
    report_date: Mapped[date]
    filing_date: Mapped[date]
    # The SEC's own ID for a filing. Unique, so ingesting a filing twice cannot duplicate it.
    accession_number: Mapped[str] = mapped_column(unique=True)
    source_url: Mapped[str]
    markdown: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
