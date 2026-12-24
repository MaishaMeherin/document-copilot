import ast
import json
import re
from datetime import date
from pathlib import Path
from uuid import UUID

import pytest
from pydantic_ai import RunContext
from pydantic_ai.messages import ModelResponse, ThinkingPart, ToolCallPart
from pydantic_ai.models.test import TestModel
from pydantic_ai.usage import RequestUsage, RunUsage

from app.assistant import context
from app.assistant.context import (
    drop_passages,
    make_room,
    shorten_messages,
    show_passages,
    write_out,
)
from app.assistant.deps import DocumentAgentDeps
from app.assistant.groq_limits import (
    CORRECTION_TOKENS,
    MOST_CALLS,
    REQUEST_TOKENS,
    TOKENS_PER_CALL,
    estimate_tokens,
)
from app.retrieval.passages import SourcePassage


def make_passage(number: int, year: int = 2025, words: int = 100) -> SourcePassage:
    return SourcePassage(
        chunk_id=UUID(int=number),
        ticker="AAPL",
        company="Apple Inc.",
        form="10-K",
        fiscal_year=year,
        filing_date=date(year, 10, 31),
        page=24,
        section=None,
        text=f"chunk {number} " + "word " * words,
        source_url="https://www.sec.gov/aapl.htm",
    )


ONE, TWO, THREE = make_passage(1), make_passage(2), make_passage(3, year=2024)
SIZE = estimate_tokens(write_out("P1", ONE))


@pytest.fixture
def deps() -> DocumentAgentDeps:
    return DocumentAgentDeps(retriever=None)


def make_context(
    deps: DocumentAgentDeps, room: int, most: int = CORRECTION_TOKENS
) -> RunContext[DocumentAgentDeps]:
    """A conversation with room for this many passages, before removing any."""
    # The last response is sent back too, so its tokens count.
    written = 3 * SIZE
    used = RequestUsage(input_tokens=most - room * SIZE - written, output_tokens=written)
    usage = RunUsage(requests=MOST_CALLS - 3)
    messages = [ModelResponse(parts=[], usage=used)]
    return RunContext(deps=deps, model=TestModel(), usage=usage, messages=messages)


def show(deps: DocumentAgentDeps, *found: SourcePassage, keep: tuple = (), room: int = 5) -> str:
    # Three more tool calls are left, and each needs some room too.
    most = REQUEST_TOKENS - 3 * TOKENS_PER_CALL
    return show_passages(make_context(deps, room, most), found, keep)


def test_shows_only_what_fits_and_says_what_does_not(deps: DocumentAgentDeps) -> None:
    shown = show(deps, ONE, TWO, THREE, make_passage(4, year=2024), room=2)
    assert "chunk 1" in shown and "chunk 2" in shown and "chunk 3" not in shown
    assert "no room for 2 more, from AAPL 2024." in shown
    assert "do not say that the filings lack something for that year" in shown
    assert "The next two filings often have its figures too, so look there first" in shown
    assert "search again for only that company and year" in shown
    # The model never saw the others, so it has no ID to cite them by.
    assert deps.passages == {"P1": ONE, "P2": TWO}
    assert deps.visible == ["P1", "P2"]


def test_after_the_last_search_it_is_not_told_to_search_again(deps: DocumentAgentDeps) -> None:
    ctx = make_context(deps, room=0, most=REQUEST_TOKENS)
    ctx.usage.requests = MOST_CALLS
    shown = show_passages(ctx, [THREE], ())
    assert "do not say that the filings lack something for that year" in shown
    assert "Say that you did not see all passages for it" in shown and "search again" not in shown


def test_nothing_is_removed_while_there_is_room(deps: DocumentAgentDeps) -> None:
    show(deps, ONE, TWO)
    show(deps, THREE, keep=(), room=1)
    assert deps.visible == ["P1", "P2", "P3"]


def test_the_oldest_passages_that_are_not_kept_make_room(deps: DocumentAgentDeps) -> None:
    show(deps, ONE, TWO, make_passage(4))
    shown = show(deps, THREE, keep=("P1",), room=0)
    assert "chunk 3" in shown and "no room" not in shown
    assert deps.visible == ["P1", "P3", "P4"]


def test_a_long_passage_can_replace_several(deps: DocumentAgentDeps) -> None:
    show(deps, ONE, TWO, THREE)
    show(deps, make_passage(4, words=150), room=0)
    assert deps.visible == ["P3", "P4"]


