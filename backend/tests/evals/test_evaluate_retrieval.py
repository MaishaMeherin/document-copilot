import asyncio
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import asynccontextmanager
from datetime import date
from itertools import count
from time import sleep
from uuid import UUID

import pytest

from app.retrieval.passages import SearchFilters, SourcePassage
from evals import evaluate_retrieval
from evals.evaluate_retrieval import (
    CONNECTIONS,
    METHODS,
    RERANKED,
    WITH_FILTERS,
    WITHOUT_FILTERS,
    Evaluation,
    Evidence,
    LookupScore,
    Question,
    Questions,
    Result,
    add_context,
    build_filters,
    count_pages,
    count_passages,
    find_evidence_chunks,
    find_page,
    find_passage,
    find_phrase,
    load_questions,
    print_report,
    rerank_all,
    score_lookups,
    score_ndcg,
    search_all,
)

numbers = count(1)


def make_result(ticker: str = "AAPL", fiscal_year: int = 2025, page: int | None = 24) -> Result:
    return Result(UUID(int=next(numbers)), ticker, fiscal_year, page)


ANSWER = make_result(page=24)
ALSO_ANSWER = make_result(page=47)
SAME_PAGE = make_result(page=24)  # on the right page, but without the evidence
WRONG = make_result(page=25)
EVIDENCE = Evidence(
    ticker="AAPL",
    fiscal_year=2025,
    pages=[24, 47],
    phrases=["R&D | $34,550"],
    chunk_ids={ANSWER.chunk_id, ALSO_ANSWER.chunk_id},
)
NVIDIA_ANSWER = make_result("NVDA", 2025, 38)
NVIDIA = Evidence(
    ticker="NVDA",
    fiscal_year=2025,
    pages=[38],
    phrases=["demand"],
    needs="Demand",
    chunk_ids={NVIDIA_ANSWER.chunk_id},
)


@pytest.mark.parametrize("find", [find_page, find_passage])
def test_finds_the_first_right_result(find: Callable) -> None:
    assert find(EVIDENCE, [ANSWER]) == 1
    assert find(EVIDENCE, [WRONG, ALSO_ANSWER, ANSWER]) == 2
    assert find(EVIDENCE, [WRONG]) is None
    assert find(EVIDENCE, []) is None
    assert find(NVIDIA, [ANSWER, NVIDIA_ANSWER]) == 2


def test_the_right_page_is_not_always_the_right_passage() -> None:
    assert find_page(EVIDENCE, [SAME_PAGE, WRONG, ANSWER]) == 1
    assert find_passage(EVIDENCE, [SAME_PAGE, WRONG, ANSWER]) == 3
    assert find_passage(EVIDENCE, [SAME_PAGE]) is None


@pytest.mark.parametrize(
    "result",
    [make_result(fiscal_year=2024), make_result(ticker="MSFT"), make_result(page=None)],
    ids=["another year", "another company", "no page number"],
)
def test_the_same_page_of_another_filing_does_not_count(result: Result) -> None:
    assert find_page(EVIDENCE, [result]) is None


def test_only_the_first_ten_results_count() -> None:
    question = Question(question="Why?", expected=[EVIDENCE])
    tenth, eleventh = [WRONG] * 9 + [ANSWER], [WRONG] * 10 + [ANSWER]
    assert (count_pages(question, tenth), count_passages(question, tenth)) == (1, 1)
    assert score_ndcg(EVIDENCE, tenth) > 0
    assert (count_pages(question, eleventh), count_passages(question, eleventh)) == (0, 0)
    assert score_ndcg(EVIDENCE, eleventh) == 0
    assert find_page(EVIDENCE, eleventh) == find_passage(EVIDENCE, eleventh) == 11


