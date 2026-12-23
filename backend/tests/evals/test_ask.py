from datetime import date
from uuid import UUID

import pytest
from pydantic_ai.messages import ModelRequest, ModelResponse, ToolCallPart, UserPromptPart
from pydantic_ai.usage import RequestUsage

from app.assistant.outputs import Citation, GroundedAnswer
from app.retrieval.passages import SourcePassage
from evals.ask import print_answer, print_usage

PASSAGE = SourcePassage(
    chunk_id=UUID(int=1),
    ticker="AAPL",
    company="Apple Inc.",
    fiscal_year=2025,
    filing_date=date(2025, 10, 31),
    page=24,
    section=None,
    text="Research and development | $34,550",
    source_url="https://www.sec.gov/aapl.htm",
)


def cite(*passage_ids: str) -> GroundedAnswer:
    citations = [Citation(passage_id=passage_id, quote="$34,550") for passage_id in passage_ids]
    return GroundedAnswer(answer="It was $34,550 million [P1].", citations=citations)


def test_prints_the_source_of_each_citation(capsys: pytest.CaptureFixture[str]) -> None:
    assert print_answer(cite("P1"), {"P1": PASSAGE}) is None
    printed = capsys.readouterr().out
    assert "It was $34,550 million [P1]." in printed
    assert "[P1] Apple Inc., fiscal year 2025, page 24" in printed
    assert "“$34,550”" in printed
    assert "https://www.sec.gov/aapl.htm" in printed


def test_prints_an_answer_without_citations(capsys: pytest.CaptureFixture[str]) -> None:
    assert print_answer(cite(), {"P1": PASSAGE}) is None
    assert "=== Citations ===\nNone" in capsys.readouterr().out


def test_reports_citations_of_passages_that_were_never_shown() -> None:
    problem = print_answer(cite("P1", "P7", "P9"), {"P1": PASSAGE})
    assert problem == "The answer cites passages it was never shown: P7, P9"


def test_adds_up_the_tokens_of_each_request(capsys: pytest.CaptureFixture[str]) -> None:
    first = RequestUsage(input_tokens=1200, output_tokens=100)
    second = RequestUsage(input_tokens=3000, cache_read_tokens=1000, output_tokens=400)
    print_usage(
        [
            ModelRequest(parts=[UserPromptPart("How much was R&D?")]),
            ModelResponse(parts=[], usage=first),
            ModelResponse(parts=[], usage=second),
        ]
    )
    printed = capsys.readouterr().out
    assert "1. 1,200 in (0 cached), 100 out" in printed
    assert "2. 3,000 in (1,000 cached), 400 out" in printed
    assert "Total: 4,700, or 3,700 without the cached ones" in printed


def test_shows_a_response_that_groq_rejected(capsys: pytest.CaptureFixture[str]) -> None:
    print_usage([ModelResponse(parts=[ToolCallPart("json", {"answer": "It was"})])])
    printed = capsys.readouterr().out
    assert "Groq rejected this response" in printed
    assert "tool_name='json'" in printed and "It was" in printed
