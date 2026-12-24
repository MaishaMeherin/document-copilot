"""This test reads the live database and changes nothing. A stand-in model replaces Groq."""

import asyncio

import pytest
from pydantic_ai.messages import ModelMessage, ModelResponse, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from app.assistant.agent import agent, answer_question
from app.assistant.deps import DocumentAgentDeps
from app.database.engine import create_search_engine
from app.retrieval.embeddings import load_model
from app.retrieval.retriever import DocumentRetriever

pytestmark = pytest.mark.integration

QUESTION = "How much did Apple spend on R&D in fiscal 2025?"


def test_tools_find_the_answer_in_the_live_filings() -> None:
    """The search finds why R&D grew, on page 24. The table with the amount is next to it."""
    calls = iter(
        [
            ToolCallPart(
                "search_filings",
                {"query": QUESTION, "keep": [], "tickers": ["AAPL"], "fiscal_years": [2025]},
            ),
            ToolCallPart("read_surrounding_chunks", {"passage_id": "P1", "keep": ["P1"]}),
            ToolCallPart("final_result", {"answer": "", "citations": [], "answered": False}),
        ]
    )

    def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        return ModelResponse(parts=[next(calls)])

    async def run() -> DocumentAgentDeps:
        engine = create_search_engine().execution_options(postgresql_readonly=True)
        deps = DocumentAgentDeps(DocumentRetriever(engine, load_model()))
        with agent.override(model=FunctionModel(respond)):
            await answer_question(QUESTION, deps)
        await engine.dispose()
        return deps

    passages = asyncio.run(run()).passages
    assert list(passages) == [f"P{number}" for number in range(1, len(passages) + 1)]
    assert {(passage.ticker, passage.fiscal_year) for passage in passages.values()} == {
        ("AAPL", 2025)
    }
    amounts = [passage for passage in passages.values() if "$34,550" in passage.text]
    assert [passage.page for passage in amounts] == [24]
