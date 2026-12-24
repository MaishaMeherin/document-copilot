import asyncio
import json
import re
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from types import SimpleNamespace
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
from structlog.testing import capture_logs

from app.assistant import groq_limits
from app.assistant.agent import (
    INSTRUCTIONS,
    LAST_CALL,
    NOTHING_FOUND,
    AssistantError,
    agent,
    answer_question,
)
from app.assistant.deps import DocumentAgentDeps
from app.assistant.groq_limits import MOST_CALLS, estimate_tokens
from app.assistant.outputs import Citation, GroundedAnswer
from app.grounding.calculations import check_calculations
from app.grounding.figures import read_passage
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


def write_answer(text: str, *cited: str, answered: bool = True) -> GroundedAnswer:
    citations = [Citation(passage_id=passage_id) for passage_id in cited]
    return GroundedAnswer(answer=text, citations=citations, answered=answered)


ANSWER = write_answer("R&D expense grew [P1].", "P1")
# None of the passages above has this figure.
UNSUPPORTED = write_answer("R&D expense was $34,550 million [P1].", "P1")
NOT_FOUND = write_answer("I did not find this in the filings.", answered=False)


class StandInRetriever:
    """Returns these passages, one list per call, and records what it was asked."""

    def __init__(self, *results: Sequence[SourcePassage]) -> None:
        self.results = iter(results)
        self.calls: list[object] = []

    async def search_each_filing(
        self, question: str, filters: SearchFilters, limit: int, per_filing: int
    ) -> Sequence[SourcePassage]:
        self.calls.append((question, filters, limit, per_filing))
        return next(self.results)

    async def read_surrounding(self, chunk_id: UUID) -> Sequence[SourcePassage]:
        self.calls.append(chunk_id)
        return next(self.results)


class StandInModel:
    """Makes these calls, one per request, and records what it was told."""

    def __init__(self, *calls: ToolCallPart) -> None:
        self.calls = iter(calls)
        self.told: list[ToolReturnPart] = []
        # For each request, all the tool results that were sent with it.
        self.seen: list[list[str]] = []
        self.instructions: str | None = None
        self.requests = 0

    def respond(self, messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        self.instructions = info.instructions
        self.requests += 1
        results = [part for message in messages for part in message.parts]
        self.seen.append([part.content for part in results if isinstance(part, ToolReturnPart)])
        last = messages[-1].parts
        self.told += [part for part in last if isinstance(part, ToolReturnPart)]
        return ModelResponse(parts=[next(self.calls)])


def search(query: str = "R&D", keep: Sequence[str] = (), **filters: object) -> ToolCallPart:
    return ToolCallPart("search_filings", {"query": query, "keep": [*keep], **filters})


def read_around(passage_id: str, keep: Sequence[str] = ()) -> ToolCallPart:
    return ToolCallPart("read_surrounding_chunks", {"passage_id": passage_id, "keep": [*keep]})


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
    assert retriever.calls == [("R&D", filters, 10, 5)]
    assert model.told[0].content == (
        "[P1] Apple Inc. (AAPL), fiscal year 2025, page 24, Item 7. > Research and Development\n"
        "Text of chunk 1\n\n"
        "[P2] Apple Inc. (AAPL), fiscal year 2025, page 24, Item 7. > Research and Development\n"
        "Text of chunk 2\n\n"
        "Note: tool calls left: 5."
    )
    # A citation such as P1 can be looked up here afterwards.
    assert deps.passages == {"P1": ONE, "P2": TWO}
    assert "Use only what the passages say" in model.instructions


def test_filters_are_optional_and_may_be_null() -> None:
    retriever = StandInRetriever([ONE], [ONE])
    model = StandInModel(search(), search(tickers=None, fiscal_years=None, section=None), give())
    run(model, DocumentAgentDeps(retriever))
    assert retriever.calls == [("R&D", SearchFilters(), 10, 5)] * 2


def test_says_what_there_is_when_no_filing_matches() -> None:
    model = StandInModel(search(tickers=["TSLA"]), give(NOT_FOUND))
    assert run(model, DocumentAgentDeps(StandInRetriever([]))) == NOT_FOUND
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
        "Note: tool calls left: 5."
    )


