"""These tests write to the live database, but roll everything back."""

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from uuid import UUID, uuid4

import pytest
from sqlalchemy import insert, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection

from app.database.chats import Turn, save_turn
from app.database.engine import create_search_engine
from app.database.models import ChatMessage, ChatThread, DocumentChunk, MessageCitation, User

pytestmark = pytest.mark.integration

USAGE = {"requests": 2, "input_tokens": 4000}


def make_turn(thread_id: UUID, question: str, chunk_ids: Sequence[UUID] = ()) -> Turn:
    return Turn(
        thread_id=thread_id,
        question_id=uuid4(),
        question=question,
        answer_id=uuid4(),
        answer_parts=[{"type": "text", "text": f"Answer to {question}"}],
        chunk_ids=chunk_ids,
        usage=USAGE,
    )


def in_new_thread(test: Callable[[AsyncConnection, UUID], Awaitable[None]]) -> None:
    async def run() -> None:
        engine = create_search_engine()
        async with engine.connect() as connection:
            user_id = await connection.scalar(select(User.id).limit(1))
            thread_id = uuid4()
            await connection.execute(insert(ChatThread).values(id=thread_id, user_id=user_id))
            await test(connection, thread_id)
            await connection.rollback()
        await engine.dispose()

    asyncio.run(run())


def test_saves_turns_in_order_with_their_citations_and_usage() -> None:
    async def test(connection: AsyncConnection, thread_id: UUID) -> None:
        chunk_ids = list(await connection.scalars(select(DocumentChunk.id).limit(2)))
        first, second = make_turn(thread_id, "First"), make_turn(thread_id, "Second", chunk_ids)
        await save_turn(connection, first)
        await save_turn(connection, second)

        thread = (
            await connection.execute(select(ChatThread).where(ChatThread.id == thread_id))
        ).one()
        # The first question is the title.
        assert thread.title == "First"

        query = select(ChatMessage).where(ChatMessage.thread_id == thread_id)
        messages = (await connection.execute(query.order_by(ChatMessage.position))).all()
        assert [each.position for each in messages] == [0, 1, 2, 3]
        assert [each.role for each in messages] == ["user", "assistant"] * 2
        assert [each.id for each in messages[:2]] == [first.question_id, first.answer_id]
        assert [each.parts[0]["text"] for each in messages] == [
            "First",
            "Answer to First",
            "Second",
            "Answer to Second",
        ]
        assert [each.usage for each in messages] == [None, USAGE, None, USAGE]

        citations = await connection.execute(
            select(MessageCitation.position, MessageCitation.chunk_id)
            .where(MessageCitation.message_id == second.answer_id)
            .order_by(MessageCitation.position)
        )
        assert [tuple(each) for each in citations] == [*enumerate(chunk_ids)]

    in_new_thread(test)


def test_a_failure_halfway_leaves_nothing_behind() -> None:
    async def test(connection: AsyncConnection, thread_id: UUID) -> None:
        with pytest.raises(IntegrityError):
            async with connection.begin_nested():
                # There is no such chunk, and citations are saved last.
                await save_turn(connection, make_turn(thread_id, "Question", [uuid4()]))
        query = select(ChatMessage.id).where(ChatMessage.thread_id == thread_id)
        assert (await connection.scalars(query)).all() == []
        query = select(ChatThread.title).where(ChatThread.id == thread_id)
        assert await connection.scalar(query) is None

    in_new_thread(test)


def test_a_question_is_saved_only_once() -> None:
    async def test(connection: AsyncConnection, thread_id: UUID) -> None:
        turn = make_turn(thread_id, "Question")
        await save_turn(connection, turn)
        again = Turn(**{**vars(turn), "answer_id": uuid4()})
        with pytest.raises(IntegrityError):
            async with connection.begin_nested():
                await save_turn(connection, again)
        query = select(ChatMessage.id).where(ChatMessage.thread_id == thread_id)
        assert len((await connection.scalars(query)).all()) == 2

    in_new_thread(test)
