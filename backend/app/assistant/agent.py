"""The agent that answers questions from the filings, using a model hosted by Groq."""

from collections.abc import Sequence
from pathlib import Path

import pydantic_ai
import structlog
from pydantic_ai import Agent, ModelRetry, RunContext
from pydantic_ai.exceptions import ModelHTTPError, UsageLimitExceeded
from pydantic_ai.models.groq import GroqModel
from pydantic_ai.providers.groq import GroqProvider
from pydantic_ai.run import AgentRunResult
from pydantic_ai.settings import ModelSettings
from pydantic_ai.usage import UsageLimits

from app.assistant.deps import DocumentAgentDeps
from app.assistant.outputs import GroundedAnswer
from app.config import settings
from app.retrieval.passages import SearchFilters, Section, SourcePassage

log = structlog.get_logger()

# Otherwise it prints a banner in a terminal, and checks for updates online every day.
pydantic_ai.BANNER_ENABLED = False

INSTRUCTIONS = Path(__file__).with_name("instructions.md").read_text(encoding="utf-8")

# Every request sends the earlier passages again, and Groq limits the tokens per minute.
PASSAGES_PER_SEARCH = 5
LIMITS = UsageLimits(request_limit=4, tool_calls_limit=3)

NOTHING_FOUND = (
    "No filing matches these filters. There are only 10-Ks of AAPL, AMZN, GOOGL, MSFT and NVDA, "
    "for fiscal years 2021 to 2025."
)


LAST_CALL = (
    "Note: that was your last tool call. Call `final_result` now. If the passages do not answer "
    "the question, say that you did not find it in the filings."
)


class AssistantError(Exception):
    """No answer could be given. The message is written for the user."""


def count_requests_left(ctx: RunContext[DocumentAgentDeps]) -> int:
    return LIMITS.request_limit - ctx.usage.requests


def choose_settings(ctx: RunContext[DocumentAgentDeps]) -> ModelSettings:
    return ModelSettings(
        # By default the Groq library waits up to a minute and tries again, without telling anyone.
        max_retries=0,
        # "none" rules out the search tools, which leaves only the answer. Otherwise the model may
        # use its last request for another search, and give no answer at all.
        tool_choice="none" if count_requests_left(ctx) == 1 else "auto",
    )


agent = Agent(
    GroqModel(settings.groq_model, provider=GroqProvider(api_key=settings.groq_api_key)),
    deps_type=DocumentAgentDeps,
    output_type=GroundedAnswer,
    instructions=INSTRUCTIONS,
    model_settings=choose_settings,
)


async def answer_question(question: str, deps: DocumentAgentDeps) -> AgentRunResult[GroundedAnswer]:
    try:
        return await agent.run(question, deps=deps, usage_limits=LIMITS)
    except UsageLimitExceeded as error:
        raise AssistantError(
            f"No answer after {LIMITS.tool_calls_limit} searches. Try a narrower question, such as "
            "one about a single company and year."
        ) from error
    except ModelHTTPError as error:
        if error.status_code == 429:
            wait = f"{error.retry_after:.0f} seconds" if error.retry_after else "a minute"
            raise AssistantError(f"Groq's usage limit was reached. Try again in {wait}.") from error
        # One request over the limit for a whole minute, so waiting would not help.
        if error.status_code == 413:
            raise AssistantError(
                "This question needs more text than Groq accepts at once. Try a narrower question, "
                "such as one about a single company and year."
            ) from error
        raise


@agent.tool
async def search_filings(
    ctx: RunContext[DocumentAgentDeps],
    query: str,
    tickers: list[str] | None = None,
    fiscal_years: list[int] | None = None,
    section: Section | None = None,
) -> str:
    """Search the filings by meaning and by keywords, and return the best passages.

    Args:
        query: What to look for, as a question or in the words a filing would use.
        tickers: Only these companies, such as ["AAPL"]. Leave out for all.
        fiscal_years: Only the filings for these fiscal years, such as [2025]. Leave out for all.
        section: Only this part of the filings. Leave out unless other parts get in the way.
    """
    log.info(
        "search_filings", query=query, tickers=tickers, fiscal_years=fiscal_years, section=section
    )
    filters = SearchFilters(tickers or (), fiscal_years or (), section)
    passages = await ctx.deps.retriever.search(query, filters, limit=PASSAGES_PER_SEARCH)
    return add_calls_left(ctx, show_passages(ctx.deps, passages) if passages else NOTHING_FOUND)


@agent.tool
async def read_surrounding_chunks(ctx: RunContext[DocumentAgentDeps], passage_id: str) -> str:
    """Read the passages just before and just after one that you already have.

    Args:
        passage_id: The ID of that passage, such as "P3".
    """
    log.info("read_surrounding_chunks", passage_id=passage_id)
    passage = ctx.deps.passages.get(passage_id)
    if passage is None:
        known = ", ".join(ctx.deps.passages) or "none yet, so search first"
        problem = f"There is no passage {passage_id}. The passages you have: {known}."
        raise ModelRetry(add_calls_left(ctx, problem))
    passages = await ctx.deps.retriever.read_surrounding(passage.chunk_id)
    return add_calls_left(ctx, show_passages(ctx.deps, passages))


def add_calls_left(ctx: RunContext[DocumentAgentDeps], result: str) -> str:
    """Tell the model how many tool calls it has left, because it does not keep count."""
    left = count_requests_left(ctx) - 1  # one request is for the answer
    note = f"Note: tool calls left: {left}." if left else LAST_CALL
    return f"{result}\n\n{note}"


def show_passages(deps: DocumentAgentDeps, passages: Sequence[SourcePassage]) -> str:
    """Write out the passages for the model, and give each new one an ID that it can cite."""
    shown = {passage.chunk_id: passage_id for passage_id, passage in deps.passages.items()}
    blocks = []
    new = []
    for passage in passages:
        if passage.chunk_id in shown:
            blocks.append(f"[{shown[passage.chunk_id]}] You already have this passage.")
            continue
        passage_id = f"P{len(deps.passages) + 1}"
        deps.passages[passage_id] = passage
        blocks.append(f"[{passage_id}] {describe(passage)}\n{passage.text}")
        new.append(f"{passage_id} {passage.ticker} {passage.fiscal_year} p. {passage.page}")
    log.info("passages_shown", new=new)
    return "\n\n".join(blocks)


def describe(passage: SourcePassage) -> str:
    page = f"page {passage.page}" if passage.page else "unnumbered page"
    source = f"{passage.company} ({passage.ticker}), fiscal year {passage.fiscal_year}, {page}"
    return f"{source}, {passage.section}" if passage.section else source