def test_ndcg_rewards_a_higher_position() -> None:
    assert score_ndcg(EVIDENCE, [ANSWER, WRONG]) == 1
    assert score_ndcg(EVIDENCE, [WRONG, ANSWER]) == pytest.approx(0.6309, abs=1e-4)
    assert score_ndcg(EVIDENCE, [WRONG, WRONG, ANSWER]) == pytest.approx(0.5)
    assert score_ndcg(EVIDENCE, [WRONG]) == 0


def test_ndcg_does_not_reward_a_second_right_page() -> None:
    assert score_ndcg(EVIDENCE, [ANSWER, ALSO_ANSWER]) == 1
    assert score_ndcg(EVIDENCE, [WRONG, ANSWER, ALSO_ANSWER]) == score_ndcg(
        EVIDENCE, [WRONG, ANSWER]
    )


def test_counts_each_piece_of_evidence_once() -> None:
    # Two pieces of evidence can be in the same passage, which then gives both.
    question = Question(question="Why?", expected=[EVIDENCE, EVIDENCE, NVIDIA])
    assert count_pages(question, [ANSWER, ANSWER, ALSO_ANSWER]) == 2
    assert count_passages(question, [ANSWER, ANSWER, ALSO_ANSWER]) == 2
    assert (count_pages(question, [SAME_PAGE]), count_passages(question, [SAME_PAGE])) == (2, 0)
    assert (count_pages(question, []), count_passages(question, [])) == (0, 0)


def test_finds_any_phrase_whatever_the_case_and_spacing() -> None:
    phrases = ["R&D | $34,550", "grew (a lot)"]
    assert find_phrase(phrases, "| - r&d  | $34,550 | 10% |")
    assert find_phrase(phrases, "Sales grew\n(a lot).")[0] == "grew\n(a lot)"
    assert not find_phrase(phrases, "R&D | $34,551")


class StandInEngine:
    """Hands out stand-in connections that answer every query with the same rows."""

    def __init__(self, rows: Sequence[tuple] = ()) -> None:
        self.opened = 0
        self._rows = rows

    @asynccontextmanager
    async def connect(self) -> AsyncIterator["StandInEngine"]:
        self.opened += 1
        yield self

    async def execute(self, query: object) -> Sequence[tuple]:
        return self._rows


def test_finds_the_chunks_that_contain_the_evidence() -> None:
    evidence = EVIDENCE.model_copy(update={"chunk_ids": set()})
    other_page = make_result(page=25)
    rows = [
        (*ANSWER, "R&D | $34,550"),
        (*SAME_PAGE, "The growth in R&D expense"),
        (*ALSO_ANSWER, "R&D | $34,550"),
        (*other_page, "R&D | $34,550"),
    ]
    asyncio.run(find_evidence_chunks(StandInEngine(rows), [evidence]))
    assert evidence.chunk_ids == {ANSWER.chunk_id, ALSO_ANSWER.chunk_id}


def test_fails_if_no_saved_chunk_contains_the_evidence() -> None:
    rows = [(*SAME_PAGE, "The growth in R&D expense")]
    with pytest.raises(ValueError, match="AAPL 2025 p. 24 or 47"):
        asyncio.run(find_evidence_chunks(StandInEngine(rows), [EVIDENCE.model_copy()]))


def test_filters_by_the_companies_and_years_of_the_evidence() -> None:
    expected = [
        Evidence(ticker=ticker, fiscal_year=year, pages=[1], phrases=["x"])
        for ticker, year in [("NVDA", 2025), ("AAPL", 2021), ("NVDA", 2021)]
    ]
    filters = build_filters(Question(question="Why?", expected=expected))
    assert filters == SearchFilters(tickers=["AAPL", "NVDA"], fiscal_years=[2021, 2025])


def test_every_lookup_needs_one_piece_of_evidence() -> None:
    questions = load_questions()
    assert (len(questions.lookups), len(questions.brief)) == (15, 10)
    assert {len(lookup.expected) for lookup in questions.lookups} == {1}
    assert sum(len(question.expected) for question in questions.brief) == 106


