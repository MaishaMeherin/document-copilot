"""Chat reads and writes. None is limited to one user, so callers must check ownership first.

Saving a turn uses the direct connection, because it writes to three tables in one transaction. The
rest uses the Supabase client with the service role.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncConnection
from supabase import AsyncClient

from app.auth.dependencies import AuthenticatedUser
from app.chat.messages import text_part
from app.database.models import ChatMessage, ChatThread, MessageCitation

TITLE_LENGTH = 80


@dataclass(frozen=True)
class Turn:
    """A question and its answer, as they are saved."""

    thread_id: UUID
    # Made by the browser. It can exist only once, so a question cannot be saved twice.
    question_id: UUID
    question: str
    answer_id: UUID
    answer_parts: list[dict[str, Any]]
    # The chunks that the answer cites, in the order of their first use.
    chunk_ids: Sequence[UUID]
    usage: dict[str, int]


async def save_user(supabase: AsyncClient, user: AuthenticatedUser) -> None:
    await supabase.table("users").upsert({"id": str(user.id), "email": user.email}).execute()


async def create_thread(supabase: AsyncClient, user_id: UUID) -> dict[str, Any]:
    response = await supabase.table("chat_threads").insert({"user_id": str(user_id)}).execute()
    return response.data[0]


async def list_threads(supabase: AsyncClient, user_id: UUID) -> list[dict[str, Any]]:
    response = await (
        supabase.table("chat_threads")
        .select("*")
        .eq("user_id", str(user_id))
        .order("updated_at", desc=True)
        .execute()
    )
    return response.data


async def get_thread(supabase: AsyncClient, thread_id: UUID) -> dict[str, Any] | None:
    response = await supabase.table("chat_threads").select("*").eq("id", str(thread_id)).execute()
    return response.data[0] if response.data else None


async def list_messages(supabase: AsyncClient, thread_id: UUID) -> list[dict[str, Any]]:
    response = await (
        supabase.table("chat_messages")
        .select("*")
        .eq("thread_id", str(thread_id))
        .order("position")
        .execute()
    )
    return response.data


async def save_turn(connection: AsyncConnection, turn: Turn) -> None:
    """Save a question and its answer. The caller's transaction makes it all or nothing."""
    # First, because it locks the thread, so that two turns at once cannot get the same position.
    await connection.execute(
        update(ChatThread)
        .where(ChatThread.id == turn.thread_id)
        .values(
            title=func.coalesce(ChatThread.title, turn.question[:TITLE_LENGTH]),
            updated_at=func.now(),
        )
    )
    last = await connection.scalar(
        select(func.max(ChatMessage.position)).where(ChatMessage.thread_id == turn.thread_id)
    )
    position = 0 if last is None else last + 1
    await connection.execute(
        insert(ChatMessage).values(
            id=turn.question_id,
            thread_id=turn.thread_id,
            position=position,
            role="user",
            parts=[text_part(turn.question)],
        )
    )
    await connection.execute(
        insert(ChatMessage).values(
            id=turn.answer_id,
            thread_id=turn.thread_id,
            position=position + 1,
            role="assistant",
            parts=turn.answer_parts,
            usage=turn.usage,
        )
    )
    if turn.chunk_ids:
        await connection.execute(
            insert(MessageCitation),
            [
                {"message_id": turn.answer_id, "position": number, "chunk_id": chunk_id}
                for number, chunk_id in enumerate(turn.chunk_ids)
            ],
        )
