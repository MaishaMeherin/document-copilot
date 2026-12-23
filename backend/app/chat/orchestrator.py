import re
from collections.abc import AsyncIterator
from typing import Any
from uuid import uuid4

from pydantic_ai.ui.vercel_ai.response_types import (
    BaseChunk,
    FinishChunk,
    StartChunk,
    TextDeltaChunk,
    TextEndChunk,
    TextStartChunk,
)
from supabase import AsyncClient

from app.chat.messages import text_part
from app.database import chats

PLACEHOLDER_REPLY = (
    "This is a placeholder reply. Answers with citations from the SEC filings are not ready yet."
)


async def run_turn(
    supabase: AsyncClient, thread: dict[str, Any], question: str
) -> AsyncIterator[BaseChunk]:
    """Answer one question, yielding AI SDK chunks."""
    answer_id = uuid4()
    yield StartChunk(message_id=str(answer_id))

    answer = PLACEHOLDER_REPLY

    # Saved before it is sent, so nobody sees an answer that disappears on refresh.
    await chats.save_turn(supabase, thread, [text_part(question)], answer_id, [text_part(answer)])

    text_id = str(uuid4())
    yield TextStartChunk(id=text_id)
    for word in re.findall(r"\S+\s*", answer):
        yield TextDeltaChunk(id=text_id, delta=word)
    yield TextEndChunk(id=text_id)
    yield FinishChunk(finish_reason="stop")
