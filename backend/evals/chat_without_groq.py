"""Start the real app with a stand-in for the model, to try the chat without using up Groq's limit.

The search, the grounding check and saving are the real ones, so conversations are saved in the
live database. It never calls Groq. Run from backend/, and use the frontend as always:
    uv run evals/chat_without_groq.py

A word in the question chooses what happens. Without one of these, the answer is a short one.
    table     a long answer with a table and 15 calculations
    long      the same with seven columns, and with every passage found as a source
    cover     an answer from a page without a number
    wait      Groq's limit per minute is reached, so the agent waits for 20 seconds
    correct   the first answer fails the check, and the second passes
    wrong     both answers fail the check
    nothing   the filings do not answer the question
    crash     an unexpected failure

The frontend's tests play back replies that were recorded with it. Record them again when what the
chat sends has changed. This only reads the database:
    uv run evals/chat_without_groq.py --record ../frontend/e2e/replies
"""

import argparse
import asyncio
import re
from collections.abc import Callable, Sequence
from pathlib import Path
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import uvicorn
from pydantic_ai import models
from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.messages import (
    ModelMessage,
    ModelResponse,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel

from app.assistant.agent import agent
from app.chat.orchestrator import run_turn
from app.chat.streaming import encode_events
from app.database import chats
from app.database.engine import create_search_engine
from app.main import app
from app.retrieval.embeddings import load_model
from app.retrieval.retriever import DocumentRetriever

# Seconds before each response, so that the steps can be seen.
PAUSE = 1.5
# Over 15 seconds, after which the chat repeats its last step.
WAIT = 20

# In millions of dollars, by year: net sales and operating income of each segment.
SEGMENTS = ("North America", "International", "AWS")
RESULTS = {
    2021: [(279_833, 7_271), (127_787, -924), (62_202, 18_532)],
    2022: [(315_880, -2_847), (118_007, -7_746), (80_096, 22_841)],
    2023: [(352_828, 14_877), (131_200, -2_656), (90_757, 24_631)],
    2024: [(387_497, 24_967), (142_906, 3_792), (107_556, 39_834)],
    2025: [(426_305, 29_619), (161_894, 4_750), (128_725, 45_606)],
}

# The passages that the tools returned so far, by ID.
Shown = dict[str, str]

# The runs that were already asked to wait.
have_waited: set[str | None] = set()


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the chat without calling Groq.")
    parser.add_argument("--record", type=Path, help="save the replies to this folder instead")
    folder = parser.parse_args().record
    models.ALLOW_MODEL_REQUESTS = False
    with agent.override(model=MODEL):
        if folder:
            asyncio.run(record(folder))
        else:
            uvicorn.run(app, port=8000)


async def record(folder: Path) -> None:
    """Save what the chat sends for each word, one file each, without saving the chats."""
    engine = create_search_engine().execution_options(postgresql_readonly=True)
    retriever = DocumentRetriever(engine, load_model())
    with patch.object(chats, "save_turn", AsyncMock()):
        for word in ("short", *WRITERS):
            turn = run_turn(engine, retriever, uuid4(), uuid4(), word)
            events = [event async for event in encode_events(turn)]
            (folder / f"{word}.txt").write_text("".join(events), encoding="utf-8")
    await engine.dispose()


async def respond(messages: Sequence[ModelMessage], info: AgentInfo) -> ModelResponse:
    await asyncio.sleep(PAUSE)
    parts = [part for message in messages for part in message.parts]
    question = next(part.content for part in parts if isinstance(part, UserPromptPart))
    write = next((WRITERS[word] for word in WRITERS if word in str(question).lower()), write_short)
    step = sum(isinstance(message, ModelResponse) for message in messages)
    if write is write_after_waiting and step == 1:
        wait_once(messages[0].run_id)
    return ModelResponse([write(step, read_passages(parts))])


def read_passages(parts: Sequence[object]) -> Shown:
    results = [part.content for part in parts if isinstance(part, ToolReturnPart)]
    # The text before the first ID is not a passage.
    pieces = [re.split(r"(?m)^\[(P\d+)\] ", str(result))[1:] for result in results]
    return {each[at]: each[at + 1] for each in pieces for at in range(0, len(each), 2)}


def cite(shown: Shown, *words: str) -> str:
    """Return the ID of the first passage that has all these words."""
    return next(each for each, text in shown.items() if all(word in text for word in words))


def search(query: str, **filters: object) -> ToolCallPart:
    return ToolCallPart("search_filings", {"query": query, "keep": [], **filters})


def give(answer: str, calculations: Sequence[str] = (), answered: bool = True) -> ToolCallPart:
    cited = dict.fromkeys(re.findall(r"P\d+", answer))
    output = {
        "answer": answer,
        "calculations": [*calculations],
        "citations": [{"passage_id": each} for each in cited],
        "answered": answered,
    }
    return ToolCallPart("final_result", output)


def write_short(step: int, shown: Shown, amount: str = "$34,550") -> ToolCallPart:
    if step == 0:
        return search(
            "research and development expense",
            tickers=["AAPL"],
            fiscal_years=[2025],
            section="management_discussion",
        )
    figures, reason = cite(shown, "34,550"), cite(shown, "headcount-related")
    return give(
        f"Apple spent {amount} million on R&D in fiscal 2025 [{figures}]. The growth came mainly "
        f"from headcount-related expenses and infrastructure-related costs [{reason}]."
    )


def write_table(step: int, shown: Shown) -> ToolCallPart:
    if step == 0:
        return search_segments()
    return give(*compare_segments(shown))


def write_long(step: int, shown: Shown) -> ToolCallPart:
    """The table with two more columns, and a line for every other passage."""
    if step == 0:
        return search_segments()
    answer, calculations = compare_segments(shown, more_columns=True)
    others = [each for each in shown if f"[{each}]" not in answer]
    lines = [f"- The filings say more about the segments here [{each}]." for each in others]
    return give("\n".join([answer, "", "Where to read on:", "", *lines]), calculations)


def search_segments() -> ToolCallPart:
    return search(
        "operating income and net sales by segment: North America, International, AWS",
        tickers=["AMZN"],
        fiscal_years=[*RESULTS],
        section="financial_statements",
    )


def compare_segments(shown: Shown, more_columns: bool = False) -> tuple[str, list[str]]:
    """Return the answer and its calculations."""
    rows = []
    losses = []
    calculations = []
    for year, results in RESULTS.items():
        for segment, (sales, income) in zip(SEGMENTS, results, strict=True):
            margin = f"{income / sales:.1%}"
            sold, earned = write_amount(sales), write_amount(income)
            source = cite(shown, sold, earned)
            row = f"| {year} | {segment} | {sold} [{source}] | {earned} [{source}] | {margin} |"
            if more_columns:
                result = "Operating loss" if income < 0 else "Operating profit"
                row += f" {result} | In the note on segments, next to the other segments |"
            rows.append(row)
            calculations.append(f"{earned} / {sold} = {margin} [{source}]")
            if income < 0:
                losses.append(f"- **{year}:** {segment}, ${earned} million [{source}]")
    header = (
        "| Fiscal year | Segment | Net sales ($ millions) | Operating income ($ millions) "
        "| Operating margin (calculated) |"
    )
    rule = "| - | - | - | - | - |"
    if more_columns:
        header += " Result | Where the filing reports it |"
        rule += " - | - |"
    answer = [
        "### Segment results, fiscal 2021 to 2025",
        "",
        "**AWS had an operating profit in every year**, and the other segments did not.",
        "",
        header,
        rule,
        *rows,
        "",
        "Losses outside AWS:",
        "",
        *losses,
    ]
    return "\n".join(answer), calculations


def write_about_cover(step: int, shown: Shown) -> ToolCallPart:
    if step == 0:
        return search(
            "large accelerated filer, emerging growth company, check mark",
            tickers=["AAPL"],
            fiscal_years=[2025],
        )
    return give(
        "The cover says whether Apple is a large accelerated filer "
        f"[{cite(shown, 'large accelerated filer')}]."
    )


def write_amount(millions: int) -> str:
    return f"{millions:,}" if millions >= 0 else f"({-millions:,})"


def write_after_waiting(step: int, shown: Shown) -> ToolCallPart:
    return write_short(step, shown)


def wait_once(run_id: str | None) -> None:
    if run_id not in have_waited:
        have_waited.add(run_id)
        raise ModelHTTPError(429, "stand-in", retry_after=WAIT)


def write_with_correction(step: int, shown: Shown) -> ToolCallPart:
    return write_short(step, shown, amount="$34,550" if step == 2 else "$43,550")


def write_wrong(step: int, shown: Shown) -> ToolCallPart:
    return write_short(step, shown, amount="$43,550")


def write_nothing(step: int, shown: Shown) -> ToolCallPart:
    if step == 0:
        return search("iPhone units sold", tickers=["AAPL"], fiscal_years=[2025])
    return give(
        "I did not find how many iPhones Apple sold in the filings. They only report net sales.",
        answered=False,
    )


def crash(step: int, shown: Shown) -> ToolCallPart:
    raise RuntimeError("This detail must not reach the browser")


WRITERS: dict[str, Callable[[int, Shown], ToolCallPart]] = {
    "table": write_table,
    "long": write_long,
    "cover": write_about_cover,
    "wait": write_after_waiting,
    "correct": write_with_correction,
    "wrong": write_wrong,
    "nothing": write_nothing,
    "crash": crash,
}
MODEL = FunctionModel(respond)


if __name__ == "__main__":
    main()
