"""What the user reads while the agent works.

Nothing that the model wrote may be in these texts, because it is not checked: not its search words,
and only companies and years that there are.
"""

from collections.abc import Collection, Sequence
from math import ceil

from pydantic_ai import RunContext

from app.assistant.deps import DocumentAgentDeps

TICKERS = ("AAPL", "AMZN", "GOOGL", "MSFT", "NVDA")
FISCAL_YEARS = range(2021, 2026)

READING_AROUND = "Reading the text around a passage"


def describe_request(ctx: RunContext[DocumentAgentDeps]) -> str:
    """Say what the model does with its next response."""
    if ctx.deps.has_failed_check:
        return "Correcting the answer"
    return "Reading the passages found" if ctx.deps.passages else "Reading your question"


def describe_search(tickers: Collection[str] | None, fiscal_years: Collection[int] | None) -> str:
    companies = [each for each in TICKERS if each in (tickers or ())]
    years = [each for each in FISCAL_YEARS if each in (fiscal_years or ())]
    text = "Searching the 10-Ks"
    if companies:
        text += f" of {join(companies)}"
    if years:
        text += f" for fiscal {join_years(years)}"
    return text


def describe_wait(seconds: float) -> str:
    return f"Waiting for Groq's limit per minute, about {ceil(seconds)} seconds"


def join_years(years: Sequence[int]) -> str:
    first, last = years[0], years[-1]
    is_range = len(years) > 2 and last - first == len(years) - 1
    return f"{first} to {last}" if is_range else join([str(year) for year in years])


def join(words: Sequence[str]) -> str:
    *others, last = words
    return f"{', '.join(others)} and {last}" if others else last
