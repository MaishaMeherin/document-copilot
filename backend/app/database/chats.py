"""Chat reads and writes. These use the service role, so callers must check ownership first."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from supabase import AsyncClient

from app.auth.dependencies import AuthenticatedUser

TITLE_LENGTH = 80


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


async def save_turn(
    supabase: AsyncClient,
    thread: dict[str, Any],
    question_parts: list[dict[str, Any]],
    answer_id: UUID,
    answer_parts: list[dict[str, Any]],
) -> None:
    """Save a question and its answer together."""
    last = await (
        supabase.table("chat_messages")
        .select("position")
        .eq("thread_id", thread["id"])
        .order("position", desc=True)
        .limit(1)
        .execute()
    )
    position = last.data[0]["position"] + 1 if last.data else 0

    # Thread first: if the insert then fails, no half-saved turn is left behind.
    title = thread["title"] or question_parts[0]["text"][:TITLE_LENGTH]
    await (
        supabase.table("chat_threads")
        .update({"title": title, "updated_at": datetime.now(UTC).isoformat()})
        .eq("id", thread["id"])
        .execute()
    )
    # One insert, so both rows are saved or neither is. If two turns race for the same
    # position, the unique constraint rejects the second.
    await (
        supabase.table("chat_messages")
        .insert(
            [
                {
                    "thread_id": thread["id"],
                    "position": position,
                    "role": "user",
                    "parts": question_parts,
                },
                {
                    "id": str(answer_id),
                    "thread_id": thread["id"],
                    "position": position + 1,
                    "role": "assistant",
                    "parts": answer_parts,
                },
            ],
            # Lets the database generate the question's ID instead of inserting null.
            default_to_null=False,
        )
        .execute()
    )
