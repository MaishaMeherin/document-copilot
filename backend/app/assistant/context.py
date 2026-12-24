"""Which passages the model sees, so that the conversation fits in one request to Groq."""

from collections.abc import Collection, Sequence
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
    room = count_room(ctx)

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
            removed.append(removable.pop(0))
            room += hide(deps, removed[-1])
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


def make_room(ctx: RunContext[DocumentAgentDeps], message: str, keep: Collection[str]) -> None:
    """Remove passages that are not in keep, oldest first, until this message to the model fits."""
    removable = [each for each in ctx.deps.visible if each not in keep]
    room = count_room(ctx) - estimate_tokens(message)
    removed = []
    while room < 0 and removable:
        removed.append(removable.pop(0))
        room += hide(ctx.deps, removed[-1])
    if removed:
        log.info("made_room", removed=removed)


def hide(deps: DocumentAgentDeps, passage_id: str) -> int:
    """Take a passage out of what the model sees, and return how many tokens that frees."""
    deps.visible.remove(passage_id)
    return estimate_tokens(write_out(passage_id, deps.passages[passage_id]))


def count_room(ctx: RunContext[DocumentAgentDeps]) -> int:
    """Return the tokens that can be added now, with some kept for the tool calls that are left."""
    return REQUEST_TOKENS - count_conversation(ctx) - TOKENS_PER_CALL * count_calls_left(ctx)


def count_conversation(ctx: RunContext[DocumentAgentDeps]) -> int:
    """Return the tokens of the conversation so far, as Groq counted them for its last response."""
    response = ctx.messages[-1]
    if response.usage.total_tokens:
        return response.usage.total_tokens
    # Groq gives no count with a response that it rejected. Then assume that the request was full.
    calls = "".join(call.args_as_json_str() for call in response.tool_calls)
    return REQUEST_TOKENS + estimate_tokens(calls)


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
