"""What the browser gets with an answer, so that the user can check it."""

from collections.abc import Mapping
from datetime import date
from typing import Any
from uuid import UUID

from app.assistant.outputs import GroundedAnswer
from app.chat.messages import ApiModel
from app.grounding.validator import find_cited_ids
from app.retrieval.passages import SourcePassage


class CitedPassage(ApiModel):
    """A passage, with the ID that the answer's text cites it by, such as "P3"."""

    id: str
    chunk_id: UUID
    company: str
    ticker: str
    form: str
    fiscal_year: int
    filing_date: date
    page: int | None
    section: str | None
    text: str
    source_url: str


class Evidence(ApiModel):
    answered: bool
    # In the order in which the answer first cites them.
    citations: list[CitedPassage]
    calculations: list[str]


def build_evidence(answer: GroundedAnswer, passages: Mapping[str, SourcePassage]) -> dict[str, Any]:
    evidence = Evidence(
        answered=answer.answered,
        citations=[
            CitedPassage(id=each, **passages[each].model_dump()) for each in find_cited_ids(answer)
        ],
        calculations=answer.calculations,
    )
    return evidence.model_dump(mode="json", by_alias=True)
