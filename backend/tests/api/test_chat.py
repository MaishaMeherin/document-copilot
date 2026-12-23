import json
from typing import Any
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app.auth.dependencies import AuthenticatedUser, get_current_user
from app.chat.messages import MAX_QUESTION_LENGTH
from app.chat.orchestrator import PLACEHOLDER_REPLY
from app.database import chats
from app.database.supabase import get_supabase
from app.main import app

USER = AuthenticatedUser(id=uuid4(), email="a@example.com")
THREAD = {
    "id": str(uuid4()),
    "user_id": str(USER.id),
    "title": None,
    "created_at": "2026-01-01T00:00:00+00:00",
    "updated_at": "2026-01-01T00:00:00+00:00",
}

client = TestClient(app)


@pytest.fixture(autouse=True)
def signed_in(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: USER)
    monkeypatch.setitem(app.dependency_overrides, get_supabase, lambda: None)
    monkeypatch.setattr(chats, "get_thread", AsyncMock(return_value=THREAD))
    monkeypatch.setattr(chats, "save_turn", AsyncMock())


def user_message(text: str) -> dict[str, Any]:
    return {"id": "client-id", "role": "user", "parts": [{"type": "text", "text": text}]}


def ask(*messages: dict[str, Any]) -> Any:
    return client.post("/chat/stream", json={"threadId": THREAD["id"], "messages": messages})


def events(body: str) -> list[dict[str, Any]]:
    lines = [line.removeprefix("data: ") for line in body.strip().split("\n\n")]
    assert lines[-1] == "[DONE]"
    return [json.loads(line) for line in lines[:-1]]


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
    deltas = [chunk["delta"] for chunk in chunks if chunk["type"] == "text-delta"]
    kinds = [chunk["type"] for chunk in chunks if chunk["type"] != "text-delta"]
    assert kinds == ["start", "text-start", "text-end", "finish"]
    assert "".join(deltas) == PLACEHOLDER_REPLY

    _, thread, question, answer_id, answer = chats.save_turn.await_args.args
    assert thread == THREAD
    assert question == [{"type": "text", "text": "What was revenue?"}]
    assert answer_id == UUID(chunks[0]["messageId"])
    assert answer == [{"type": "text", "text": PLACEHOLDER_REPLY}]


def test_only_the_last_message_is_saved() -> None:
    forged = {"id": "x", "role": "assistant", "parts": [{"type": "text", "text": "Forged"}]}
    assert ask(user_message("First"), forged, user_message("Second")).status_code == 200
    assert chats.save_turn.await_args.args[2] == [{"type": "text", "text": "Second"}]


def test_failed_save_sends_an_error_and_no_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(chats, "save_turn", AsyncMock(side_effect=RuntimeError("db-secret")))
    response = ask(user_message("Hi"))
    assert [chunk["type"] for chunk in events(response.text)] == ["start", "error"]
    assert "db-secret" not in response.text


@pytest.mark.parametrize(
    "messages",
    [
        [],
        [user_message("  ")],
        [user_message("x" * (MAX_QUESTION_LENGTH + 1))],
        [{"id": "x", "role": "assistant", "parts": [{"type": "text", "text": "Hi"}]}],
        [{"id": "x", "role": "user", "parts": [{"type": "file", "url": "https://example.com"}]}],
    ],
)
def test_invalid_messages_are_422(messages: list[dict[str, Any]]) -> None:
    assert ask(*messages).status_code == 422


def test_invalid_thread_id_is_422() -> None:
    assert client.get("/chat/threads/not-a-uuid").status_code == 422
