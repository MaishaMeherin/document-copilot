import asyncio
from collections.abc import AsyncIterator
from uuid import UUID, uuid4

from pydantic_ai.ui.vercel_ai.response_types import (
    BaseChunk,
    DataChunk,
    FinishChunk,
    StartChunk,
    TextDeltaChunk,
    TextEndChunk,
    TextStartChunk,
)
from sqlalchemy.ext.asyncio import AsyncEngine

from app.assistant.agent import answer_question
from app.assistant.deps import DocumentAgentDeps
from app.chat.evidence import build_evidence
from app.chat.messages import text_part
from app.database import chats
from app.database.chats import Turn
from app.retrieval.retriever import DocumentRetriever

# After this many seconds without a new step, the last one is sent again. It keeps the connection
# open while the agent waits for Groq.
QUIET_SECONDS = 15

EVIDENCE = "data-evidence"
# What is saved of an answer's token usage.
USAGE = ("requests", "input_tokens", "cache_read_tokens", "output_tokens")


async def run_turn(
    engine: AsyncEngine,
    retriever: DocumentRetriever,
    thread_id: UUID,
    question_id: UUID,
    question: str,
) -> AsyncIterator[BaseChunk]:
    """Answer one question, yielding AI SDK chunks."""
    answer_id = uuid4()
    yield StartChunk(message_id=str(answer_id))

    steps: asyncio.Queue[str | None] = asyncio.Queue()
    deps = DocumentAgentDeps(retriever, steps.put_nowait)
    run = asyncio.create_task(answer_question(question, deps))
    run.add_done_callback(lambda _: steps.put_nowait(None))
    try:
        async for chunk in follow(steps):
            yield chunk
        # Raises an error instead of returning an answer that failed the grounding check.
        result = await run
    finally:
        # If the browser disconnects, the agent must not go on using up Groq's limit.
        run.cancel()

    answer = result.output
    evidence = build_evidence(answer, deps.passages)
    turn = Turn(
        thread_id=thread_id,
        question_id=question_id,
        question=question,
        answer_id=answer_id,
        # The same as what is sent below, so a reload cannot look different.
        answer_parts=[{"type": EVIDENCE, "data": evidence}, text_part(answer.answer)],
        chunk_ids=[deps.passages[each["id"]].chunk_id for each in evidence["citations"]],
        usage={each: getattr(result.usage, each) for each in USAGE},
    )
    # Saved before it is sent, so nobody sees an answer that disappears on refresh.
    async with engine.begin() as connection:
        await chats.save_turn(connection, turn)

    yield DataChunk(type=EVIDENCE, data=evidence)
    text_id = str(uuid4())
    yield TextStartChunk(id=text_id)
    yield TextDeltaChunk(id=text_id, delta=answer.answer)
    yield TextEndChunk(id=text_id)
    yield FinishChunk(finish_reason="stop")


async def follow(steps: asyncio.Queue[str | None]) -> AsyncIterator[DataChunk]:
    """Yield each step of the agent, until there is None in the queue."""
    number, text = 0, ""
    while True:
        try:
            step = await asyncio.wait_for(steps.get(), QUIET_SECONDS)
        except TimeoutError:
            step = text
        if step is None:
            return
        # The browser replaces a step that has the same ID.
        if step != text:
            number, text = number + 1, step
        yield DataChunk(type="data-progress", id=f"step-{number}", data={"text": text})
