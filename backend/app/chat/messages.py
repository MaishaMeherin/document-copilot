from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic.alias_generators import to_camel

MAX_QUESTION_LENGTH = 4000


class ApiModel(BaseModel):
    """camelCase in JSON, to match the AI SDK, and snake_case in Python and the database."""

    model_config = ConfigDict(alias_generator=to_camel, validate_by_name=True)


class Thread(ApiModel):
    id: UUID
    title: str | None
    created_at: datetime
    updated_at: datetime


class StoredMessage(ApiModel):
    """A saved message in the shape useChat accepts as an initial message."""

    id: UUID
    role: Literal["user", "assistant"]
    parts: list[dict[str, Any]]


class ThreadWithMessages(Thread):
    messages: list[StoredMessage]


class IncomingMessage(ApiModel):
    # Made by the browser. The question is saved with it, so asking again cannot save it twice.
    id: UUID
    role: Literal["system", "user", "assistant"]
    parts: list[dict[str, Any]]

    @property
    def text(self) -> str:
        texts = (part.get("text") for part in self.parts if part.get("type") == "text")
        return "\n".join(text for text in texts if isinstance(text, str)).strip()


class ChatRequest(ApiModel):
    thread_id: UUID
    messages: list[IncomingMessage] = Field(min_length=1)

    @field_validator("messages")
    @classmethod
    def require_question(cls, messages: list[IncomingMessage]) -> list[IncomingMessage]:
        last = messages[-1]
        if last.role != "user" or not last.text:
            raise ValueError("the last message must be a user message with text")
        if len(last.text) > MAX_QUESTION_LENGTH:
            raise ValueError(f"a message can have at most {MAX_QUESTION_LENGTH} characters")
        return messages

    @property
    def question(self) -> IncomingMessage:
        """The new message. Earlier ones are ignored: a browser could forge them."""
        return self.messages[-1]


def text_part(text: str) -> dict[str, Any]:
    return {"type": "text", "text": text}
