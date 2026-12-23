import json
from datetime import date
from pathlib import Path
from uuid import UUID

import pytest

from app.assistant.outputs import Citation, GroundedAnswer
from app.grounding.validator import find_problems
from app.retrieval.passages import SourcePassage

SAVED = json.loads(Path(__file__).with_name("amazon_answer.json").read_text(encoding="utf-8"))
AMAZON_PASSAGES = {
    passage_id: SourcePassage(**passage) for passage_id, passage in SAVED["passages"].items()
}
MARGINS = ["29.8%", "2.6%", "-0.7%", "28.5%", "-0.9%", "-6.6%", "27.1%", "4.2%", "-2.0%"]
MARGINS += ["37.0%", "6.4%", "2.7%", "35.4%", "6.9%", "2.9%"]

TABLE = """\
Results were as follows (in millions, except per share amounts):

| | 2024 | 2025 |
| - | - | - |
| Research and development | $31,370 | $34,550 |
| Purchases of property and equipment | (82,999) | (131,819) |
| International operating income (loss) | 3,792 | $ (924) |
| Growth in net sales | 12% | 11 |
| Growth in operating income | 4% | (5)% |
| Diluted earnings per share | $6.08 | $7.46 |

We had approximately 164,000 employees as of September 27, 2025. Cash fell by $2.5 billion."""
NOTHING_FOUND = "I did not find this in the filings."


def make_passage(text: str) -> SourcePassage:
    return SourcePassage(
        chunk_id=UUID(int=1),
        ticker="AAPL",
        company="Apple Inc.",
        fiscal_year=2025,
        filing_date=date(2025, 10, 31),
        page=24,
        section=None,
        text=text,
        source_url="https://www.sec.gov/aapl.htm",
    )


PASSAGES = {"P1": make_passage(TABLE), "P2": make_passage("Demand was strong in 45 countries.")}


def check(text: str, *listed: str, answered: bool = True) -> list[str]:
    citations = [Citation(passage_id=passage_id, quote="") for passage_id in listed]
    return find_problems(
        GroundedAnswer(answer=text, citations=citations, answered=answered), PASSAGES
    )


def check_amazon(text: str) -> list[str]:
    return find_problems(GroundedAnswer(answer=text, citations=SAVED["citations"]), AMAZON_PASSAGES)


def mark_margins(text: str) -> str:
    return text.replace("| Operating Margin |", "| Operating Margin (calculated) |")


def plant(old: str, new: str) -> list[str]:
    """Make one mistake in the saved answer, which has no problems once its margins are marked."""
    text = mark_margins(SAVED["answer"])
    assert text.count(old) == 1
    return check_amazon(text.replace(old, new))


def test_only_the_unmarked_margins_of_the_saved_answer_are_reported() -> None:
    assert check_amazon(SAVED["answer"]) == [
        f"{margin} has no citation, and is not marked as (calculated)." for margin in MARGINS
    ]


def test_the_saved_answer_passes_with_its_margins_marked() -> None:
    assert check_amazon(mark_margins(SAVED["answer"])) == []


@pytest.mark.parametrize(
    ("old", "new", "reported"),
    [
        pytest.param("18,532 [P1]", "18,533 [P1]", ["18,533"], id="changed digit"),
        pytest.param("22,841 [P22]", "22,841 [P1]", ["22,841"], id="wrong ID"),
        pytest.param(
            "39,834 [P4] | 107,556 [P11]",
            "39,834 [P11] | 107,556 [P4]",
            ["39,834", "107,556"],
            id="swapped citations",
        ),
        pytest.param("(924) [P1]", "924 [P1]", ["924"], id="missing brackets"),
        pytest.param("(7,746) [P22]", "7,746 [P22]", ["7,746"], id="missing brackets, P22"),
        pytest.param("45,606 [P5]", "(45,606) [P5]", ["(45,606)"], id="added brackets"),
        pytest.param("45,606 [P5]", "45,606", ["45,606"], id="removed citation"),
    ],
)
def test_finds_a_mistake_planted_in_the_saved_answer(
    old: str, new: str, reported: list[str]
) -> None:
    problems = plant(old, new)
    assert [problem.split(" ")[0] for problem in problems] == reported


def test_finds_a_missing_minus_sign() -> None:
    text = mark_margins(SAVED["answer"]).replace("(924) [P1]", "-924 [P1]")
    assert check_amazon(text) == []
    assert len(check_amazon(text.replace("-924 [P1]", "924 [P1]"))) == 1


def test_finds_a_passage_that_was_never_shown() -> None:
    assert plant("18,532 [P1]", "18,532 [P99]") == [
        "P99 was never shown to you.",
        "P99 is cited in the answer but missing from `citations`.",
    ]


def test_compares_the_ids_in_the_text_with_the_list() -> None:
    assert check("Demand was strong [P2].") == [
        "P2 is cited in the answer but missing from `citations`."
    ]
    assert check("Demand was strong [P2].", "P1", "P2") == [
        "P1 is in `citations` but not cited in the answer."
    ]


