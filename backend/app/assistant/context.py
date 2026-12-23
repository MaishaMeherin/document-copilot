"""Which passages the model sees, so that the conversation fits in one request to Groq."""

from collections.abc import Sequence
from dataclasses import replace

import structlog
from pydantic_ai import RunContext
from pydantic_ai.messages import ModelMessage, ModelRequest, ToolReturnPart

from app.assistant.deps import DocumentAgentDeps
from app.assistant.groq_limits import (
    REQUEST_TOKENS,
    TOKENS_PER_CALL,
    count_calls_left,
    estimate_tokens,
)
from app.retrieval.passages import SourcePassage

log = structlog.get_logger()


def show_passages(
    ctx: RunContext[DocumentAgentDeps], found: Sequence[SourcePassage], keep: Sequence[str]
) -> str:
    """Write out the passages for the model, and give each new one an ID that it can cite.

    When there is no room for one, earlier passages that are not in keep are removed, oldest first.
    If it still does not fit, it is left out, and the model is told which filing it was from.
    """
    deps = ctx.deps
    ids = {passage.chunk_id: passage_id for passage_id, passage in deps.passages.items()}
    repeated = {ids.get(passage.chunk_id) for passage in found}.intersection(deps.visible)
    removable = [each for each in deps.visible if each not in keep and each not in repeated]
    room = REQUEST_TOKENS - count_conversation(ctx) - TOKENS_PER_CALL * count_calls_left(ctx)

    blocks = []
    new = []
    left_out = []
    removed = []
    for passage in found:
        passage_id = ids.get(passage.chunk_id, f"P{len(deps.passages) + 1}")
        if passage_id in repeated:
            blocks.append(f"[{passage_id}] You already have this passage.")
            continue
        block = write_out(passage_id, passage)
        size = estimate_tokens(block)
        while size > room and removable:
            oldest = removable.pop(0)
            room += estimate_tokens(write_out(oldest, deps.passages[oldest]))
            deps.visible.remove(oldest)
            removed.append(oldest)
        if size > room:
            left_out.append(f"{passage.ticker} {passage.fiscal_year}")
            continue
        room -= size
        blocks.append(block)
        new.append(f"{passage_id} {passage.ticker} {passage.fiscal_year} p. {passage.page}")
        deps.passages[passage_id] = passage
        deps.visible.append(passage_id)
    log.info("passages_shown", new=new, left_out=left_out, removed=removed)
    if left_out:
        filings = ", ".join(dict.fromkeys(left_out))
        blocks.append(
            f"Note: there was no room for {len(left_out)} more, from {filings}. To see them, "
            "search again and keep fewer passages."
        )
    return "\n\n".join(blocks)


def count_conversation(ctx: RunContext[DocumentAgentDeps]) -> int:
    """Return the tokens of the conversation so far, as Groq counted them for its last response."""
    usage = ctx.messages[-1].usage
    # Groq gives no count with a response that it rejected. Then assume that there is no room.
    return usage.input_tokens + usage.output_tokens or REQUEST_TOKENS


def remove_passages(
    ctx: RunContext[DocumentAgentDeps], messages: list[ModelMessage]
) -> list[ModelMessage]:
    """Take the passages that made room for others out of the earlier tool results."""
    return [
        replace(message, parts=[shorten(ctx.deps, part) for part in message.parts])
        if isinstance(message, ModelRequest)
        else message
        for message in messages
    ]


def shorten[Part](deps: DocumentAgentDeps, part: Part) -> Part:
    if not isinstance(part, ToolReturnPart) or not isinstance(part.content, str):
        return part
    content = part.content
    for passage_id, passage in deps.passages.items():
        if passage_id not in deps.visible:
            content = content.replace(write_out(passage_id, passage), f"[{passage_id}] Removed.")
    return replace(part, content=content)


def write_out(passage_id: str, passage: SourcePassage) -> str:
    page = f"page {passage.page}" if passage.page else "unnumbered page"
    source = f"{passage.company} ({passage.ticker}), fiscal year {passage.fiscal_year}, {page}"
    if passage.section:
        source = f"{source}, {passage.section}"
    return f"[{passage_id}] {source}\n{passage.text}"
