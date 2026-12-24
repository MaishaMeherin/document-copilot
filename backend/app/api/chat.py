from typing import Any
from uuid import UUID

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import StreamingResponse
from supabase import AsyncClient

from app.auth.dependencies import AuthenticatedUser, CurrentUser
from app.chat.messages import ChatRequest, Thread, ThreadWithMessages
from app.chat.orchestrator import run_turn
from app.chat.streaming import stream_response
from app.database import chats
from app.database.engine import Engine
from app.database.supabase import Supabase
from app.retrieval.retriever import Retriever

router = APIRouter(prefix="/chat", tags=["chat"])


async def get_own_thread(
    supabase: AsyncClient, user: AuthenticatedUser, thread_id: UUID
) -> dict[str, Any]:
    thread = await chats.get_thread(supabase, thread_id)
    if thread is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Thread not found")
    if thread["user_id"] != str(user.id):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This thread belongs to another user")
    return thread


@router.post("/threads", status_code=status.HTTP_201_CREATED, response_model=Thread)
async def create_thread(user: CurrentUser, supabase: Supabase) -> Any:
    # Threads reference public.users, and nothing else needs that row, so create it here.
    await chats.save_user(supabase, user)
    return await chats.create_thread(supabase, user.id)


@router.get("/threads", response_model=list[Thread])
async def list_threads(user: CurrentUser, supabase: Supabase) -> Any:
    return await chats.list_threads(supabase, user.id)


@router.get("/threads/{thread_id}", response_model=ThreadWithMessages)
async def read_thread(thread_id: UUID, user: CurrentUser, supabase: Supabase) -> Any:
    thread = await get_own_thread(supabase, user, thread_id)
    return {**thread, "messages": await chats.list_messages(supabase, thread_id)}


@router.post("/stream")
async def stream_chat(
    body: ChatRequest,
    user: CurrentUser,
    supabase: Supabase,
    engine: Engine,
    retriever: Retriever,
) -> StreamingResponse:
    # Checked before streaming starts, while a real error status can still be sent.
    await get_own_thread(supabase, user, body.thread_id)
    question = body.question
    return stream_response(run_turn(engine, retriever, body.thread_id, question.id, question.text))
