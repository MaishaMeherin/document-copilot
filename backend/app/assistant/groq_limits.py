"""Working within Groq's free limits: 8,000 tokens a minute, and 100 requests a day."""

import asyncio
import re
from math import ceil

import structlog
from pydantic_ai import RetryModelRequest, RunContext
from pydantic_ai.capabilities import Hooks
from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.messages import ModelResponse
from pydantic_ai.models import ModelRequestContext
from pydantic_ai.usage import UsageLimits

from app.assistant.deps import DocumentAgentDeps
from app.assistant.progress import describe_request, describe_wait

log = structlog.get_logger()

# At least 11 questions a day. A simple one needs only 2 requests.
LIMITS = UsageLimits(request_limit=9)
# The last requests are only for the answer: one to give it, one to correct it if it fails the
# grounding check, and a spare. Groq sometimes rejects one, because the model called a tool that
# does not exist or left something out.
ANSWER_REQUESTS = 3
MOST_CALLS = LIMITS.request_limit - ANSWER_REQUESTS

# Groq refuses a request over 8,000 tokens, however long we wait. The rest is for the answer, and
# because estimate_tokens can be 7% too low for a conversation.
REQUEST_TOKENS = 7000
# When the model must correct its answer, more is left for the new one. A long answer took 1,726
# tokens with its reasoning, and calculations add about 20 each.
CORRECTION_TOKENS = 6000
# What each further tool call adds besides passages: the model's reasoning, the call and the notes.
TOKENS_PER_CALL = 300

# A limit per minute is over within this many seconds. A longer wait means a limit per day.
LONGEST_WAIT = 60
# Others who use the same key can take the tokens that we waited for.
ATTEMPTS = 4
# How often a request that Groq refuses as too large is sent again with fewer passages.
SMALLER_ATTEMPTS = 2

waiting = Hooks()


@waiting.on.before_model_request
async def log_request(
    ctx: RunContext[DocumentAgentDeps], request_context: ModelRequestContext
) -> ModelRequestContext:
    ctx.deps.report(describe_request(ctx))
    log.info("asking_groq", request=ctx.usage.requests + 1, at_most=LIMITS.request_limit)
    return request_context


@waiting.on.after_model_request
async def log_response(
    ctx: RunContext, *, request_context: ModelRequestContext, response: ModelResponse
) -> ModelResponse:
    # What it called is logged by the tool, or by the check of the answer.
    usage = response.usage
    log.info("groq_replied", tokens_in=usage.input_tokens, tokens_out=usage.output_tokens)
    return response


@waiting.on.model_request_error
async def wait_for_groq(
    ctx: RunContext[DocumentAgentDeps], *, request_context: ModelRequestContext, error: Exception
) -> ModelResponse:
    """When Groq says that a limit per minute is reached, wait and send the same request again."""
    seconds = get_wait(error)
    # Those that were too large do not count, because Groq did not ask to wait then.
    attempt = request_context.attempt - len(ctx.deps.dropped)
    if seconds is None or seconds > LONGEST_WAIT or attempt == ATTEMPTS:
        raise error
    log.info("waiting_for_groq", seconds=seconds)
    ctx.deps.report(describe_wait(seconds))
    await asyncio.sleep(seconds)
    ctx.deps.report(describe_request(ctx))
    raise RetryModelRequest


def count_calls_left(ctx: RunContext) -> int:
    """Return how many more tool calls the model may make before it must answer."""
    return max(0, MOST_CALLS - ctx.usage.requests)


def get_wait(error: Exception) -> float | None:
    """Return how many seconds Groq asks us to wait, if it does."""
    if isinstance(error, ModelHTTPError) and error.status_code == 429:
        return error.retry_after
    return None


def get_excess(error: Exception) -> int | None:
    """Return how many tokens over the limit a request was, if Groq refused it as too large."""
    if not isinstance(error, ModelHTTPError) or error.status_code != 413:
        return None
    # Only Groq's message has the numbers, such as "Limit 8000, Requested 8045".
    sizes = re.search(r"Limit (\d+), Requested (\d+)", str(error.body))
    return int(sizes[2]) - int(sizes[1]) if sizes else None


def describe_limit(error: ModelHTTPError) -> str:
    seconds = get_wait(error)
    if seconds is None:
        return "Groq's usage limit was reached. Try again in a minute."
    if seconds > LONGEST_WAIT:
        return f"Groq's daily limit was reached. Try again in {ceil(seconds / 60)} minutes."
    return f"Groq is busy with other questions. Try again in {ceil(seconds)} seconds."


def estimate_tokens(text: str) -> int:
    """Estimate the model's tokens, without its 27 MB tokenizer.

    It mostly has one token for a word, a sign or three digits. Measured on 1,749 chunks, the
    total was right, and groups of 15 chunks were at most 7% off.
    """
    return len(re.findall(r"\d{1,3}|[^\W\d]{1,10}|[^\w\s]", text))
