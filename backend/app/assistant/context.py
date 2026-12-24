"""Which passages the model sees, so that the conversation fits in one request to Groq."""

from collections.abc import Collection, Sequence
from dataclasses import replace

import structlog
from pydantic_ai import RetryModelRequest, RunContext
from pydantic_ai.capabilities import Hooks
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    ThinkingPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models import ModelRequestContext

from app.assistant.deps import DocumentAgentDeps
from app.assistant.groq_limits import (
    CORRECTION_TOKENS,
    REQUEST_TOKENS,
    SMALLER_ATTEMPTS,
    TOKENS_PER_CALL,
    count_calls_left,
    estimate_tokens,
    get_excess,
)
from app.retrieval.passages import SourcePassage

log = structlog.get_logger()

fitting = Hooks()
# What the note about the removed passages adds to a request, at most.
NOTE_TOKENS = 100


def show_passages(
    ctx: RunContext[DocumentAgentDeps], found: Sequence[SourcePassage], keep: Sequence[str]
) -> str:
    """Write out the passages for the model, and give each new one an ID that it can cite.

    When there is no room for one, earlier passages that are not in keep are removed, oldest first.
    Those that a rejected answer cites stay, because the model needs them to correct it.
    If it still does not fit, it is left out, and the model is told which filing it was from.
    """
    deps = ctx.deps
    ids = {passage.chunk_id: passage_id for passage_id, passage in deps.passages.items()}
    repeated = {ids.get(passage.chunk_id) for passage in found}.intersection(deps.visible)
    needed = {*keep, *repeated, *deps.cited}
    removable = [each for each in deps.visible if each not in needed]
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
        blocks.append(describe_left_out(ctx, left_out))
    return "\n\n".join(blocks)


def describe_left_out(ctx: RunContext[DocumentAgentDeps], left_out: Sequence[str]) -> str:
    filings = ", ".join(dict.fromkeys(left_out))
    note = (
        f"Note: there was no room for {len(left_out)} more, from {filings}. They may have what you "
        "need, so do not say that the filings lack something for that year. The next two "
        "filings often have its figures too, so look there first."
    )
    if count_calls_left(ctx):
        return (
            f"{note} If they do not, search again for only that company and "
            "year, and keep fewer passages."
        )
    return f"{note} Say that you did not see all passages for it."


def make_room(ctx: RunContext[DocumentAgentDeps], message: str, keep: Collection[str]) -> None:
    """Remove passages that are not in keep, oldest first, until this message to the model fits.

    The message asks for a correction, so the room is for that and for the new answer. The model's
    earlier reasoning is not sent with it, which gives some room too.
    """
    removable = [each for each in ctx.deps.visible if each not in keep]
    room = CORRECTION_TOKENS - count_conversation(ctx) - estimate_tokens(message)
    room += count_reasoning(ctx.messages)
    removed = []
    while room < 0 and removable:
        removed.append(removable.pop(0))
        room += hide(ctx.deps, removed[-1])
    if removed:
        log.info("made_room", removed=removed)


@fitting.on.model_request_error
async def make_smaller(
    ctx: RunContext[DocumentAgentDeps], *, request_context: ModelRequestContext, error: Exception
) -> ModelResponse:
    """When Groq refuses a request as too large, take passages out and send it again.

    Groq counts more than we do, and only says how much when it refuses a request.
    """
    excess = get_excess(error)
    if excess is None or len(ctx.deps.dropped) == SMALLER_ATTEMPTS:
        raise error
    removed = drop_passages(ctx.deps, excess + NOTE_TOKENS)
    if not removed:
        raise error
    ctx.deps.dropped.append(removed)
    log.info("request_made_smaller", over_by=excess, removed=removed)
    raise RetryModelRequest


@fitting.on.prepare_model_request
async def leave_out_dropped(
    ctx: RunContext[DocumentAgentDeps], request_context: ModelRequestContext
) -> ModelRequestContext:
    """Write the request without the passages that were taken out, and tell the model.

    Every attempt starts again from the full request, also after waiting for Groq.
    """
    if request_context.attempt == 1:
        ctx.deps.dropped.clear()
    if ctx.deps.dropped:
        *earlier, last = shorten_messages(ctx, request_context.messages)
        note = UserPromptPart(describe_dropped(ctx))
        request_context.messages = [*earlier, replace(last, parts=[*last.parts, note])]
    return request_context


def describe_dropped(ctx: RunContext[DocumentAgentDeps]) -> str:
    *others, last = [passage_id for removed in ctx.deps.dropped for passage_id in removed]
    names = f"{', '.join(others)} and {last} were" if others else f"{last} was"
    note = (
        f"Note: {names} removed, because the request was too large. Do not cite what you no longer "
        "see, and do not say that the filings lack it."
    )
    if count_calls_left(ctx):
        return f"{note} If you need it, search again and keep fewer passages."
    return note


def drop_passages(deps: DocumentAgentDeps, tokens: int) -> list[str]:
    """Remove passages that free this many tokens, or none if that is not possible.

    Those that the model did not keep go first, oldest first. What a rejected answer cites stays.
    """
    removable = [each for each in deps.visible if each not in deps.cited]
    removable.sort(key=lambda each: each in deps.keep)
    sizes = {each: count_passage(deps, each) for each in removable}
    if sum(sizes.values()) < tokens:
        return []
    removed = []
    while tokens > 0:
        removed.append(removable.pop(0))
        tokens -= sizes[removed[-1]]
        deps.visible.remove(removed[-1])
    return removed


def hide(deps: DocumentAgentDeps, passage_id: str) -> int:
    """Take a passage out of what the model sees, and return how many tokens that frees."""
    deps.visible.remove(passage_id)
    return count_passage(deps, passage_id)


def count_passage(deps: DocumentAgentDeps, passage_id: str) -> int:
    return estimate_tokens(write_out(passage_id, deps.passages[passage_id]))


def count_conversation(ctx: RunContext[DocumentAgentDeps]) -> int:
    """Return the tokens of the conversation so far, as Groq counted them for its last response."""
    response = ctx.messages[-1]
    if response.usage.total_tokens:
        return response.usage.total_tokens
    # Groq gives no count with a response that it rejected. Then assume that the request was full.
    calls = "".join(call.args_as_json_str() for call in response.tool_calls)
    return REQUEST_TOKENS + estimate_tokens(calls)


def count_reasoning(messages: Sequence[ModelMessage]) -> int:
    """Estimate the tokens of the reasoning that a correction leaves out."""
    return sum(
        estimate_tokens(part.content)
        for message in messages
        if isinstance(message, ModelResponse)
        for part in message.parts
        if part not in leave_out_reasoning(message).parts
    )


def shorten_messages(
    ctx: RunContext[DocumentAgentDeps], messages: list[ModelMessage]
) -> list[ModelMessage]:
    """Leave out what makes room: removed passages, and in a correction the earlier reasoning."""
    return [shorten_message(ctx.deps, message) for message in messages]


def shorten_message(deps: DocumentAgentDeps, message: ModelMessage) -> ModelMessage:
    if isinstance(message, ModelRequest):
        return replace(message, parts=[shorten(deps, part) for part in message.parts])
    # Between searches, the model may still need its reasoning.
    return leave_out_reasoning(message) if deps.has_failed_check else message


def leave_out_reasoning(message: ModelResponse) -> ModelResponse:
    others = [part for part in message.parts if not isinstance(part, ThinkingPart)]
    # A response with nothing else stays as it is, because an empty one means nothing to Groq.
    return replace(message, parts=others) if others else message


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
