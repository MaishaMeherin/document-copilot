from datetime import date
from uuid import UUID

from app.assistant.outputs import Citation, GroundedAnswer
from app.chat.evidence import build_evidence
from app.retrieval.passages import SourcePassage


def make_passage(number: int, **details: object) -> SourcePassage:
    return SourcePassage(
        **{
            "chunk_id": UUID(int=number),
            "ticker": "AAPL",
            "company": "Apple Inc.",
            "form": "10-K",
            "fiscal_year": 2025,
            "filing_date": date(2025, 10, 31),
            "page": 24,
            "section": "PART II > Item 7.",
            "text": f"Text of chunk {number}",
            "source_url": "https://www.sec.gov/aapl.htm",
            **details,
        }
    )


PASSAGES = {
    "P1": make_passage(1),
    "P2": make_passage(2, page=None, section=None),
    "P3": make_passage(3),
    "P4": make_passage(4),
}


def test_has_the_cited_passages_in_the_order_of_their_first_use() -> None:
    answer = GroundedAnswer(
        answer="It grew [P3]. It is in [P2], and again in [P3].",
        # The model may list them in another order.
        citations=[Citation(passage_id=each) for each in ("P1", "P2", "P3")],
        # P1 is only a source of the calculation.
        calculations=["1 / 2 = 50% [P1]"],
    )
    evidence = build_evidence(answer, PASSAGES)
    assert evidence["answered"] is True
    assert evidence["calculations"] == ["1 / 2 = 50% [P1]"]
    assert [each["id"] for each in evidence["citations"]] == ["P3", "P2", "P1"]
    assert evidence["citations"][0] == {
        "id": "P3",
        "chunkId": str(UUID(int=3)),
        "company": "Apple Inc.",
        "ticker": "AAPL",
        "form": "10-K",
        "fiscalYear": 2025,
        "filingDate": "2025-10-31",
        "page": 24,
        "section": "PART II > Item 7.",
        "text": "Text of chunk 3",
        "sourceUrl": "https://www.sec.gov/aapl.htm",
    }
    # Null, and not left out.
    assert evidence["citations"][1]["page"] is None
    assert evidence["citations"][1]["section"] is None


def test_an_answer_may_have_no_citations() -> None:
    answer = GroundedAnswer(answer="I did not find it.", citations=[], answered=False)
    assert build_evidence(answer, PASSAGES) == {
        "answered": False,
        "citations": [],
        "calculations": [],
    }