def test_search_all_keeps_each_result_with_its_search(monkeypatch: pytest.MonkeyPatch) -> None:
    """The stand-in searches find chunks numbered after their question, at different speeds."""
    searches = [(str(number), SearchFilters(fiscal_years=[number])) for number in range(1, 8)]
    engine = StandInEngine()

    async def search_by_meaning(
        _: object, embedding: str, searches: Sequence[SearchFilters]
    ) -> list[list[UUID]]:
        number = int(embedding)
        assert [filters.fiscal_years for filters in searches] == [[number]]
        await asyncio.sleep(0.01 / number)
        return [[UUID(int=number * 100 + 1), UUID(int=number * 100 + 2)]]

    async def search_by_keywords(_: object, question: str, filters: SearchFilters) -> list[UUID]:
        number = int(question)
        assert filters.fiscal_years == [number]
        return [UUID(int=number * 100 + 3), UUID(int=number * 100 + 2)]

    async def load_results(_: object, chunk_ids: Sequence[UUID]) -> dict[UUID, Result]:
        return {i: Result(i, "AAPL", 2025, i.int) for i in chunk_ids}

    monkeypatch.setattr(evaluate_retrieval, "embed_question", lambda model, question: question)
    for stand_in in (search_by_meaning, search_by_keywords, load_results):
        monkeypatch.setattr(evaluate_retrieval, stand_in.__name__, stand_in)

    rankings = asyncio.run(search_all(engine, "model", searches))
    pages = {
        method: [[result.page - number * 100 for result in ranking] for number, ranking in numbered]
        for method, lists in rankings.items()
        for numbered in [enumerate(lists, start=1)]
    }
    assert pages == {"keyword": [[3, 2]] * 7, "semantic": [[1, 2]] * 7, "hybrid": [[2, 1, 3]] * 7}
    assert engine.opened == CONNECTIONS


def make_passage(chunk_id: UUID, section: str | None = "PART II > Item 7") -> SourcePassage:
    return SourcePassage(
        chunk_id=chunk_id,
        ticker="AAPL",
        company="Apple Inc.",
        form="10-K",
        fiscal_year=2025,
        filing_date=date(2025, 10, 31),
        page=24,
        section=section,
        text=f"Passage {chunk_id.int}",
        source_url="https://example.com",
    )


def test_the_reranker_reads_the_company_year_and_headings_too() -> None:
    context = "Apple Inc. | Fiscal year 2025 | 10-K"
    assert add_context(make_passage(UUID(int=5))) == f"{context}\nPART II\nItem 7\nPassage 5"
    assert add_context(make_passage(UUID(int=5), section=None)) == f"{context}\nPassage 5"


