"""Ask the agent one question, and print its tool calls, answer, sources and token usage.

It only reads the database. Each question makes 2 to 9 Groq requests, and Groq allows 100 a day.
It also allows 8,000 tokens a minute. When they are used up, the agent waits, for up to a minute
at a time, and prints that it does. Run from backend/ with:
    uv run evals/ask.py "How much did Apple spend on R&D in fiscal 2025?"
Add --save answer.json to keep the result with its passages, also if there is no answer.
In a notebook, the steps appear below the cell as they happen:
    from evals.ask import ask
    await ask("How much did Apple spend on R&D in fiscal 2025?")
"""

import argparse
import asyncio
import json
import sys
import textwrap
import time
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

import structlog
from pydantic_ai import capture_run_messages
from pydantic_ai.messages import ModelMessage, ModelResponse

from app.assistant.agent import AssistantError, answer_question
from app.assistant.deps import DocumentAgentDeps
from app.assistant.outputs import GroundedAnswer
from app.database.engine import create_search_engine
from app.retrieval.embeddings import load_model
from app.retrieval.passages import SourcePassage
from app.retrieval.retriever import DocumentRetriever

log = structlog.get_logger()

# How many characters of each cited passage are printed.
PASSAGE_START = 200


def main() -> None:
    parser = argparse.ArgumentParser(description="Ask the agent one question about the filings.")
    parser.add_argument("question")
    parser.add_argument("--save", type=Path, help="a JSON file for the answer and its passages")
    arguments = parser.parse_args()
    sys.exit(asyncio.run(ask(arguments.question, arguments.save)))


async def ask(question: str, save_to: Path | None = None) -> str | None:
    """Print the answer, or return what went wrong. The agent logs its tool calls as it runs."""
    started = time.perf_counter()
    log.info("question_asked", question=question)
    engine = create_search_engine().execution_options(postgresql_readonly=True)
    deps = DocumentAgentDeps(DocumentRetriever(engine, load_model()))
    answer = problem = None
    # Unlike the result, the messages are also there when the run fails.
    with capture_run_messages() as messages:
        try:
            answer = (await answer_question(question, deps)).output
        except AssistantError as error:
            problem = str(error)
        finally:
            seconds = round(time.perf_counter() - started, 1)
            log.info("finished", seconds=seconds)
            print_usage(messages)
            if save_to:
                save(save_to, question, answer, problem, deps, messages, seconds)
            await engine.dispose()
    if answer:
        print_answer(answer, deps.passages)
    return problem


def save(
    path: Path,
    question: str,
    answer: GroundedAnswer | None,
    problem: str | None,
    deps: DocumentAgentDeps,
    messages: Sequence[ModelMessage],
    seconds: float,
) -> None:
    usages = [message.usage for message in messages if isinstance(message, ModelResponse)]
    result = {
        "question": question,
        "asked_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "seconds": seconds,
        # One for each response of Groq. It gives no count with one that it rejected.
        "tokens": [
            {
                "in": usage.input_tokens,
                "cached": usage.cache_read_tokens,
                "out": usage.output_tokens,
            }
            for usage in usages
        ],
        "problem": problem,
        "answer": answer.model_dump() if answer else None,
        # All that were shown, by the ID that the answer cites.
        "passages": {each: found.model_dump(mode="json") for each, found in deps.passages.items()},
    }
    path.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def print_usage(messages: Sequence[ModelMessage]) -> None:
    responses = [message for message in messages if isinstance(message, ModelResponse)]
    usages = [response.usage for response in responses]
    print("\n=== Tokens per Groq request ===")
    for number, usage in enumerate(usages, start=1):
        cached = f"{usage.cache_read_tokens:,} cached"
        print(f"{number}. {usage.input_tokens:,} in ({cached}), {usage.output_tokens:,} out")
        # Groq gives no token count with a response that it rejected.
        if not usage.total_tokens:
            print(f"   Groq rejected this response: {responses[number - 1].parts}")
    total = sum(usage.total_tokens for usage in usages)
    cached = sum(usage.cache_read_tokens for usage in usages)
    print(f"Total: {total:,}, or {total - cached:,} without the cached ones")


def print_answer(answer: GroundedAnswer, passages: dict[str, SourcePassage]) -> None:
    """Print the answer, its citations and its calculations. The agent has already checked them."""
    print(f"\n=== Answer ===\n{answer.answer}\n\n=== Citations ===")
    for citation in answer.citations:
        passage = passages[citation.passage_id]
        print(
            f"[{citation.passage_id}] {passage.company}, fiscal year {passage.fiscal_year}, "
            f"page {passage.page or 'not numbered'}\n"
            f"    {textwrap.shorten(passage.text, PASSAGE_START)}\n    {passage.source_url}"
        )
    if not answer.citations:
        print("None")
    if answer.calculations:
        print("\n=== Calculations ===", *answer.calculations, sep="\n")


if __name__ == "__main__":
    main()