def test_allows_six_tool_calls_and_then_an_answer() -> None:
    model = StandInModel(*[search()] * 6, give())
    assert run(model, DocumentAgentDeps(StandInRetriever(*[[ONE]] * 6))) == ANSWER
    assert f"at most {MOST_CALLS} tool calls" in model.instructions


def test_says_how_many_tool_calls_are_left() -> None:
    # A failed tool call also uses up a request.
    model = StandInModel(search(), read_around("P9"), *[search()] * 4, give())
    run(model, DocumentAgentDeps(StandInRetriever(*[[ONE]] * 5)))
    notes = [part.content.split("\n\n")[-1] for part in model.told]
    assert notes == [*(f"Note: tool calls left: {left}." for left in range(5, 0, -1)), LAST_CALL]


def test_a_model_that_never_answers_is_stopped() -> None:
    retriever = StandInRetriever(*[[ONE]] * 9)
    model = StandInModel(*[search()] * 9)
    with pytest.raises(AssistantError, match="no usable answer, after at most 6 searches"):
        run(model, DocumentAgentDeps(retriever))
    assert model.requests == 9


def test_the_model_can_correct_an_answer_that_fails_the_check() -> None:
    model = StandInModel(search(), give(UNSUPPORTED), give())
    assert run(model, DocumentAgentDeps(StandInRetriever([ONE]))) == ANSWER
    told = model.told[-1]
    assert (told.tool_name, told.outcome) == ("final_result", "retried")
    assert "- $34,550 million is not in P1, which you cite for it." in told.content


def test_an_answer_that_stays_wrong_is_not_given() -> None:
    model = StandInModel(search(), *[give(UNSUPPORTED)] * 2, give())
    with pytest.raises(AssistantError, match="did not match the filings, even after a correction"):
        run(model, DocumentAgentDeps(StandInRetriever([ONE])))
    # The good answer after it is never asked for, because there is only one correction.
    assert model.requests == 3


def test_the_model_may_search_again_to_correct_its_answer() -> None:
    supported = make_passage(2, text="R&D expense was $34,550 million.")
    corrected = write_answer("R&D expense was $34,550 million [P2].", "P2")
    model = StandInModel(search(), give(UNSUPPORTED), search("total"), give(corrected))
    assert run(model, DocumentAgentDeps(StandInRetriever([ONE], [supported]))) == corrected


def test_the_instructions_name_what_the_check_needs() -> None:
    assert 'write "(calculated)" right after it' in INSTRUCTIONS
    assert INSTRUCTIONS.count("set `answered` to false") == 2
    # The example has the form that the check can read.
    (example,) = re.findall(r'in `calculations`.*?"(.*? = .*?)"', INSTRUCTIONS)
    passage = read_passage("| (in millions) | 2023 |\n| Net sales | 90,757 |\n| Income | 24,631 |")
    assert [each.problem for each in check_calculations([example], {"P5": passage})] == [None]


def test_every_question_can_be_corrected_once() -> None:
    for _ in range(2):
        model = StandInModel(search(), give(UNSUPPORTED), give())
        assert run(model, DocumentAgentDeps(StandInRetriever([ONE]))) == ANSWER


@pytest.mark.parametrize("call", [search("research", ["P1"]), read_around("P2", ["P1"])])
def test_the_model_no_longer_sees_a_passage_that_made_room(call: ToolCallPart) -> None:
    # Two of these fit, but not three.
    big = [
        make_passage(number, text=f"Text of chunk {number}" + " word" * 2400)
        for number in (1, 2, 3)
    ]
    model = StandInModel(search(), call, give())
    deps = DocumentAgentDeps(StandInRetriever(big[:2], big[2:]))
    run(model, deps)
    first, second = model.seen[-1]
    assert "Text of chunk 1" in first and "Text of chunk 3" in second
    assert "[P2] Removed." in first and "Text of chunk 2" not in first
    # It can still be looked up, in case the answer cites it.
    assert list(deps.passages.values()) == big


# Below, the real Groq client runs, but its requests go to a stand-in server.


@pytest.fixture
def groq_requests() -> Iterator[list[httpx.Request]]:
    with models.override_allow_model_requests(True):
        yield []