def test_reranks_each_question_by_the_scores_of_its_own_results(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first, second, third = (make_result() for _ in range(3))
    texts = {
        result: add_context(make_passage(result.chunk_id)) for result in (first, second, third)
    }
    scores = {
        "How much?": {texts[first]: -2.0, texts[second]: 3.0, texts[third]: 1.0},
        "Why?": {texts[first]: 5.0, texts[second]: 5.0},
        "Who?": {texts[first]: 1.0, texts[third]: 2.0},
    }
    running = []

    class StandInReranker:
        def rerank(self, question: str, passages: Sequence[str], batch_size: int) -> list[float]:
            running.append(question)
            sleep(0.01)
            # Two at once would make the measured time too long.
            assert running == [question]
            running.clear()
            return [scores[question][text] for text in passages]

    async def load_passages(_: object, chunk_ids: Sequence[UUID]) -> list[SourcePassage]:
        await asyncio.sleep(0.001 * len(chunk_ids))
        return [make_passage(chunk_id) for chunk_id in reversed(chunk_ids)]

    monkeypatch.setattr(evaluate_retrieval, "load_passages", load_passages)
    engine = StandInEngine()
    rankings = [[first, second, third], [first, second], [first, third], []]
    scores["What?"] = {}
    questions = ["How much?", "Why?", "Who?", "What?"]
    reranked, seconds = asyncio.run(rerank_all(engine, StandInReranker(), questions, rankings))
    # Equal scores keep the order that hybrid search gave them.
    assert reranked == [[second, third, first], [first, second], [third, first], []]
    assert 0.01 <= seconds < 0.1
    assert engine.opened == CONNECTIONS


@pytest.fixture
def evaluation() -> Evaluation:
    """Two lookups and one of the brief's questions. With filters, the second lookup is late."""
    lookups = [Question(question=text, expected=[EVIDENCE]) for text in ("How much?", "Why?")]
    brief = Question(question="Compare them.", expected=[EVIDENCE, NVIDIA])
    late, wrong = [SAME_PAGE, *[WRONG] * 9, ANSWER], [WRONG]
    return Evaluation(
        Questions(lookups=lookups, brief=[brief]),
        {
            WITH_FILTERS: {method: [[ANSWER], late, [NVIDIA_ANSWER]] for method in METHODS},
            WITHOUT_FILTERS: {method: [wrong, wrong, [SAME_PAGE]] for method in METHODS},
        },
    )


def test_scores_the_lookups_by_page_and_by_passage(evaluation: Evaluation) -> None:
    assert score_lookups(evaluation) == [
        *(LookupScore(WITH_FILTERS, method, 2, 1.0, 1.0, 1) for method in METHODS),
        *(LookupScore(WITHOUT_FILTERS, method, 0, 0.0, 0.0, 0) for method in METHODS),
    ]


def test_report_shows_scores_target_and_misses(
    evaluation: Evaluation, capsys: pytest.CaptureFixture[str]
) -> None:
    print_report(evaluation)
    lines = [" ".join(line.split()) for line in capsys.readouterr().out.splitlines()]
    assert "hybrid, with filters 2/2 1.00 1.00 1/2" in lines
    assert "Target, for hybrid with filters: 14/2 pages, MISSED with 2" in lines
    assert "1. Compare them. 1/2 1/2 1/2 1/2 1/2 1/2" in lines
    assert "All, by passage 1/2 1/2 1/2 0/2 0/2 0/2" in lines
    assert "50% 50% 50% 0% 0% 0%" in lines
    assert lines.count("passage at position 11") == 3
    assert lines.count("passage not in the top 50") == 6
    # The list of missing evidence is for hybrid with filters, which found NVIDIA's passage.
    assert lines[-2:] == ["1. 1", "- AAPL 2025 p. 24 or 47"]


def test_report_says_when_only_the_page_was_found(
    evaluation: Evaluation, capsys: pytest.CaptureFixture[str]
) -> None:
    evaluation.rankings[WITH_FILTERS]["hybrid"][-1] = [SAME_PAGE]
    print_report(evaluation)
    assert "AAPL 2025 p. 24 or 47 (page found, not the passage)" in capsys.readouterr().out


def test_report_adds_the_reranker_only_if_it_ran(
    evaluation: Evaluation, capsys: pytest.CaptureFixture[str]
) -> None:
    print_report(evaluation)
    assert "rerank" not in capsys.readouterr().out.lower()

    for rankings in evaluation.rankings.values():
        rankings[RERANKED] = [[ANSWER], [ANSWER], [ANSWER, NVIDIA_ANSWER]]
    print_report(Evaluation(evaluation.questions, evaluation.rankings, rerank_seconds=1.234))
    lines = [" ".join(line.split()) for line in capsys.readouterr().out.splitlines()]
    assert "reranked, with filters 2/2 1.00 1.00 2/2" in lines
    assert "Reranking 50 passages takes 1.23 s per search" in lines
    assert "1. Compare them. 1/2 1/2 1/2 2/2 1/2 1/2 1/2 2/2" in lines
    assert "reranked, without filters: none" in lines
    # The target and the list of missing evidence are still for hybrid.
    assert "Target, for hybrid with filters: 14/2 pages, MISSED with 2" in lines
    assert lines[-2:] == ["1. 1", "- AAPL 2025 p. 24 or 47"]
