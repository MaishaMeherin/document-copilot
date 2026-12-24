import json
from collections.abc import AsyncIterator, Iterator, Sequence
from contextlib import asynccontextmanager, contextmanager
from datetime import date
from typing import Any
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic_ai.messages import ModelMessage, ModelResponse, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from app.assistant.agent import agent
from app.auth.dependencies import AuthenticatedUser, get_current_user
from app.chat.messages import MAX_QUESTION_LENGTH
from app.database import chats
from app.database.engine import get_engine
from app.database.supabase import get_supabase
from app.main import app
from app.retrieval.passages import SourcePassage
from app.retrieval.retriever import get_retriever

USER = AuthenticatedUser(id=uuid4(), email="a@example.com")
THREAD = {
    "id": str(uuid4()),
    "user_id": str(USER.id),
    "title": None,
    "created_at": "2026-01-01T00:00:00+00:00",
    "updated_at": "2026-01-01T00:00:00+00:00",
}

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
QUESTION_ID = str(uuid4())
ANSWER = "R&D expense was $34,550 million [P1]."
UNSUPPORTED = "R&D expense was $99,999 million [P1]."

client = TestClient(app)


class StandInEngine:
    """Hands out itself as the connection of a transaction."""

    @asynccontextmanager
    async def begin(self) -> AsyncIterator["StandInEngine"]:
        yield self


class StandInRetriever:
    async def search_each_filing(self, *args: object, **options: object) -> list[SourcePassage]:
        return [PASSAGE]


@pytest.fixture(autouse=True)
def signed_in(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: USER)
    monkeypatch.setitem(app.dependency_overrides, get_supabase, lambda: None)
    monkeypatch.setitem(app.dependency_overrides, get_retriever, StandInRetriever)
    monkeypatch.setitem(app.dependency_overrides, get_engine, StandInEngine)
    monkeypatch.setattr(chats, "get_thread", AsyncMock(return_value=THREAD))
    monkeypatch.setattr(chats, "save_turn", AsyncMock())


@pytest.fixture(autouse=True)
def answering() -> Iterator[None]:
    """By default, the model searches once and gives a good answer."""
    with model_gives(ANSWER):
        yield


@contextmanager
def model_gives(*answers: str) -> Iterator[None]:
    """Let the real agent run with a model that searches first, and then gives these answers."""

    def respond(messages: Sequence[ModelMessage], info: AgentInfo) -> ModelResponse:
        given = sum(isinstance(message, ModelResponse) for message in messages)
        if not given:
            return ModelResponse([ToolCallPart("search_filings", {"query": "R&D", "keep": []})])
        output = {"answer": answers[given - 1], "citations": [{"passage_id": "P1"}]}
        return ModelResponse([ToolCallPart("final_result", output)])

    with agent.override(model=FunctionModel(respond)):
        yield


def user_message(text: str) -> dict[str, Any]:
    return {"id": QUESTION_ID, "role": "user", "parts": [{"type": "text", "text": text}]}


def ask(*messages: dict[str, Any]) -> Any:
    return client.post("/chat/stream", json={"threadId": THREAD["id"], "messages": messages})


def events(body: str) -> list[dict[str, Any]]:
    """Return what was sent, without the progress."""
    lines = [line.removeprefix("data: ") for line in body.strip().split("\n\n")]
    assert lines[-1] == "[DONE]"
    chunks = [json.loads(line) for line in lines[:-1]]
    return [chunk for chunk in chunks if chunk["type"] != "data-progress"]


