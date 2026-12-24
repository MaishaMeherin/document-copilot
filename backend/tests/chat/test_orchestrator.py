import asyncio
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from datetime import date
from typing import Any
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
from pydantic_ai.messages import ModelMessage, ModelResponse, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from app.assistant.agent import agent
from app.chat import orchestrator
from app.chat.orchestrator import run_turn
from app.database import chats
from app.retrieval.passages import SourcePassage

PASSAGE = SourcePassage(
    chunk_id=UUID(int=1),
    ticker="AAPL",
    company="Apple Inc.",
    form="10-K",
    fiscal_year=2025,
    filing_date=date(2025, 10, 31),
    page=24,
    section="Item 7.",
    text="Research and development expense was $34,550 million.",
    source_url="https://www.sec.gov/aapl.htm",
)
ANSWER = "R&D expense was $34,550 million [P1]."
SEARCH = {"query": "R&D that was $1 million", "keep": [], "tickers": ["AAPL"]}
STEPS = ["Reading your question", "Searching the 10-Ks of AAPL", "Reading the passages found"]


class StandInRetriever:
    async def search_each_filing(self, *args: object, **options: object) -> list[SourcePassage]:
        return [PASSAGE]


class StandInEngine:
    @asynccontextmanager
    async def begin(self) -> AsyncIterator[None]:
        yield


class SlowModel:
    """Searches at once, and gives its answer only when it is allowed to."""

    def __init__(self) -> None:
        self.may_answer = asyncio.Event()
        self.was_cancelled = False

    async def respond(self, messages: Sequence[ModelMessage], info: AgentInfo) -> ModelResponse:
        if not any(isinstance(message, ModelResponse) for message in messages):
            return ModelResponse([ToolCallPart("search_filings", SEARCH)])
        try:
            await self.may_answer.wait()
        except asyncio.CancelledError:
            self.was_cancelled = True
            raise
        output = {"answer": ANSWER, "citations": [{"passage_id": "P1"}]}
        return ModelResponse([ToolCallPart("final_result", output)])


@pytest.fixture(autouse=True)
def save_turn(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    monkeypatch.setattr(chats, "save_turn", AsyncMock())
    return chats.save_turn


def start_turn() -> AsyncIterator[Any]:
    return run_turn(StandInEngine(), StandInRetriever(), uuid4(), uuid4(), "How much was R&D?")


def test_progress_arrives_before_the_answer_is_ready(save_turn: AsyncMock) -> None:
    async def run() -> None:
        model = SlowModel()
        with agent.override(model=FunctionModel(model.respond)):
            turn = start_turn()
            assert (await anext(turn)).type == "start"
            steps = [await anext(turn) for _ in STEPS]
            assert [step.data for step in steps] == [{"text": text} for text in STEPS]
            assert [step.id for step in steps] == ["step-1", "step-2", "step-3"]
            assert {step.type for step in steps} == {"data-progress"}
            save_turn.assert_not_awaited()

            model.may_answer.set()
            kinds = [chunk.type async for chunk in turn]
            assert kinds == ["data-evidence", "text-start", "text-delta", "text-end", "finish"]
            save_turn.assert_awaited_once()

    asyncio.run(run())


def test_the_last_step_is_repeated_when_it_takes_long(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(orchestrator, "QUIET_SECONDS", 0.01)

    async def run() -> None:
        with agent.override(model=FunctionModel(SlowModel().respond)):
            turn = start_turn()
            chunks = [await anext(turn) for _ in range(6)]
            # The same ID, so that the browser adds no line.
            assert chunks[3].id == "step-3"
            assert chunks[3] == chunks[4] == chunks[5]
            await turn.aclose()

    asyncio.run(run())


def test_closing_the_stream_stops_the_run_and_saves_nothing(save_turn: AsyncMock) -> None:
    async def run() -> None:
        model = SlowModel()
        with agent.override(model=FunctionModel(model.respond)):
            turn = start_turn()
            for _ in range(4):
                await anext(turn)
            await asyncio.sleep(0.01)
            await turn.aclose()
            await asyncio.sleep(0.01)
        assert model.was_cancelled
        save_turn.assert_not_awaited()

    asyncio.run(run())


def test_cancelling_the_request_stops_the_run(save_turn: AsyncMock) -> None:
    """This is what the server does when the browser disconnects while the agent waits."""

    async def run() -> None:
        model = SlowModel()

        async def read_all() -> None:
            async for _ in start_turn():
                pass

        with agent.override(model=FunctionModel(model.respond)):
            request = asyncio.create_task(read_all())
            await asyncio.sleep(0.05)
            request.cancel()
            await asyncio.wait([request])
            await asyncio.sleep(0.01)
        assert model.was_cancelled
        save_turn.assert_not_awaited()

    asyncio.run(run())
