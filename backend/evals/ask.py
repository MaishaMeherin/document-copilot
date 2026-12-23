"""Ask the agent one question, and print its tool calls, answer, citations and token usage.

It only reads the database. Each question makes 2 to 8 Groq requests, and Groq allows 100 a day.
It also allows 8,000 tokens a minute. When they are used up, the agent waits, for up to a minute
at a time, and prints that it does. Run from backend/ with:
    uv run evals/ask.py "How much did Apple spend on R&D in fiscal 2025?"
"""

import argparse
import asyncio
import sys
from collections.abc import Sequence

from pydantic_ai import capture_run_messages
from pydantic_ai.messages import ModelMessage, ModelResponse

from app.assistant.agent import AssistantError, answer_question
from app.assistant.deps import DocumentAgentDeps
from app.assistant.outputs import GroundedAnswer
from app.database.engine import create_search_engine
from app.retrieval.embeddings import load_model
from app.retrieval.passages import SourcePassage
from app.retrieval.retriever import DocumentRetriever


def main() -> None:
    parser = argparse.ArgumentParser(description="Ask the agent one question about the filings.")
    parser.add_argument("question")
    sys.exit(asyncio.run(ask(parser.parse_args().question)))


async def ask(question: str) -> str | None:
    """Print the answer, or return what went wrong. The agent logs its tool calls as it runs."""
    engine = create_search_engine().execution_options(postgresql_readonly=True)
    deps = DocumentAgentDeps(DocumentRetriever(engine, load_model()))
    # Unlike the result, the messages are also there when the run fails.
    with capture_run_messages() as messages:
        try:
            result = await answer_question(question, deps)
        except AssistantError as error:
            return str(error)
        finally:
            print_usage(messages)
            await engine.dispose()
    return print_answer(result.output, deps.passages)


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


def print_answer(answer: GroundedAnswer, passages: dict[str, SourcePassage]) -> str | None:
    """Print the answer and its citations, or return which cited passages do not exist."""
    print(f"\n=== Answer ===\n{answer.answer}\n\n=== Citations ===")
    unknown = []
    for citation in answer.citations:
        passage = passages.get(citation.passage_id)
        if passage is None:
            unknown.append(citation.passage_id)
            continue
        print(
            f"[{citation.passage_id}] {passage.company}, fiscal year {passage.fiscal_year}, "
            f"page {passage.page or 'not numbered'}\n"
            f"    “{citation.quote}”\n    {passage.source_url}"
        )
    if not answer.citations:
        print("None")
    return (
        f"The answer cites passages it was never shown: {', '.join(unknown)}" if unknown else None
    )


if __name__ == "__main__":
    main()
