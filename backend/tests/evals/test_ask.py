import json
from datetime import date
from pathlib import Path
from uuid import UUID

import pytest
from pydantic_ai.messages import ModelRequest, ModelResponse, ToolCallPart, UserPromptPart
from pydantic_ai.usage import RequestUsage

from app.assistant.deps import DocumentAgentDeps
from app.assistant.outputs import Citation, GroundedAnswer
from app.retrieval.passages import SourcePassage
from evals.ask import print_answer, print_usage, save

PASSAGE = SourcePassage(
    chunk_id=UUID(int=1),
    ticker="AAPL",
    company="Apple Inc.",
    form="10-K",
    fiscal_year=2025,
    filing_date=date(2025, 10, 31),
    page=24,
    section=None,
    text="| Research and development | $34,550 |\n" + "| Net sales | $416,161 |\n" * 20,
    source_url="https://www.sec.gov/aapl.htm",
)


def cite(*passage_ids: str) -> GroundedAnswer:
    citations = [Citation(passage_id=passage_id) for passage_id in passage_ids]
    return GroundedAnswer(answer="It was $34,550 million [P1].", citations=citations)


def test_prints_the_source_of_each_citation(capsys: pytest.CaptureFixture[str]) -> None:
    print_answer(cite("P1"), {"P1": PASSAGE})
    printed = capsys.readouterr().out
    assert "It was $34,550 million [P1]." in printed
    assert "[P1] Apple Inc., fiscal year 2025, page 24" in printed
    # Only the start of the passage, on one line.
    assert "    | Research and development | $34,550 | | Net sales | $416,161 |" in printed
    assert "[...]" in printed and len(printed) < 500
    assert "https://www.sec.gov/aapl.htm" in printed


def test_prints_an_answer_without_citations(capsys: pytest.CaptureFixture[str]) -> None:
    print_answer(cite(), {"P1": PASSAGE})
    printed = capsys.readouterr().out
    assert "=== Citations ===\nNone" in printed
    assert "Calculations" not in printed


def test_prints_the_calculations(capsys: pytest.CaptureFixture[str]) -> None:
    answer = cite("P1")
    answer.calculations = ["1 + 34,550 = 34,551 [P1]", "2 + 34,550 = 34,552 [P1]"]
    print_answer(answer, {"P1": PASSAGE})
    printed = capsys.readouterr().out
    assert printed.endswith(
        "\n=== Calculations ===\n1 + 34,550 = 34,551 [P1]\n2 + 34,550 = 34,552 [P1]\n"
    )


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


def test_saves_the_answer_with_its_passages(tmp_path: Path) -> None:
    deps = DocumentAgentDeps(retriever=None, passages={"P1": PASSAGE})
    messages = [ModelResponse(parts=[], usage=RequestUsage(input_tokens=1200, output_tokens=100))]
    path = tmp_path / "answer.json"
    save(path, "How much was R&D?", cite("P1"), None, deps, messages, 2.5)
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert GroundedAnswer.model_validate(saved["answer"]) == cite("P1")
    assert SourcePassage.model_validate(saved["passages"]["P1"]) == PASSAGE
    assert saved["tokens"] == [{"in": 1200, "cached": 0, "out": 100}]


def test_saves_what_went_wrong_without_an_answer(tmp_path: Path) -> None:
    deps = DocumentAgentDeps(retriever=None, passages={"P1": PASSAGE})
    path = tmp_path / "answer.json"
    save(path, "How much was R&D?", None, "Groq's daily limit was reached.", deps, [], 2.5)
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["answer"] is None and saved["problem"] == "Groq's daily limit was reached."
    assert list(saved["passages"]) == ["P1"]
