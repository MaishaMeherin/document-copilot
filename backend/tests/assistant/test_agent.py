import asyncio
import json
from collections.abc import Iterator, Sequence
from datetime import date
from uuid import UUID

import httpx
import pytest
from groq import AsyncGroq
from pydantic_ai import models
from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.messages import (
    ModelMessage,
    ModelResponse,
    ToolCallPart,
    ToolReturnPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.models.groq import GroqModel
from pydantic_ai.providers.groq import GroqProvider

from app.assistant.agent import (
    INSTRUCTIONS,
    LAST_CALL,
    LIMITS,
    NOTHING_FOUND,
    AssistantError,
    agent,
    answer_question,
)
from app.assistant.deps import DocumentAgentDeps
from app.assistant.outputs import Citation, GroundedAnswer
from app.retrieval.passages import SearchFilters, Section, SourcePassage


def make_passage(number: int, **details: object) -> SourcePassage:
    return SourcePassage(
        **{
            "chunk_id": UUID(int=number),
            "ticker": "AAPL",
            "company": "Apple Inc.",
            "fiscal_year": 2025,
            "filing_date": date(2025, 10, 31),
            "page": 24,
            "section": "Item 7. > Research and Development",
            "text": f"Text of chunk {number}",
            "source_url": "https://www.sec.gov/aapl.htm",
            **details,
        }
    )


ONE, TWO, THREE = (make_passage(number) for number in (1, 2, 3))
ANSWER = GroundedAnswer(
    answer="R&D expense was $34,550 million [P1].",
    citations=[Citation(passage_id="P1", quote="Research and development | $34,550")],
)


class StandInRetriever:
    """Returns these passages, one list per call, and records what it was asked."""

    def __init__(self, *results: Sequence[SourcePassage]) -> None:
        self.results = iter(results)
        self.calls: list[object] = []

    async def search(
        self, question: str, filters: SearchFilters, limit: int
    ) -> Sequence[SourcePassage]:
        self.calls.append((question, filters, limit))
        return next(self.results)

    async def read_surrounding(self, chunk_id: UUID) -> Sequence[SourcePassage]:
        self.calls.append(chunk_id)
        return next(self.results)


class StandInModel:
    """Makes these calls, one per request, and records what it was told."""

    def __init__(self, *calls: ToolCallPart) -> None:
        self.calls = iter(calls)
        self.told: list[ToolReturnPart] = []
        self.instructions: str | None = None
        self.requests = 0

    def respond(self, messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        self.instructions = info.instructions
        self.requests += 1
        last = messages[-1].parts
        self.told += [part for part in last if isinstance(part, ToolReturnPart)]
        return ModelResponse(parts=[next(self.calls)])


def search(query: str = "R&D", **filters: object) -> ToolCallPart:
    return ToolCallPart("search_filings", {"query": query, **filters})


def read_around(passage_id: str) -> ToolCallPart:
    return ToolCallPart("read_surrounding_chunks", {"passage_id": passage_id})


def give(answer: GroundedAnswer = ANSWER) -> ToolCallPart:
    return ToolCallPart("final_result", answer.model_dump())


def run(model: StandInModel, deps: DocumentAgentDeps) -> GroundedAnswer:
    with agent.override(model=FunctionModel(model.respond)):
        return asyncio.run(answer_question("How much was R&D?", deps)).output


def test_answers_from_the_passages_that_a_search_finds() -> None:
    retriever = StandInRetriever([ONE, TWO])
    deps = DocumentAgentDeps(retriever)
    model = StandInModel(
        search(tickers=["AAPL"], fiscal_years=[2025], section="management_discussion"), give()
    )

    assert run(model, deps) == ANSWER

    filters = SearchFilters(["AAPL"], [2025], Section.MANAGEMENT_DISCUSSION)
    assert retriever.calls == [("R&D", filters, 5)]
    assert model.told[0].content == (
        "[P1] Apple Inc. (AAPL), fiscal year 2025, page 24, Item 7. > Research and Development\n"
        "Text of chunk 1\n\n"
        "[P2] Apple Inc. (AAPL), fiscal year 2025, page 24, Item 7. > Research and Development\n"
        "Text of chunk 2\n\n"
        "Note: tool calls left: 2."
    )
    # A citation such as P1 can be looked up here afterwards.
    assert deps.passages == {"P1": ONE, "P2": TWO}
    assert "Use only what the passages say" in model.instructions


def test_filters_are_optional_and_may_be_null() -> None:
    retriever = StandInRetriever([ONE], [ONE])
    model = StandInModel(search(), search(tickers=None, fiscal_years=None, section=None), give())
    run(model, DocumentAgentDeps(retriever))
    assert retriever.calls == [("R&D", SearchFilters(), 5)] * 2


def test_says_what_there_is_when_no_filing_matches() -> None:
    model = StandInModel(search(tickers=["TSLA"]), give())
    run(model, DocumentAgentDeps(StandInRetriever([])))
    assert model.told[0].content.startswith(NOTHING_FOUND)
    for ticker in ("AAPL", "AMZN", "GOOGL", "MSFT", "NVDA"):
        assert ticker in NOTHING_FOUND
        assert ticker in model.instructions


def test_a_passage_keeps_its_id_and_is_sent_once() -> None:
    model = StandInModel(search(), search("research"), give())
    deps = DocumentAgentDeps(StandInRetriever([ONE, TWO], [TWO, THREE]))
    run(model, deps)
    repeated, new, _ = model.told[1].content.split("\n\n")
    assert repeated == "[P2] You already have this passage."
    assert new.startswith("[P3] ") and new.endswith("Text of chunk 3")
    assert deps.passages == {"P1": ONE, "P2": TWO, "P3": THREE}


def test_reads_around_a_passage() -> None:
    retriever = StandInRetriever([TWO], [ONE, THREE])
    model = StandInModel(search(), read_around("P1"), give())
    deps = DocumentAgentDeps(retriever)
    run(model, deps)
    assert retriever.calls[1] == TWO.chunk_id
    assert deps.passages == {"P1": TWO, "P2": ONE, "P3": THREE}


def test_an_unknown_passage_id_is_an_error_the_model_can_correct() -> None:
    retriever = StandInRetriever([ONE, TWO], [THREE])
    model = StandInModel(search(), read_around("P9"), read_around("P2"), give())
    assert run(model, DocumentAgentDeps(retriever)) == ANSWER
    assert model.told[1].outcome == "retried"
    assert model.told[1].content.startswith(
        "There is no passage P9. The passages you have: P1, P2."
    )
    assert retriever.calls[1:] == [TWO.chunk_id]


def test_a_passage_without_page_or_section_can_be_shown() -> None:
    model = StandInModel(search(), give())
    cover = make_passage(1, page=None, section=None)
    run(model, DocumentAgentDeps(StandInRetriever([cover])))
    assert model.told[0].content == (
        "[P1] Apple Inc. (AAPL), fiscal year 2025, unnumbered page\nText of chunk 1\n\n"
        "Note: tool calls left: 2."
    )


def test_allows_three_tool_calls_and_then_an_answer() -> None:
    model = StandInModel(search(), search(), search(), give())
    assert run(model, DocumentAgentDeps(StandInRetriever([ONE], [ONE], [ONE]))) == ANSWER
    assert f"at most {LIMITS.tool_calls_limit} tool calls" in model.instructions


def test_says_how_many_tool_calls_are_left() -> None:
    # A failed tool call also uses up a request.
    model = StandInModel(search(), read_around("P9"), search(), give())
    run(model, DocumentAgentDeps(StandInRetriever([ONE], [ONE])))
    notes = [part.content.split("\n\n")[-1] for part in model.told]
    assert notes == ["Note: tool calls left: 2.", "Note: tool calls left: 1.", LAST_CALL]


def test_a_model_that_never_answers_is_stopped() -> None:
    retriever = StandInRetriever([ONE], [ONE], [ONE], [ONE])
    model = StandInModel(search(), search(), search(), search(), search())
    with pytest.raises(AssistantError, match="No answer after 3 searches"):
        run(model, DocumentAgentDeps(retriever))
    assert len(retriever.calls) == 3
    assert model.requests == 4


# Below, the real Groq client runs, but its requests go to a stand-in server.


@pytest.fixture
def groq_requests() -> Iterator[list[httpx.Request]]:
    with models.override_allow_model_requests(True):
        yield []


def ask_groq(
    requests: list[httpx.Request], *responses: httpx.Response, found: Sequence[SourcePassage] = ()
) -> GroundedAnswer:
    """Ask a question. The server gives these responses in turn, and every search finds the same."""

    def handle(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return responses[len(requests) - 1]

    http_client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    provider = GroqProvider(groq_client=AsyncGroq(api_key="x", http_client=http_client))
    with agent.override(model=GroqModel("openai/gpt-oss-120b", provider=provider)):
        deps = DocumentAgentDeps(StandInRetriever(*[found] * len(responses)))
        return asyncio.run(answer_question("How much was R&D?", deps)).output


def make_refusal(status: int, **headers: str) -> httpx.Response:
    error = {"message": "Limit 8000, Requested 9000", "type": "tokens", "code": "limit"}
    return httpx.Response(status, json={"error": error}, headers=headers)


def make_reply(call: ToolCallPart) -> httpx.Response:
    function = {"name": call.tool_name, "arguments": call.args_as_json_str()}
    message = {
        "role": "assistant",
        "tool_calls": [{"id": call.tool_call_id, "type": "function", "function": function}],
    }
    choice = {"index": 0, "finish_reason": "tool_calls", "message": message}
    details = {"id": "1", "object": "chat.completion", "created": 1, "model": "stand-in"}
    return httpx.Response(200, json={**details, "choices": [choice]})


def test_the_last_request_must_be_the_answer(groq_requests: list[httpx.Request]) -> None:
    replies = [make_reply(call) for call in (search(), search(), search(), give())]
    assert ask_groq(groq_requests, *replies, found=[ONE]) == ANSWER

    bodies = [json.loads(request.content) for request in groq_requests]
    answer = {"type": "function", "function": {"name": "final_result"}}
    assert [body["tool_choice"] for body in bodies] == ["required"] * 3 + [answer]
    # The list of tools stays the same, because Groq only caches what comes before a change.
    assert all(body["tools"] == bodies[0]["tools"] for body in bodies)
    assert bodies[-1]["messages"][-1]["content"].endswith(LAST_CALL)


def test_says_how_long_to_wait_when_groq_refuses(groq_requests: list[httpx.Request]) -> None:
    with pytest.raises(AssistantError, match="Try again in 13 seconds"):
        ask_groq(groq_requests, make_refusal(429, **{"retry-after": "13"}))
    # The library would otherwise wait and try twice more.
    assert len(groq_requests) == 1


def test_groq_may_not_say_how_long_to_wait(groq_requests: list[httpx.Request]) -> None:
    with pytest.raises(AssistantError, match="Try again in a minute"):
        ask_groq(groq_requests, make_refusal(429))


def test_says_when_a_request_is_too_large_for_groq(groq_requests: list[httpx.Request]) -> None:
    with pytest.raises(AssistantError, match="more text than Groq accepts"):
        ask_groq(groq_requests, make_refusal(413))


def test_other_groq_errors_are_not_hidden(groq_requests: list[httpx.Request]) -> None:
    with pytest.raises(ModelHTTPError, match="401"):
        ask_groq(groq_requests, make_refusal(401))


def test_groq_gets_complete_tool_descriptions(groq_requests: list[httpx.Request]) -> None:
    with pytest.raises(AssistantError):
        ask_groq(groq_requests, make_refusal(429))
    body = json.loads(groq_requests[0].content)
    tools = {tool["function"]["name"]: tool["function"] for tool in body["tools"]}
    assert set(tools) == {"search_filings", "read_surrounding_chunks", "final_result"}
    # Unless it is told the name, the model often calls a tool "json", which Groq refuses.
    system = [message["content"] for message in body["messages"] if message["role"] == "system"]
    assert INSTRUCTIONS.strip() in system
    assert "`final_result`" in INSTRUCTIONS
    # The model does not see definitions that are only referred to, so it would have to guess.
    assert "$ref" not in json.dumps(tools)
    citation = tools["final_result"]["parameters"]["properties"]["citations"]["items"]
    assert set(citation["properties"]) == {"passage_id", "quote"}
    filters = tools["search_filings"]["parameters"]["properties"]
    assert set(Section) <= set(filters["section"]["anyOf"][0]["enum"])
    assert all(description["description"] for description in filters.values())