@contextmanager
def use_groq(handle: Callable[[httpx.Request], httpx.Response]) -> Iterator[None]:
    http_client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    provider = GroqProvider(groq_client=AsyncGroq(api_key="x", http_client=http_client))
    with agent.override(model=GroqModel("openai/gpt-oss-120b", provider=provider)):
        yield


def ask_groq(
    requests: list[httpx.Request], *responses: httpx.Response, found: Sequence[SourcePassage] = ()
) -> GroundedAnswer:
    """Ask a question. The server gives these responses in turn, and every search finds the same."""

    def handle(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return responses[len(requests) - 1]

    with use_groq(handle):
        deps = DocumentAgentDeps(StandInRetriever(*[found] * len(responses)))
        return asyncio.run(answer_question("How much was R&D?", deps)).output


def make_refusal(status: int, **headers: str) -> httpx.Response:
    error = {"message": "Limit 8000, Requested 9000", "type": "tokens", "code": "limit"}
    return httpx.Response(status, json={"error": error}, headers=headers)


def make_reply(call: ToolCallPart, tokens: int = 1000) -> httpx.Response:
    function = {"name": call.tool_name, "arguments": call.args_as_json_str()}
    message = {
        "role": "assistant",
        "tool_calls": [{"id": call.tool_call_id, "type": "function", "function": function}],
    }
    choice = {"index": 0, "finish_reason": "tool_calls", "message": message}
    details = {"id": "1", "object": "chat.completion", "created": 1, "model": "stand-in"}
    written = 50 + estimate_tokens(call.args_as_json_str())
    usage = {"prompt_tokens": tokens, "completion_tokens": written}
    usage["total_tokens"] = tokens + written
    return httpx.Response(200, json={**details, "choices": [choice], "usage": usage})


def test_after_six_tool_calls_it_must_answer(groq_requests: list[httpx.Request]) -> None:
    replies = [make_reply(call) for call in (*[search()] * 6, give())]
    assert ask_groq(groq_requests, *replies, found=[ONE]) == ANSWER

    bodies = [json.loads(request.content) for request in groq_requests]
    answer = {"type": "function", "function": {"name": "final_result"}}
    assert [body["tool_choice"] for body in bodies] == ["required"] * 6 + [answer]
    # The list of tools stays the same, because Groq only caches what comes before a change.
    assert all(body["tools"] == bodies[0]["tools"] for body in bodies)
    assert bodies[-1]["messages"][-1]["content"].endswith(LAST_CALL)


@pytest.fixture
def waits(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """Record how long the agent waits for Groq, without waiting."""
    seconds: list[float] = []

    async def sleep(delay: float) -> None:
        seconds.append(delay)

    monkeypatch.setattr(groq_limits, "asyncio", SimpleNamespace(sleep=sleep))
    return seconds


def test_waits_when_groq_is_busy(groq_requests: list[httpx.Request], waits: list[float]) -> None:
    busy = [make_refusal(429, **{"retry-after": seconds}) for seconds in ("13", "2", "1")]
    replies = [make_reply(search()), *busy, *[make_reply(search())] * 5, make_reply(give())]
    # The refused requests do not count towards the limit of 9 for each question.
    assert ask_groq(groq_requests, *replies, found=[ONE]) == ANSWER
    assert waits == [13, 2, 1]
    assert len({request.content for request in groq_requests[1:5]}) == 1


def test_logs_each_step(groq_requests: list[httpx.Request], waits: list[float]) -> None:
    busy = make_refusal(429, **{"retry-after": "13"})
    replies = [make_reply(search()), busy, make_reply(give(UNSUPPORTED)), make_reply(give())]
    with capture_logs() as logs:
        ask_groq(groq_requests, *replies, found=[ONE])
    assert [each["event"] for each in logs] == [
        "asking_groq",
        "groq_replied",
        "search_filings",
        "passages_shown",
        "asking_groq",
        "waiting_for_groq",
        "groq_replied",
        "answer_failed_check",
        "asking_groq",
        "groq_replied",
        "answer_passed_check",
    ]
    assert [each["request"] for each in logs if each["event"] == "asking_groq"] == [1, 2, 3]
    assert logs[1]["tokens_in"] == 1000


def test_does_not_wait_for_ever(groq_requests: list[httpx.Request], waits: list[float]) -> None:
    with pytest.raises(AssistantError, match="Try again in 13 seconds"):
        ask_groq(groq_requests, *[make_refusal(429, **{"retry-after": "13"})] * 5)
    assert waits == [13, 13, 13]


def test_does_not_wait_for_the_daily_limit(
    groq_requests: list[httpx.Request], waits: list[float]
) -> None:
    with pytest.raises(AssistantError, match="daily limit was reached. Try again in 13 minutes"):
        ask_groq(groq_requests, make_refusal(429, **{"retry-after": "754"}))
    assert waits == []


def test_groq_may_not_say_how_long_to_wait(
    groq_requests: list[httpx.Request], waits: list[float]
) -> None:
    with pytest.raises(AssistantError, match="Try again in a minute"):
        ask_groq(groq_requests, make_refusal(429))
    assert waits == []


def count_tokens(body: dict) -> int:
    texts = [json.dumps(body["tools"])]
    for message in body["messages"]:
        texts.append(message.get("content") or "")
        texts += [call["function"]["arguments"] for call in message.get("tool_calls", [])]
    return sum(estimate_tokens(text) for text in texts)


def test_no_request_is_larger_than_groq_accepts(groq_requests: list[httpx.Request]) -> None:
    """The worst case: long passages, a long question, and a model that keeps everything."""
    numbers = iter(range(1, 1000))
    row = "| - Research and development | $34,550 | 10% | $31,370 | 5% | $29,915 |\n"
    found = [[make_passage(next(numbers), text=row * 17) for _ in range(10)] for _ in range(6)]
    deps = DocumentAgentDeps(StandInRetriever(*found))
    sizes = []

    def handle(request: httpx.Request) -> httpx.Response:
        sizes.append(count_tokens(json.loads(request.content)))
        # It also reasons at length before every call.
        call = search("research and development " * 50, keep=deps.passages)
        return make_reply(call if len(sizes) < 7 else give(), tokens=sizes[-1])

    with use_groq(handle):
        asyncio.run(answer_question("How much was R&D? " * 220, deps))
    assert len(sizes) == 7
    assert max(sizes) < 8000
    # It also uses the room that there is.
    assert sizes[-1] > 6000


def make_rejection(call: ToolCallPart) -> httpx.Response:
    """What Groq sends when the model calls a tool wrongly. It has no token count."""
    failed = json.dumps({"name": call.tool_name, "arguments": call.args_as_dict()})
    error = {"message": "Tool call validation failed", "type": "invalid_request_error"}
    error |= {"code": "tool_use_failed", "failed_generation": failed}
    return httpx.Response(400, json={"error": error})


# The model sometimes calls a tool with this name, which does not exist.
WRONG_ANSWER = ToolCallPart("json", ANSWER.model_dump())


def test_a_rejected_answer_gets_another_try(groq_requests: list[httpx.Request]) -> None:
    replies = [*[make_reply(search())] * 6, make_rejection(WRONG_ANSWER), make_reply(give())]
    assert ask_groq(groq_requests, *replies, found=[ONE]) == ANSWER
    # The model is told what was wrong, and still cannot search.
    last = json.loads(groq_requests[-1].content)
    assert "json" in last["messages"][-1]["content"]
    assert last["tool_choice"]["function"]["name"] == "final_result"


# One without its citations, which Pydantic AI refuses itself if Groq lets it through.
MALFORMED = ToolCallPart("final_result", {"answer": "R&D expense grew [P1]."})


@pytest.mark.parametrize(
    "answers",
    [
        [make_reply(give(UNSUPPORTED)), make_rejection(WRONG_ANSWER)],
        [make_rejection(WRONG_ANSWER), make_reply(give(UNSUPPORTED))],
        [make_reply(give(UNSUPPORTED)), make_reply(MALFORMED)],
        [make_reply(MALFORMED), make_reply(give(UNSUPPORTED))],
        # Groq can also reject one that Pydantic AI accepts, and then gives no token count.
        [make_rejection(give(UNSUPPORTED)), make_rejection(WRONG_ANSWER)],
    ],
)
def test_a_rejection_does_not_use_up_the_correction(
    groq_requests: list[httpx.Request], answers: list[httpx.Response]
) -> None:
    replies = [*[make_reply(search())] * 6, *answers, make_reply(give())]
    assert ask_groq(groq_requests, *replies, found=[ONE]) == ANSWER


SAVED = json.loads(
    (Path(__file__).parents[1] / "grounding" / "amazon_answer.json").read_text(encoding="utf-8")
)


def test_a_long_answer_can_be_corrected_within_the_limit(
    groq_requests: list[httpx.Request],
) -> None:
    """The real Amazon answer, whose margins are neither marked nor explained."""
    found = [SourcePassage(**passage) for passage in SAVED["passages"].values()]
    cited = [citation["passage_id"] for citation in SAVED["citations"]]
    # P5 is only cited in the list, and P1 only in the text. Neither may make room.
    first = write_answer(SAVED["answer"].replace(" [P5]", ""), *[c for c in cited if c != "P1"])
    marked = SAVED["answer"].replace("Operating Margin |", "Operating Margin (calculated) |")
    corrected = write_answer(marked, *cited)
    corrected.calculations = SAVED["calculations"]
    rejected = ToolCallPart("json", corrected.model_dump())
    calls = [*[search(keep=cited)] * 6, give(first), rejected, give(corrected)]
    deps = DocumentAgentDeps(StandInRetriever(*[found[i : i + 4] for i in range(0, 24, 4)]))
    sizes = []
    visible = []

    def handle(request: httpx.Request) -> httpx.Response:
        sizes.append(count_tokens(json.loads(request.content)))
        visible.append([*deps.visible])
        call = calls[len(sizes) - 1]
        return make_rejection(call) if call is rejected else make_reply(call, tokens=sizes[-1])

    with use_groq(handle):
        assert asyncio.run(answer_question(SAVED["question"], deps)).output == corrected
    assert list(deps.passages.values()) == found
    written = estimate_tokens(give(corrected).args_as_json_str())
    # The conversation, the first answer, its problems and the new answer.
    assert sizes[7] + written < 8000
    # Also when Groq rejects the correction, and the model has to write it again.
    assert max(sizes) < 8000
    # Only the oldest passages that the answer does not cite made room.
    removed = [each for each in visible[6] if each not in visible[7]]
    assert removed and removed == [each for each in visible[6] if each not in cited][: len(removed)]


def test_says_so_when_every_answer_is_rejected(groq_requests: list[httpx.Request]) -> None:
    replies = [make_reply(search()), *[make_rejection(WRONG_ANSWER)] * 8]
    with pytest.raises(AssistantError, match="no usable answer"):
        ask_groq(groq_requests, *replies, found=[ONE])


def test_says_when_a_request_is_too_large_for_groq(groq_requests: list[httpx.Request]) -> None:
    with pytest.raises(AssistantError, match="more text than Groq accepts"):
        ask_groq(groq_requests, make_refusal(413))


def test_other_groq_errors_are_not_hidden(groq_requests: list[httpx.Request]) -> None:
    with pytest.raises(ModelHTTPError, match="401"):
        ask_groq(groq_requests, make_refusal(401))


def test_the_first_search_has_room_for_ten_usual_passages(
    groq_requests: list[httpx.Request],
) -> None:
    # Half of the saved chunks are shorter than this: 185 tokens.
    text = "Research and development expense was $34,550 million in 2025. " * 13
    found = [make_passage(number, text=text) for number in range(1, 11)]
    deps = DocumentAgentDeps(StandInRetriever(found))
    calls = [search(), give()]

    def handle(request: httpx.Request) -> httpx.Response:
        groq_requests.append(request)
        tokens = count_tokens(json.loads(request.content))
        return make_reply(calls[len(groq_requests) - 1], tokens=tokens)

    with use_groq(handle):
        asyncio.run(answer_question("How much was R&D?", deps))
    assert len(deps.visible) == 10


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
    assert set(citation["properties"]) == {"passage_id"}
    filters = tools["search_filings"]["parameters"]["properties"]
    assert set(Section) <= set(filters["section"]["anyOf"][0]["enum"])
    assert all(description["description"] for description in filters.values())