@pytest.mark.parametrize(
    "text",
    [
        "R&D was $34,550 million in fiscal 2025 [P1].",
        "R&D was **$34,550** million. [P1]",
        "R&D was $34,550\u202fmillion\u3010P1\u3011.",
        "R&D was $34.6 billion [P1].",
        "R&D was about $35 billion [P1].",
        "Diluted earnings per share were $7.46 [P1].",
        "Net sales grew 11% [P1].",
        "It had 164,000 employees [P1].",
        "R&D rose from $31,370 million to $34,550 million [P1].",
        "Demand was strong [P2], and R&D was $34,550 million [P1].",
        "| 2025 | R&D ($ billions) |\n| - | - |\n| Apple | 34.6 [P1] |",
        "| 2025 | R&D (USD m) [P1] |\n| - | - |\n| Apple | 34,550 |",
        # The words say what the brackets in the filing say.
        "International had a loss of $924 million [P1].",
        "International had a $924 million operating loss [P1].",
        "It spent $131.8 billion on property and equipment [P1].",
        "Capital expenditures were $131.8 billion [P1].",
        "Capital expenditures rose to $131.8 billion from $83.0 billion [P1].",
        "Capital expenditures grew again, and were $131.8 billion [P1].",
        "Operating income fell 5% [P1].",
        # The other way round: the filing uses a word, and the answer a minus sign.
        "The change in cash was -$2.5 billion [P1].",
    ],
)
def test_accepts_a_figure_that_the_passage_supports(text: str) -> None:
    listed = [passage_id for passage_id in ("P1", "P2") if passage_id in text]
    assert check(text, *listed) == []


@pytest.mark.parametrize(
    "text",
    [
        "R&D was $34.5 billion [P1].",
        "R&D was $34.6 million [P1].",
        "R&D was 34,550% of the plan [P1].",
        "It had 165,000 employees [P1].",
        "It had 12 stores [P1].",
        "Net sales grew 13% [P1].",
        "International had operating income of $924 million [P1].",
        "Operating income fell to $924 million [P1].",
        "Net sales fell, but operating income rose 5% [P1].",
        "| 2025 | R&D ($ billions) |\n| - | - |\n| Apple | 34,550 [P1] |",
        "| | Operating income (loss), USD m |\n| - | - |\n| International | 924 [P1] |",
        # The days and years of a date are not figures.
        "Net sales grew 27% [P1].",
        "Net sales were $2,025 million [P1].",
    ],
)
def test_reports_a_figure_that_the_passage_does_not_support(text: str) -> None:
    (problem,) = check(text, "P1")
    assert "is not in P1, which you cite for it" in problem


def test_needs_the_unit_of_a_table_that_is_in_millions() -> None:
    passages = {"P1": make_passage("| (in millions) | 2025 |\n| - | - |\n| R&D | $34,550 |")}
    citations = [Citation(passage_id="P1", quote="")]
    for text, count in [("$34,550 million", 0), ("$34,550", 1)]:
        answer = GroundedAnswer(answer=f"R&D was {text} [P1].", citations=citations)
        assert len(find_problems(answer, passages)) == count


@pytest.mark.parametrize(
    "text",
    [
        "R&D grew 10.1% (calculated) from $31,370 million to $34,550 million [P1].",
        "R&D was $34,550 million [P1], up 10.1% (calculated).",
        "R&D was $34,550 million [P1].\n\n"
        "| | 2025 |\n| - | - |\n| R&D growth (calculated) | 10.1% |",
    ],
)
def test_accepts_a_figure_marked_as_calculated(text: str) -> None:
    assert check(text, "P1") == []


def test_a_citation_of_the_first_cell_does_not_cover_the_rest_of_its_row() -> None:
    text = "| R&D | Growth |\n| - | - |\n| $34,550 million [P1] | 10.1% |"
    assert check(text, "P1") == ["10.1% has no citation, and is not marked as (calculated)."]


def test_a_mark_or_citation_in_the_first_cell_can_cover_its_row() -> None:
    text = "| | 2025 |\n| - | - |\n| R&D in $ millions [P1] | 34,550 |"
    assert check(text, "P1") == []
    assert len(check(text.replace("34,550", "34,560"), "P1")) == 1


def test_the_mark_only_covers_the_figure_before_it() -> None:
    text = "| Growth | R&D |\n| - | - |\n| 10.1% (calculated) | $34,550 million |\n\nSee [P1]."
    assert check(text, "P1") == [
        "$34,550 million has no citation, and is not marked as (calculated)."
    ]


@pytest.mark.parametrize(
    "text",
    [
        "In 2 of the 5 fiscal years from 2021 to 2025, demand was strong [P2].",
        "Between 2021-25, and until September 27, 2025, demand was strong [P2].",
        "Item 15 of the 10-K, the H100 and Windows 11 are names. Demand was strong [P2].",
    ],
)
def test_skips_numbers_that_are_not_figures(text: str) -> None:
    assert check(text, "P2") == []


def test_reports_figures_without_a_citation() -> None:
    text = "It has 535 stores and 40% of the market.\nDemand was strong [P2]."
    assert check(text, "P2") == [
        "535 has no citation, and is not marked as (calculated).",
        "40% has no citation, and is not marked as (calculated).",
    ]


def test_an_answer_without_citations_must_say_that_it_does_not_answer() -> None:
    assert check(NOTHING_FOUND, answered=False) == []
    (problem,) = check("Demand was strong because of AI.")
    assert "cites no passage" in problem


def test_an_answer_without_citations_has_no_figures() -> None:
    for figure in ("$34,550 million", "10.1% (calculated)"):
        (problem,) = check(f"{NOTHING_FOUND} It may be {figure}.", answered=False)
        assert "has no citation" in problem


def test_a_partial_answer_may_say_that_something_is_missing() -> None:
    text = f"{NOTHING_FOUND} It does say that R&D was $34,550 million [P1]."
    assert check(text, "P1", answered=False) == []
    assert len(check(text.replace("34,550", "34,560"), "P1", answered=False)) == 1
