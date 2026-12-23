from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database.models.base import Base


class ChatMessage(Base):
    """One user or assistant message."""

    __tablename__ = "chat_messages"
    __table_args__ = (
        UniqueConstraint("thread_id", "position"),
        CheckConstraint("role IN ('user', 'assistant')", name="role"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))
    thread_id: Mapped[UUID] = mapped_column(ForeignKey("chat_threads.id", ondelete="CASCADE"))
    position: Mapped[int]
    role: Mapped[str]
    # The "parts" list of an AI SDK UI message, stored as is.
    parts: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    # Token counts for assistant messages, null for user messages.
    usage: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
