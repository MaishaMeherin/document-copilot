"""What a search takes and what it finds."""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel


class Section(StrEnum):
    """The parts of a 10-K that a search can be limited to."""

    BUSINESS = "business"
    RISK_FACTORS = "risk_factors"
    MANAGEMENT_DISCUSSION = "management_discussion"
    FINANCIAL_STATEMENTS = "financial_statements"


SECTION_ITEMS = {
    Section.BUSINESS: ["1"],
    Section.RISK_FACTORS: ["1A"],
    Section.MANAGEMENT_DISCUSSION: ["7"],
    # NVIDIA puts its statements in Item 15, and its Item 8 only refers to them.
    Section.FINANCIAL_STATEMENTS: ["8", "15"],
}


def read_section(text: str) -> Section | None:
    """Return the section that this names, as in "Item 8" or "Risk Factors", if there is one."""
    text = text.strip().lower()
    if item := re.match(r"item\s*(\d+[a-z]?)\b", text):
        items = SECTION_ITEMS.items()
        return next((section for section, own in items if item[1].upper() in own), None)
    name = text.replace(" ", "_")
    return Section(name) if name in set(Section) else None


@dataclass(frozen=True)
class SearchFilters:
    """Limits a search to matching filings and sections. An empty filter allows everything."""

    tickers: Sequence[str] = ()
    fiscal_years: Sequence[int] = ()
    section: Section | None = None


class SourcePassage(BaseModel):
    """A chunk of a filing, with the details needed to cite it."""

    chunk_id: UUID
    ticker: str
    company: str
    # The kind of filing, such as "10-K".
    form: str
    fiscal_year: int
    filing_date: date
    # Null on pages with no printed number, such as the cover.
    page: int | None
    # The headings above the passage, joined with " > ". Null before the first heading.
    section: str | None
    text: str
    source_url: str
