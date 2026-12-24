"""The agent that answers questions from the filings, using a model hosted by Groq."""

from pathlib import Path

import pydantic_ai
import structlog
from pydantic_ai import Agent, ModelRetry, RunContext
from pydantic_ai.capabilities import ProcessHistory
from pydantic_ai.exceptions import ModelHTTPError, UnexpectedModelBehavior, UsageLimitExceeded
from pydantic_ai.models.groq import GroqModel
from pydantic_ai.providers.groq import GroqProvider
from pydantic_ai.run import AgentRunResult
from pydantic_ai.settings import ModelSettings

from app.assistant.context import make_room, remove_passages, show_passages
from app.assistant.deps import DocumentAgentDeps
from app.assistant.groq_limits import (
    LIMITS,
    MOST_CALLS,
    count_calls_left,
    describe_limit,
    waiting,
)
from app.assistant.outputs import GroundedAnswer
from app.config import settings
from app.grounding.validator import find_cited_ids, find_problems
from app.retrieval.passages import SearchFilters, Section

log = structlog.get_logger()

# Otherwise it prints a banner in a terminal, and checks for updates online every day.
pydantic_ai.BANNER_ENABLED = False

INSTRUCTIONS = Path(__file__).with_name("instructions.md").read_text(encoding="utf-8")

# Two for each year when a question is about one company in all five. Two was the best trade-off
# between evidence and tokens in a test on the brief's questions.
PASSAGES_PER_SEARCH = 10
PASSAGES_PER_FILING = 5

NOTHING_FOUND = (
    "No filing matches these filters. There are only 10-Ks of AAPL, AMZN, GOOGL, MSFT and NVDA, "
    "for fiscal years 2021 to 2025."
)


LAST_CALL = (
    "Note: that was your last tool call. Call `final_result` now. If the passages do not answer "
    "the question, say that you did not find it in the filings."
)

CORRECTION = (
    "This answer was not accepted, because the passages do not support all of it:\n{problems}\n"
    "Correct these and call `final_result` once more, with the whole answer. Leave out what the "
    "passages do not support."
)


class AssistantError(Exception):
    """No answer could be given. The message is written for the user."""


def choose_settings(ctx: RunContext[DocumentAgentDeps]) -> ModelSettings:
    return ModelSettings(
        # The Groq library would otherwise wait and try again itself, without telling anyone.
        # wait_for_groq does that instead, and logs it.
        max_retries=0,
        # "none" rules out the search tools, which leaves only the answer. Otherwise the model may
        # use its last requests for more searches, and give no answer at all.
        tool_choice="auto" if count_calls_left(ctx) else "none",
    )


agent = Agent(
    GroqModel(settings.groq_model, provider=GroqProvider(api_key=settings.groq_api_key)),
    deps_type=DocumentAgentDeps,
    output_type=GroundedAnswer,
    instructions=INSTRUCTIONS,
    model_settings=choose_settings,
    # Malformed answers and those that fail check_answer share this. The default is 1, which would
    # leave no correction after a malformed one.
    retries={"output": 2},
    capabilities=[waiting, ProcessHistory(remove_passages)],
)


async def answer_question(question: str, deps: DocumentAgentDeps) -> AgentRunResult[GroundedAnswer]:
    try:
        return await agent.run(question, deps=deps, usage_limits=LIMITS)
    except (UsageLimitExceeded, UnexpectedModelBehavior) as error:
        raise AssistantError(
            f"The model gave no usable answer, after at most {MOST_CALLS} searches. Ask again, or "
            "try a narrower question, such as one about a single company and year."
        ) from error
    except ModelHTTPError as error:
        if error.status_code == 429:
            raise AssistantError(describe_limit(error)) from error
        # One request over the limit for a whole minute, so waiting would not help.
        if error.status_code == 413:
            raise AssistantError(
                "This question needs more text than Groq accepts at once. Try a narrower question, "
                "such as one about a single company and year."
            ) from error
        raise