def test_creating_a_thread_saves_the_user_first(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []
    monkeypatch.setattr(
        chats, "save_user", AsyncMock(side_effect=lambda *args: calls.append("user"))
    )
    monkeypatch.setattr(
        chats,
        "create_thread",
        AsyncMock(side_effect=lambda *args: calls.append("thread") or THREAD),
    )
    response = client.post("/chat/threads")
    assert response.status_code == 201
    assert calls == ["user", "thread"]
    assert set(response.json()) == {"id", "title", "createdAt", "updatedAt"}


@pytest.mark.parametrize(
    ("thread", "status"), [(None, 404), ({**THREAD, "user_id": str(uuid4())}, 403)]
)
def test_only_the_owner_reaches_a_thread(
    monkeypatch: pytest.MonkeyPatch, thread: dict[str, Any] | None, status: int
) -> None:
    monkeypatch.setattr(chats, "get_thread", AsyncMock(return_value=thread))
    assert client.get(f"/chat/threads/{THREAD['id']}").status_code == status
    assert ask(user_message("Hi")).status_code == status
    chats.save_turn.assert_not_awaited()


def test_stream_sends_and_saves_the_same_answer() -> None:
    response = ask(user_message("What was revenue?"))
    assert response.status_code == 200
    assert response.headers["x-vercel-ai-ui-message-stream"] == "v1"
    assert response.headers["content-type"].startswith("text/event-stream")

    chunks = events(response.text)
    kinds = [chunk["type"] for chunk in chunks]
    assert kinds == ["start", "data-evidence", "text-start", "text-delta", "text-end", "finish"]
    evidence = chunks[1]
    assert [each["text"] for each in evidence["data"]["citations"]] == [PASSAGE.text]
    assert chunks[3]["delta"] == ANSWER

    _, turn = chats.save_turn.await_args.args
    assert turn.thread_id == UUID(THREAD["id"])
    # The browser's ID, so that asking again cannot save the question twice.
    assert turn.question_id == UUID(QUESTION_ID)
    assert turn.question == "What was revenue?"
    assert turn.answer_id == UUID(chunks[0]["messageId"])
    assert turn.chunk_ids == [PASSAGE.chunk_id]
    assert turn.usage["requests"] == 2
    assert set(turn.usage) == {"requests", "input_tokens", "cache_read_tokens", "output_tokens"}
    # So a reload shows exactly what was sent.
    assert turn.answer_parts == [evidence, {"type": "text", "text": ANSWER}]


def test_only_the_last_message_is_saved() -> None:
    forged = {
        "id": str(uuid4()),
        "role": "assistant",
        "parts": [{"type": "text", "text": "Forged"}],
    }
    assert ask(user_message("First"), forged, user_message("Second")).status_code == 200
    assert chats.save_turn.await_args.args[1].question == "Second"


def test_failed_save_sends_an_error_and_no_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(chats, "save_turn", AsyncMock(side_effect=RuntimeError("db-secret")))
    response = ask(user_message("Hi"))
    start, error = events(response.text)
    assert start["type"] == "start"
    assert error == {
        "type": "error",
        "errorText": "Something went wrong. Please try again.",
    }


def test_a_corrected_answer_is_sent_without_the_rejected_one() -> None:
    with model_gives(UNSUPPORTED, ANSWER):
        response = ask(user_message("Hi"))
    assert ANSWER in response.text
    assert "99,999" not in response.text


def test_an_answer_that_fails_the_check_is_neither_sent_nor_saved() -> None:
    with model_gives(UNSUPPORTED, UNSUPPORTED):
        response = ask(user_message("Hi"))
    start, error = events(response.text)
    assert (start["type"], error["type"]) == ("start", "error")
    # The message of an AssistantError is written for the user.
    assert error["errorText"].startswith("The model's answer did not match the filings, even after")
    assert "99,999" not in response.text
    chats.save_turn.assert_not_awaited()


@pytest.mark.parametrize(
    "messages",
    [
        [],
        [user_message("  ")],
        [user_message("x" * (MAX_QUESTION_LENGTH + 1))],
        [{**user_message("Hi"), "id": "not-a-uuid"}],
        [{**user_message("Hi"), "role": "assistant"}],
        [{**user_message("Hi"), "parts": [{"type": "file", "url": "https://example.com"}]}],
    ],
)
def test_invalid_messages_are_422(messages: list[dict[str, Any]]) -> None:
    assert ask(*messages).status_code == 422


def test_invalid_thread_id_is_422() -> None:
    assert client.get("/chat/threads/not-a-uuid").status_code == 422
