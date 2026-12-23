from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi.testclient import TestClient
from supabase import AuthApiError, AuthRetryableError, PostgrestAPIError

from app.database import chats
from app.database.supabase import get_supabase
from app.main import app

USER_ID = "11111111-1111-1111-1111-111111111111"
TOKEN = {"Authorization": "Bearer token"}

client = TestClient(app)


@pytest.fixture
def get_user(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    get_user = AsyncMock(
        return_value=SimpleNamespace(user=SimpleNamespace(id=USER_ID, email="a@example.com"))
    )
    supabase = SimpleNamespace(auth=SimpleNamespace(get_user=get_user))
    monkeypatch.setitem(app.dependency_overrides, get_supabase, lambda: supabase)
    monkeypatch.setattr(chats, "list_threads", AsyncMock(return_value=[]))
    return get_user


def test_valid_token_identifies_the_user(get_user: AsyncMock) -> None:
    assert client.get("/chat/threads", headers=TOKEN).status_code == 200
    get_user.assert_awaited_once_with("token")
    assert str(chats.list_threads.await_args.args[1]) == USER_ID


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Basic abc"}])
@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/chat/threads"),
        ("POST", "/chat/threads"),
        ("GET", f"/chat/threads/{USER_ID}"),
        ("POST", "/chat/stream"),
    ],
)
def test_missing_token_is_401(
    get_user: AsyncMock, method: str, path: str, headers: dict[str, str]
) -> None:
    assert client.request(method, path, headers=headers).status_code == 401
    get_user.assert_not_awaited()


@pytest.mark.parametrize("status", [401, 403])
def test_rejected_token_is_401(get_user: AsyncMock, status: int) -> None:
    get_user.side_effect = AuthApiError("invalid JWT", status, "bad_jwt")
    assert client.get("/chat/threads", headers=TOKEN).status_code == 401


@pytest.mark.parametrize(
    "error", [AuthRetryableError("down", 503), AuthApiError("broken", 500, None)]
)
def test_supabase_auth_failure_is_502(get_user: AsyncMock, error: Exception) -> None:
    get_user.side_effect = error
    assert client.get("/chat/threads", headers=TOKEN).status_code == 502


@pytest.mark.usefixtures("get_user")
@pytest.mark.parametrize(
    "error", [PostgrestAPIError({"message": "internal detail"}), httpx.ConnectError("no route")]
)
def test_supabase_database_failure_is_502(
    monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    monkeypatch.setattr(chats, "list_threads", AsyncMock(side_effect=error))
    response = client.get("/chat/threads", headers=TOKEN)
    assert response.status_code == 502
    assert "internal detail" not in response.text