@agent.output_validator
def check_answer(ctx: RunContext[DocumentAgentDeps], answer: GroundedAnswer) -> GroundedAnswer:
    """Let only an answer through that its passages support. The model may correct it once."""
    problems = find_problems(answer, ctx.deps.passages)
    if not problems:
        log.info(
            "answer_passed_check",
            answered=answer.answered,
            citations=len(answer.citations),
            calculations=len(answer.calculations),
        )
        return answer
    log.info(
        "answer_failed_check",
        problems=problems,
        answer=answer.answer,
        calculations=answer.calculations,
    )
    if ctx.deps.has_failed_check:
        raise AssistantError(
            "The model's answer did not match the filings, even after a correction, so it is not "
            "shown. Ask again, or try a narrower question, such as one about a single company and "
            "year."
        )
    ctx.deps.has_failed_check = True
    correction = CORRECTION.format(problems="\n".join(f"- {problem}" for problem in problems))
    cited = [citation.passage_id for citation in answer.citations]
    make_room(ctx, correction, keep=cited + find_cited_ids(answer))
    raise ModelRetry(correction)


@agent.tool
async def search_filings(
    ctx: RunContext[DocumentAgentDeps],
    query: str,
    keep: list[str],
    tickers: list[str] | None = None,
    fiscal_years: list[int] | None = None,
    section: Section | None = None,
) -> str:
    """Search the filings by meaning and by keywords, and return the best passages.

    Up to 10 filings are searched one by one, and each gives its best passages. With more than 10,
    only the best passages overall are returned, so some filings may be missing.

    Args:
        query: One topic to look for, in the words a filing would use.
        keep: The IDs of all earlier passages that you still need, such as ["P1", "P4"]. If there
            is no room for new ones, the others are removed.
        tickers: All the companies that the topic concerns, such as ["AAPL", "MSFT"]. Leave out
            for all.
        fiscal_years: All the fiscal years that the topic concerns, in one call, such as
            [2021, 2022, 2023, 2024, 2025]. Leave out for all.
        section: Only this part of the filings, by its name here and not as "Item 8". Leave out
            unless other parts get in the way.
    """
    log.info(
        "search_filings",
        query=query,
        keep=keep,
        tickers=tickers,
        fiscal_years=fiscal_years,
        section=section,
    )
    filters = SearchFilters(tickers or (), fiscal_years or (), section)
    passages = await ctx.deps.retriever.search_each_filing(
        query, filters, limit=PASSAGES_PER_SEARCH, per_filing=PASSAGES_PER_FILING
    )
    return add_calls_left(ctx, show_passages(ctx, passages, keep) if passages else NOTHING_FOUND)


@agent.tool
async def read_surrounding_chunks(
    ctx: RunContext[DocumentAgentDeps], passage_id: str, keep: list[str]
) -> str:
    """Read the passages just before and just after one that you already have.

    Args:
        passage_id: The ID of that passage, such as "P3".
        keep: The IDs of all earlier passages that you still need, such as ["P1", "P4"]. If there
            is no room for new ones, the others are removed.
    """
    log.info("read_surrounding_chunks", passage_id=passage_id, keep=keep)
    passage = ctx.deps.passages.get(passage_id)
    if passage is None:
        known = ", ".join(ctx.deps.passages) or "none yet, so search first"
        problem = f"There is no passage {passage_id}. The passages you have: {known}."
        raise ModelRetry(add_calls_left(ctx, problem))
    passages = await ctx.deps.retriever.read_surrounding(passage.chunk_id)
    return add_calls_left(ctx, show_passages(ctx, passages, keep))


def add_calls_left(ctx: RunContext[DocumentAgentDeps], result: str) -> str:
    """Tell the model how many tool calls it has left, because it does not keep count."""
    left = count_calls_left(ctx)
    note = f"Note: tool calls left: {left}." if left else LAST_CALL
    return f"{result}\n\n{note}"