def test_the_id_of_a_removed_passage_is_not_used_again(deps: DocumentAgentDeps) -> None:
    """Otherwise a citation could point to the wrong passage."""
    show(deps, ONE, TWO)
    show(deps, THREE, room=0)
    show(deps, make_passage(4), room=0)
    assert deps.passages == {"P1": ONE, "P2": TWO, "P3": THREE, "P4": make_passage(4)}


def test_a_kept_passage_is_never_removed(deps: DocumentAgentDeps) -> None:
    show(deps, ONE, TWO)
    assert "no room for 1 more, from AAPL 2024" in show(deps, THREE, keep=("P1", "P2"), room=0)
    assert deps.visible == ["P1", "P2"]


def test_what_a_rejected_answer_cites_is_never_removed(deps: DocumentAgentDeps) -> None:
    """The model may search again to correct its answer, and still needs these."""
    show(deps, ONE, TWO)
    deps.cited = ["P1", "P9"]
    show(deps, THREE, keep=(), room=0)
    assert deps.visible == ["P1", "P3"]
    assert "no room for 1 more" in show(deps, make_passage(4), keep=("P3",), room=0)
    assert deps.visible == ["P1", "P3"]


def test_a_passage_found_again_stays_even_if_it_was_not_kept(deps: DocumentAgentDeps) -> None:
    show(deps, ONE, TWO)
    shown = show(deps, THREE, ONE, keep=(), room=0)
    assert shown.endswith("[P1] You already have this passage.")
    assert deps.visible == ["P1", "P3"]


def test_a_removed_passage_that_is_found_again_is_shown_with_its_old_id(
    deps: DocumentAgentDeps,
) -> None:
    show(deps, ONE, TWO)
    show(deps, THREE, keep=("P2",), room=0)
    assert show(deps, ONE) == write_out("P1", ONE)
    assert deps.passages == {"P1": ONE, "P2": TWO, "P3": THREE}
    assert deps.visible == ["P2", "P3", "P1"]


def test_without_a_token_count_new_passages_only_replace_others(deps: DocumentAgentDeps) -> None:
    """Groq gives no count with a response that it rejected."""
    show(deps, ONE)
    ctx = RunContext(
        deps=deps,
        model=TestModel(),
        usage=RunUsage(requests=MOST_CALLS),
        messages=[ModelResponse(parts=[], usage=RequestUsage())],
    )
    show_passages(ctx, [TWO, THREE], [])
    assert deps.visible == ["P2"]


# As long as one of the passages, by the estimate.
MESSAGE = "word " * SIZE


@pytest.mark.parametrize(
    ("room", "left"),
    [(1, ["P1", "P2", "P3", "P4"]), (0, ["P1", "P3", "P4"]), (-1, ["P1", "P4"])],
)
def test_a_message_only_removes_as_many_passages_as_it_needs(
    deps: DocumentAgentDeps, room: int, left: list[str]
) -> None:
    show(deps, ONE, TWO, THREE, make_passage(4))
    make_room(make_context(deps, room), MESSAGE, keep=["P1"])
    assert deps.visible == left
    # A citation of a removed passage can still be checked.
    assert list(deps.passages) == ["P1", "P2", "P3", "P4"]


def test_a_message_never_removes_a_kept_passage(deps: DocumentAgentDeps) -> None:
    show(deps, ONE, TWO, THREE)
    # P9 was never shown: the model can make up an ID.
    make_room(make_context(deps, room=-5), MESSAGE, keep=["P3", "P1", "P9"])
    assert deps.visible == ["P1", "P3"]


