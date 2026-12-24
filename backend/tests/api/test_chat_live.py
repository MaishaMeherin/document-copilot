from collections.abc import Iterator
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic_ai.messages import ModelResponse, ToolCallPart
from pydantic_ai.models.function import FunctionModel
from supabase import create_client

from app.assistant.agent import agent
from app.config import settings
from app.main import app

pytestmark = pytest.mark.integration

ANSWER = "I did not find this in the filings."
# In place of Groq, which no test may call.
MODEL = FunctionModel(
    lambda messages, info: ModelResponse(
        [ToolCallPart("final_result", {"answer": ANSWER, "citations": [], "answered": False})]
    )
)


@pytest.fixture
def tokens() -> Iterator[list[str]]:
    """Access tokens for two temporary users. Deleting a user also deletes their chats."""
    admin = create_client(
        settings.supabase_url, settings.supabase_service_role_key.get_secret_value()
    )
    user_ids: list[str] = []
    try:
        access_tokens = []
        for _ in range(2):
            login = {"email": f"test-{uuid4()}@example.com", "password": str(uuid4())}
            user_ids.append(admin.auth.admin.create_user({**login, "email_confirm": True}).user.id)
            browser = create_client(settings.supabase_url, settings.supabase_anon_key)
            access_tokens.append(browser.auth.sign_in_with_password(login).session.access_token)
        yield access_tokens
    finally:
        for user_id in user_ids:
            admin.auth.admin.delete_user(user_id)


def test_chat_is_saved_and_private(tokens: list[str]) -> None:
    owner, stranger = ({"Authorization": f"Bearer {token}"} for token in tokens)
    with agent.override(model=MODEL), TestClient(app) as client:
        assert client.get("/chat/threads", headers={"Authorization": "Bearer x"}).status_code == 401

        thread_id = client.post("/chat/threads", headers=owner).json()["id"]
        path = f"/chat/threads/{thread_id}"
        for question in ("First question", "Second question"):
            text = {"type": "text", "text": question}
            body = {
                "threadId": thread_id,
                "messages": [{"id": str(uuid4()), "role": "user", "parts": [text]}],
            }
            assert client.post("/chat/stream", json=body, headers=stranger).status_code == 403
            response = client.post("/chat/stream", json=body, headers=owner)
            assert response.status_code == 200
            assert '"type":"finish"' in response.text

        thread = client.get(path, headers=owner).json()
        assert thread["title"] == "First question"
        assert thread["updatedAt"] > thread["createdAt"]
        saved = [(message["role"], message["parts"][-1]["text"]) for message in thread["messages"]]
        assert saved == [
            ("user", "First question"),
            ("assistant", ANSWER),
            ("user", "Second question"),
            ("assistant", ANSWER),
        ]

        assert [item["id"] for item in client.get("/chat/threads", headers=owner).json()] == [
            thread_id
        ]
        assert client.get("/chat/threads", headers=stranger).json() == []
        assert client.get(path, headers=stranger).status_code == 403
        assert client.get(f"/chat/threads/{uuid4()}", headers=owner).status_code == 404
