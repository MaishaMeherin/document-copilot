import asyncio
import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import pytest
from structlog.testing import capture_logs

from app.assistant import groq_limits
from app.assistant.agent import AssistantError, agent, answer_question
from app.assistant.deps import DocumentAgentDeps
from app.assistant.outputs import GroundedAnswer
from app.retrieval.passages import SearchFilters, SourcePassage
from evals import chat_without_groq
from evals.chat_without_groq import MODEL, WAIT

AMAZON = [
    SourcePassage.model_validate(passage)
    for passage in json.loads(
        (Path(__file__).parent.parent / "grounding" / "amazon_three_slips.json").read_text()
    )["passages"].values()
]


def make_apple(number: int, text: str, page: int | None = 24) -> SourcePassage:
    return SourcePassage(
        chunk_id=UUID(int=number),
        ticker="AAPL",
        company="Apple Inc.",
        form="10-K",
        fiscal_year=2025,
        filing_date=date(2025, 10, 31),
        page=page,
        section="Item 7.",
        text=text,
        source_url="https://www.sec.gov/aapl.htm",
    )


APPLE = [
    make_apple(
        1,
        "The growth in R&D expense during 2025 compared to 2024 was primarily driven by increases "
        "in headcount-related expenses and infrastructure-related costs.",
    ),
    make_apple(
        2,
        "| (dollars in millions) | 2025 | Change | 2024 | Change | 2023 |\n"
        "| - | - | - | - | - | - |\n"
        "| Research and development | $34,550 | 10% | $31,370 | 5% | $29,915 |",
    ),
    make_apple(
        3,
        "Indicate by check mark whether the registrant is a large accelerated filer, an "
        "accelerated filer, a non-accelerated filer or an emerging growth company.",
        page=None,
    ),
]


class StandInRetriever:
    async def search_each_filing(
        self, question: str, filters: SearchFilters, **limits: int
    ) -> list[SourcePassage]:
        return [each for each in (*APPLE, *AMAZON) if each.ticker in filters.tickers]


@pytest.fixture(autouse=True)
def waits(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """Record the waits for Groq, without waiting, and leave out the pauses."""
    seconds: list[float] = []

    async def sleep(delay: float) -> None:
        seconds.append(delay)

    monkeypatch.setattr(groq_limits, "asyncio", SimpleNamespace(sleep=sleep))
    monkeypatch.setattr(chat_without_groq, "PAUSE", 0)
    return seconds


def ask(question: str) -> GroundedAnswer:
    with agent.override(model=MODEL):
        return asyncio.run(answer_question(question, DocumentAgentDeps(StandInRetriever()))).output


def test_gives_a_short_answer_that_passes_the_check() -> None:
    answer = ask("How much did Apple spend on R&D?")
    assert "$34,550 million on R&D in fiscal 2025 [P2]" in answer.answer
    assert "[P1]" in answer.answer
    assert answer.answered


def test_gives_a_table_whose_calculations_pass_the_check() -> None:
    answer = ask("Show me a table")
    assert answer.answer.count("\n|") == 17
    assert len(answer.calculations) == 15


def test_gives_a_long_answer_with_many_sources() -> None:
    answer = ask("Give me a long one")
    header = next(line for line in answer.answer.splitlines() if line.startswith("|"))
    assert header.count("|") == 8
    assert len(answer.calculations) == 15
    assert len(answer.citations) == len(AMAZON)


def test_cites_a_passage_without_a_page_number() -> None:
    assert [each.passage_id for each in ask("What is on the cover?").citations] == ["P3"]


def test_waits_once_for_each_question(waits: list[float]) -> None:
    for _ in range(2):
        assert ask("Please wait").answered
    assert waits == [WAIT, WAIT]


def test_corrects_a_wrong_answer() -> None:
    with capture_logs() as logs:
        assert "$34,550 million" in ask("Correct yourself").answer
    assert "answer_failed_check" in [each["event"] for each in logs]


def test_gives_a_wrong_answer_twice() -> None:
    with pytest.raises(AssistantError, match="did not match the filings"):
        ask("Be wrong")


def test_finds_nothing() -> None:
    answer = ask("Find nothing")
    assert not answer.answered and not answer.citations


def test_fails_unexpectedly() -> None:
    with pytest.raises(RuntimeError):
        ask("Crash")