def test_without_a_token_count_the_rejected_answer_is_estimated(
    deps: DocumentAgentDeps, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The request is then assumed to have been full.
    monkeypatch.setattr(context, "CORRECTION_TOKENS", REQUEST_TOKENS)
    show(deps, ONE, TWO, THREE)
    answer = ToolCallPart("final_result", {"answer": "word " * SIZE})
    ctx = make_context(deps, room=0)
    ctx.messages[:] = [ModelResponse(parts=[answer], usage=RequestUsage())]
    # The answer and the message each need the room of one passage, and a few tokens more.
    make_room(ctx, "word " * (SIZE - 20), keep=[])
    assert deps.visible == ["P3"]


def test_reasoning_that_is_left_out_makes_room_first(deps: DocumentAgentDeps) -> None:
    show(deps, ONE, TWO)
    ctx = make_context(deps, room=0)
    # The count of the last response includes all reasoning so far.
    ctx.messages[-1].parts = [ThinkingPart("word " * SIZE), ToolCallPart("final_result", {})]
    make_room(ctx, MESSAGE, keep=[])
    assert deps.visible == ["P1", "P2"]


def test_only_a_correction_leaves_the_reasoning_out(deps: DocumentAgentDeps) -> None:
    thinking, call = ThinkingPart("I should search."), ToolCallPart("search_filings", {})
    messages = [ModelResponse(parts=[thinking, call]), ModelResponse(parts=[thinking])]
    ctx = make_context(deps, room=0)
    assert shorten_messages(ctx, messages) == messages
    deps.has_failed_check = True
    first, second = shorten_messages(ctx, messages)
    assert first.parts == [call]
    # Nothing else would be left of this one, and Groq needs something to read.
    assert second.parts == [thinking]


@pytest.mark.parametrize(
    ("tokens", "dropped"),
    [
        (1, ["P1"]),
        (SIZE, ["P1"]),
        (SIZE + 1, ["P1", "P3"]),
        # Those that the model wanted to keep only go when the others are not enough.
        (2 * SIZE + 1, ["P1", "P3", "P2"]),
        (4 * SIZE, ["P1", "P3", "P2", "P4"]),
    ],
)
def test_drops_the_oldest_passages_that_are_not_kept_first(
    deps: DocumentAgentDeps, tokens: int, dropped: list[str]
) -> None:
    show(deps, ONE, TWO, THREE, make_passage(4))
    deps.keep = ["P4", "P2"]
    assert drop_passages(deps, tokens) == dropped
    assert deps.visible == [each for each in ["P1", "P2", "P3", "P4"] if each not in dropped]
    # A citation of one can still be checked.
    assert list(deps.passages) == ["P1", "P2", "P3", "P4"]


def test_drops_nothing_when_that_would_not_be_enough(deps: DocumentAgentDeps) -> None:
    show(deps, ONE, TWO, THREE)
    # The rejected answer cites P2, and P9 was never shown.
    deps.cited = ["P2", "P9"]
    assert drop_passages(deps, 2 * SIZE + 1) == []
    assert deps.visible == ["P1", "P2", "P3"]
    assert drop_passages(deps, 2 * SIZE) == ["P1", "P3"]


ANSWERS = Path(__file__).parents[2] / "evals" / "answers"


def read_refused(number: int) -> tuple[DocumentAgentDeps, int]:
    """Return what the model saw when Groq refused one of the brief's questions, and by how much."""
    log = (ANSWERS / f"question_{number:02}.txt").read_text(encoding="utf-8")
    saved = json.loads((ANSWERS / f"question_{number:02}.json").read_text(encoding="utf-8"))
    passages = {each: SourcePassage(**passage) for each, passage in saved["passages"].items()}
    deps = DocumentAgentDeps(retriever=None, passages=passages)
    for line in log.splitlines():
        if "] passages_shown " in line:
            new = ast.literal_eval(re.search(r"new=(\[.*?\])", line)[1])
            deps.visible += [each.split()[0] for each in new]
        for each in ast.literal_eval((re.search(r"removed=(\[.*?\])", line) or [0, "[]"])[1]):
            deps.visible.remove(each)
        if keep := re.search(r"keep=(\[.*?\])", line):
            deps.keep = ast.literal_eval(keep[1])
    limit, requested = re.search(r"Limit (\d+), Requested (\d+)", log).groups()
    return deps, int(requested) - int(limit)


@pytest.mark.parametrize(
    ("number", "over", "dropped"),
    [
        (3, 567, ["P9", "P10"]),
        (4, 45, ["P1"]),
        (5, 793, ["P9", "P11", "P12"]),
        (6, 44, ["P11"]),
        (7, 79, ["P7"]),
        (8, 1502, ["P12", "P19", "P20", "P21", "P22"]),
        (9, 771, ["P4", "P5"]),
    ],
)
def test_the_refused_questions_can_be_made_smaller(
    number: int, over: int, dropped: list[str]
) -> None:
    """The real passages, and the sizes that Groq gave on 2026-12-24."""
    deps, excess = read_refused(number)
    assert excess == over
    assert drop_passages(deps, excess) == dropped
    freed = [estimate_tokens(write_out(each, deps.passages[each])) for each in dropped]
    # At least as much as Groq asked, and no passage more than needed.
    assert sum(freed) >= excess > sum(freed[:-1])
    assert not set(dropped) & set(deps.keep)
