import json
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from uuid import UUID

import pytest

from app.assistant.outputs import Citation, GroundedAnswer
from app.grounding.repairs import repair_slips, use_square_brackets
from app.grounding.validator import find_cited_ids, find_problems
from app.retrieval.passages import SourcePassage


def read_saved(name: str) -> dict:
    return json.loads(Path(__file__).with_name(name).read_text(encoding="utf-8"))


UNMARKED = read_saved("amazon_answer.json")
WRONG_MARGINS = read_saved("amazon_wrong_margins.json")
REFUSED_CORRECTION = read_saved("amazon_refused_correction.json")
THREE_SLIPS = read_saved("amazon_three_slips.json")
SHAREHOLDERS = read_saved("nvidia_shareholders.json")
NVIDIA_MARGINS = read_saved("nvidia_margins.json")
ROUND_BRACKETS = read_saved("nvidia_round_brackets.json")
PERCENTAGE_POINTS = read_saved("nvidia_percentage_points.json")

SALES = """\
| (in millions) | 2024 | 2025 |
| - | - | - |
| Net sales | $391,035 | $416,161 |
| Services | 96,169 | 109,158 |
| Research and development | 31,370 | 34,550 |
| Selling | 26,097 | 27,601 |
| Operating loss | (4,000) | (5,000) |
| Cost of sales | (18,000) | (20,000) |"""


def make_passage(text: str) -> SourcePassage:
    return SourcePassage(
        chunk_id=UUID(int=1),
        ticker="AAPL",
        company="Apple Inc.",
        form="10-K",
        fiscal_year=2025,
        filing_date=date(2025, 10, 31),
        page=24,
        section=None,
        text=text,
        source_url="https://www.sec.gov/aapl.htm",
    )


PASSAGES = {"P1": make_passage(SALES), "P2": make_passage(SALES)}
SHARE = "109,158 / 416,161 = 26.2% [P1]"
WRONG_SHARE = SHARE.replace("26.2%", "26.3%")


def write_answer(text: str, *calculations: str) -> GroundedAnswer:
    answer = GroundedAnswer(answer=text, calculations=[*calculations], citations=[])
    answer.citations = [Citation(passage_id=each) for each in find_cited_ids(answer)]
    return answer


def repair(text: str, *calculations: str) -> GroundedAnswer | None:
    """Repair an answer that fails the check. None if it has to go back to the model."""
    answer = write_answer(text, *calculations)
    assert find_problems(answer, PASSAGES)
    before = answer.model_copy(deep=True)
    repaired = repair_slips(answer, PASSAGES)
    # The answer that was given is kept as it was, for the log and the correction.
    assert answer == before
    if repaired is None:
        return None
    assert find_problems(repaired.answer, PASSAGES) == []
    assert repaired.changes
    return repaired.answer


def repair_saved(saved: dict) -> tuple[GroundedAnswer | None, Sequence[str]]:
    passages = {each: SourcePassage(**passage) for each, passage in saved["passages"].items()}
    repaired = repair_slips(GroundedAnswer.model_validate(saved), passages)
    if repaired is None:
        return None, []
    assert find_problems(repaired.answer, passages) == []
    return repaired.answer, repaired.changes


def test_repairs_the_margin_whose_correction_was_refused() -> None:
    """2.6% is there twice: right for North America in 2021, wrong for International in 2024."""
    repaired, changes = repair_saved(REFUSED_CORRECTION)
    wrong, right = "2.6% (calculated) [P4][P24]", "2.7% (calculated) [P4][P24]"
    assert REFUSED_CORRECTION["answer"].count(wrong) == 1
    assert repaired.answer == REFUSED_CORRECTION["answer"].replace(wrong, right)
    assert "2.6% (calculated) [P1][P21]" in repaired.answer
    assert repaired.calculations == [
        line.replace("142,906 = 2.6%", "142,906 = 2.7%")
        for line in REFUSED_CORRECTION["calculations"]
    ]
    assert changes == ["2.6% is now 2.7%, from 3,792 / 142,906 = 2.7% [P4][P24]"]


def test_repairs_both_wrong_margins_of_the_other_answer() -> None:
    repaired, changes = repair_saved(WRONG_MARGINS)
    expected = WRONG_MARGINS["answer"].replace("27.2%", "27.1%").replace("37.1%", "37.0%")
    assert repaired.answer == expected
    assert len(changes) == 2


def test_the_row_of_a_table_shows_which_figure_is_wrong() -> None:
    """Its margins have no citation of their own, and 2.6% is right in the row of 7,271."""
    repaired, changes = repair_saved(THREE_SLIPS)
    expected = THREE_SLIPS["answer"].replace("27.2%", "27.1%").replace("| 7.0%", "| 6.9%")
    expected = expected.replace("$3,792 [P14] | 2.6%", "$3,792 [P14] | 2.7%")
    assert repaired.answer == expected
    assert "$7,271 [P15] | 2.6%" in expected
    assert len(changes) == 3


def test_a_row_with_the_figures_of_both_calculations_shows_nothing() -> None:
    lines = "34,550 / 27,601 = 1.3 [P1]", "31,370 / 26,097 = 1.3 [P1]"
    table = (
        "| R&D | Selling | Ratio |\n| - | - | - |\n| $34,550 million [P1] | {} | 1.3 (calculated) |"
    )
    assert repair(table.format("$26,097 million [P1]"), *lines) is None
    row = "\n| $31,370 million [P1] | $26,097 million [P1] | 1.3 (calculated) |"
    repaired = repair(table.format("$27,601 million [P1]") + row, *lines)
    assert repaired.answer.endswith("| 1.2 (calculated) |")


def test_adds_the_marks_that_the_first_saved_answer_left_out() -> None:
    repaired, changes = repair_saved(read_saved("amazon_answer.json"))
    assert repaired.answer.count("% (calculated) |") == 15
    assert (
        repaired.answer.replace(" (calculated)", "") == read_saved("amazon_answer.json")["answer"]
    )
    assert len(changes) == 15


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("18,532 [P1]", "18,533 [P1]"),
        ("(924) [P1]", "924 [P1]"),
        ("24,631 [P3]", "24,631 [P2]"),
        ("45,606 [P5]", "45,606"),
        ("6.4% (calculated)", "6.5% (calculated)"),
        ("6.4% (calculated)", "7.4% (calculated)"),
    ],
)
def test_does_not_hide_a_planted_mistake(old: str, new: str) -> None:
    text = REFUSED_CORRECTION["answer"]
    assert text.count(old) == 1
    assert repair_saved(REFUSED_CORRECTION | {"answer": text.replace(old, new)}) == (None, [])


@pytest.mark.parametrize(
    ("text", "line", "expected"),
    [
        (
            "Services were 26.3% (calculated) of net sales [P1].",
            WRONG_SHARE,
            "Services were 26.2% (calculated) of net sales [P1].",
        ),
        (
            "Services were 26.3% of net sales in 2025 (calculated) [P1].",
            WRONG_SHARE,
            "Services were 26.2% of net sales in 2025 (calculated) [P1].",
        ),
        (
            "Services were **26.3%** (calculated)\u3010P1\u3011.",
            "Share: 109,158 \u00f7 416,161 \u2248 **26.3%** [P1]",
            "Services were **26.2%** (calculated)\u3010P1\u3011.",
        ),
        (
            "| | 2025 (calculated) |\n| - | - |\n| Services | 26.3% [P1] |",
            WRONG_SHARE,
            "| | 2025 (calculated) |\n| - | - |\n| Services | 26.2% [P1] |",
        ),
        (
            "R&D grew by $3,181 million (calculated) [P1].",
            "34,550 - 31,370 = 3,181 [P1]",
            "R&D grew by $3,180 million (calculated) [P1].",
        ),
        (
            "R&D grew by $3.1 billion (calculated) [P1].",
            "34,550 - 31,370 = $3.1 billion [P1]",
            "R&D grew by $3.2 billion (calculated) [P1].",
        ),
        (
            "The margin was -1.3% (calculated) [P1].",
            "(5,000) / 416,161 = -1.3% [P1]",
            "The margin was -1.2% (calculated) [P1].",
        ),
        # An expense in brackets, which was spent.
        (
            "It was 4.9% (calculated) of net sales [P1].",
            "(20,000) / 416,161 = 4.9% [P1]",
            "It was 4.8% (calculated) of net sales [P1].",
        ),
        (
            "The ratio was 1.2 (calculated) [P1].",
            "34,550 / 31,370 = 1.2 [P1]",
            "The ratio was 1.1 (calculated) [P1].",
        ),
    ],
)
def test_repairs_a_last_digit_that_is_one_off(text: str, line: str, expected: str) -> None:
    assert repair(text, line).answer == expected


@pytest.mark.parametrize(
    ("text", "line"),
    [
        ("Services were 26.4% (calculated) [P1].", "109,158 / 416,161 = 26.4% [P1]"),
        ("Services were 27.2% (calculated) [P1].", "109,158 / 416,161 = 27.2% [P1]"),
        # One off, but with the other sign.
        ("The margin was 1.2% (calculated) [P1].", "(5,000) / 416,161 = 1.2% [P1]"),
        ("The margin was 1.3% (calculated) [P1].", "(5,000) / 416,161 = 1.3% [P1]"),
        # The right result would be 0.0%, which says less than the model wanted to.
        ("It was 0.1% (calculated) [P1].", "34,550 / 416,161 / 416,161 = 0.1% [P1]"),
        # Not 0.0, which is what the ratio would be in thousands.
        ("The ratio was 0.1 (calculated) [P1].", "34,550 / 31,370 = 0.1 [P1]"),
        # Its figures are not in the passage.
        ("Services were 26.3% (calculated) [P1].", "109,159 / 416,161 = 26.3% [P1]"),
        # The calculation is right, and the answer says something else.
        ("Services were 26.3% (calculated) [P1].", SHARE),
        # Nothing in the answer shows where the result belongs.
        ("Services grew [P1].", WRONG_SHARE),
        ("Services were 26.3% [P1].", WRONG_SHARE),
        ("Services were 26% (calculated) [P1].", WRONG_SHARE),
        ("Services were 26.3% (calculated) [P2].", WRONG_SHARE),
    ],
)
def test_sends_other_wrong_results_back(text: str, line: str) -> None:
    assert repair(text, line) is None


def test_a_repair_needs_to_know_which_figure_it_is_for() -> None:
    """Both results are said to be 8.1%, but the one of P2 is 8.0%."""
    passages = {"P1": make_passage(SALES + "\n| Average | 32,960 | 406,000 |")}
    passages["P2"] = PASSAGES["P2"]
    lines = "32,960 / 406,000 = 8.1% [P1]", "31,370 / 391,035 = 8.1% [P2]"
    table = "| 2025 | 2024 |\n| - | - |\n| 8.1% (calculated) [P1] | 8.1% (calculated) [P2] |"
    repaired = repair_slips(write_answer(table, *lines), passages)
    assert repaired.answer.answer == table.replace(
        "8.1% (calculated) [P2]", "8.0% (calculated) [P2]"
    )
    for text in [
        # Without citations of their own, or in a sentence, either could be the wrong one.
        table.replace(" [P1]", "").replace(" [P2]", ""),
        "It was 8.1% (calculated) in 2025 [P1], and 8.1% (calculated) in 2024 [P2].",
        table + "\n\nIn 2024 it was 8.1% (calculated).",
        table + "\n\nIn 2024 it was 8.1%, and net sales were $416,161 million [P1].",
    ]:
        assert repair_slips(write_answer(text, *lines), passages) is None


def test_a_result_that_a_later_line_uses_goes_back() -> None:
    text = "It rose from 24.6% (calculated) to 26.3% (calculated), by 1.7 points (calculated) [P1]."
    lines = ["96,169 / 391,035 = 24.6% [P1]", WRONG_SHARE, "26.3% - 24.6% = 1.7% [P1]"]
    assert repair(text, *lines) is None


@pytest.mark.parametrize(
    ("text", "line", "expected"),
    [
        (
            "Services were 26.2% of net sales in 2025 [P1].",
            SHARE,
            "Services were 26.2% (calculated) of net sales in 2025 [P1].",
        ),
        ("Services were **26.2%** [P1].", SHARE, "Services were **26.2% (calculated)** [P1]."),
        ("Services were 26.2%.", SHARE, "Services were 26.2% (calculated)."),
        (
            "R&D grew by $3,180\u202fmillion [P1].",
            "34,550 - 31,370 = 3,180 [P1]",
            "R&D grew by $3,180\u202fmillion (calculated) [P1].",
        ),
        (
            "| | Share |\n| - | - |\n| Services | 26.2% [P1] |",
            SHARE,
            "| | Share |\n| - | - |\n| Services | 26.2% (calculated) [P1] |",
        ),
        (
            "The margin was (1.2)% [P1].",
            "(5,000) / 416,161 = -1.2% [P1]",
            "The margin was (1.2)% (calculated) [P1].",
        ),
    ],
)
def test_adds_a_missing_mark(text: str, line: str, expected: str) -> None:
    repaired = repair(text, line)
    assert repaired.answer == expected
    assert repaired.calculations == [line]


@pytest.mark.parametrize(
    ("text", "line"),
    [
        # Rounded, so it may be another figure.
        ("Services were 26% of net sales [P1].", SHARE),
        ("Services were 26.3% of net sales [P1].", SHARE),
        ("Services were 26.2% of net sales [P1].", "109,158 / 96,169 - 1 = 13.5% [P1]"),
        # It cites a passage that the calculation does not use.
        ("Services were 26.2% of net sales [P2].", SHARE),
        ("Services fell to -26.2% of net sales [P1].", SHARE),
        ("Services were 26.2% [P1], and R&D was $34,560 million [P1].", SHARE),
    ],
)
def test_only_marks_the_exact_result_of_a_right_calculation(text: str, line: str) -> None:
    assert repair(text, line) is None


def test_marks_only_the_figure_that_needs_it() -> None:
    text = "In 2025, 26.2% [P1]: 26.2% (calculated) in all, and 26.2% again [P1]."
    # The first already counts as marked, because a mark comes later in its sentence.
    assert repair(text, SHARE).answer == text.replace("26.2% again", "26.2% (calculated) again")


def test_repairs_both_kinds_at_once() -> None:
    text = "Services were 26.3% (calculated) [P1]. R&D was 8.3% [P1]."
    repaired = repair(text, WRONG_SHARE, "34,550 / 416,161 = 8.3% [P1]")
    expected = "Services were 26.2% (calculated) [P1]. R&D was 8.3% (calculated) [P1]."
    assert repaired.answer == expected


def test_an_answer_with_nothing_to_repair_is_not_changed() -> None:
    for text in ("Services were 26.2% (calculated) [P1].", "R&D was $34,560 million [P1]."):
        assert repair_slips(write_answer(text, SHARE), PASSAGES) is None


def test_corrects_the_result_and_not_the_same_number_before_it() -> None:
    repaired = repair("It was 3 (calculated) in all [P1].", "34,550 / 31,370 + 3 = 3 [P1]")
    assert repaired.answer == "It was 4 (calculated) in all [P1]."
    assert repaired.calculations == ["34,550 / 31,370 + 3 = 4 [P1]"]


def test_says_what_was_changed() -> None:
    answer = write_answer(
        "R&D was 8.3% [P1]. Share: {26.3%} (calculated) [P1].",
        *["R&D {2025}: 34,550 / 416,161 = 8.3% [P1]", WRONG_SHARE],
    )
    assert repair_slips(answer, PASSAGES).changes == [
        "8.3% is now 8.3%, marked (calculated), from R&D {2025}: 34,550 / 416,161 = 8.3% [P1]",
        "26.3% is now 26.2%, from 109,158 / 416,161 = 26.2% [P1]",
    ]


def test_adds_the_passage_that_the_nvidia_calculations_left_out() -> None:
    repaired, changes = repair_saved(SHAREHOLDERS)
    assert repaired.answer == SHAREHOLDERS["answer"]
    assert repaired.calculations == ["382 - 303 = 79 [P9] [P6]", "79 / 303 = 26.1% [P9] [P6]"]
    assert changes == [
        "[P6] added to 382 - 303 = 79 [P9]",
        "[P6] added to 79 / 303 = 26.1% [P9]",
    ]


COSTS = "| (in millions) | 2025 |\n| - | - |\n| Advertising | 1,234 |"
EARLIER = "| (in millions) | 2023 |\n| - | - |\n| Research and development | 29,915 |"
MORE = {**PASSAGES, "P3": make_passage(EARLIER), "P4": make_passage(COSTS)}
GROWTH_TEXT = "R&D grew 15.5% (calculated) from $29,915 million [P3] to $34,550 million [P1]."


def repair_more(text: str, *calculations: str) -> GroundedAnswer | None:
    repaired = repair_slips(write_answer(text, *calculations), MORE)
    return repaired and repaired.answer


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("34,550 / 29,915 - 1 = 15.5% [P1]", "34,550 / 29,915 - 1 = 15.5% [P1] [P3]"),
        ("34,550 / 29,915 - 1 = 15.5% [P3]", "34,550 / 29,915 - 1 = 15.5% [P3] [P1]"),
        ("34,550 / 29,915 - 1 = 15.5%", "34,550 / 29,915 - 1 = 15.5% [P1][P3]"),
    ],
)
def test_adds_a_passage_that_the_answer_cites_elsewhere(line: str, expected: str) -> None:
    assert repair_more(GROWTH_TEXT, line).calculations == [expected]


def test_adds_a_passage_and_repairs_the_last_digit_too() -> None:
    text = GROWTH_TEXT.replace("15.5%", "15.6%")
    repaired = repair_more(text, "34,550 / 29,915 - 1 = 15.6% [P1]")
    assert repaired.answer == GROWTH_TEXT
    assert repaired.calculations == ["34,550 / 29,915 - 1 = 15.5% [P1] [P3]"]


@pytest.mark.parametrize(
    ("text", "line"),
    [
        # Both P1 and P2 have 34,550, so it is not clear which one was used.
        (f"{GROWTH_TEXT} Sales grew [P2].", "34,550 / 29,915 - 1 = 15.5% [P3]"),
        # P3 has 29,915, but the answer does not cite it.
        ("R&D grew 15.5% (calculated) [P1].", "34,550 / 29,915 - 1 = 15.5% [P1]"),
        # No passage has 29,916.
        (GROWTH_TEXT, "34,550 / 29,916 - 1 = 15.5% [P1]"),
        # The result is wrong, and not only by its last digit.
        (GROWTH_TEXT.replace("15.5%", "25.5%"), "34,550 / 29,915 - 1 = 25.5% [P1]"),
        # Another mistake is left.
        (f"{GROWTH_TEXT} Advertising was $1,235 million [P4].", "34,550 / 29,915 = 115.5% [P1]"),
    ],
)
def test_adds_a_passage_only_if_that_is_clear_and_enough(text: str, line: str) -> None:
    assert repair_more(text, line) is None


def test_a_citation_in_the_wrong_sentence_goes_back() -> None:
    assert repair_saved(NVIDIA_MARGINS) == (None, [])


def test_reads_the_short_form_of_percentage_points() -> None:
    """The check once told the model that 56.9% - 62.3% is -0.1, because it did not know "pts"."""
    repaired, changes = repair_saved(PERCENTAGE_POINTS)
    marked = PERCENTAGE_POINTS["answer"].replace("5.4 pts", "5.4 pts (calculated)")
    assert repaired.answer == marked.replace("15.8 pts", "15.8 pts (calculated)")
    assert len(changes) == 2


def test_the_nvidia_summary_passes_with_square_brackets() -> None:
    """Its figures were all right, but it cited them as (P6) instead of [P6]."""
    passages = {k: SourcePassage(**each) for k, each in ROUND_BRACKETS["passages"].items()}
    answer = GroundedAnswer.model_validate(ROUND_BRACKETS)
    assert find_problems(answer, passages)
    assert find_problems(use_square_brackets(answer), passages) == []


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("R&D grew (P1).", "R&D grew [P1]."),
        ("R&D grew (P1, P2).", "R&D grew [P1][P2]."),
        ("R&D grew (P1 and P2).", "R&D grew [P1][P2]."),
        ("R&D grew (both from P1).", "R&D grew (both from [P1])."),
        # P5 is not listed, so it may be the name of a product.
        ("It sells chips (P5) [P1].", "It sells chips (P5) [P1]."),
        ("It sells P2 chips [P1].", "It sells P2 chips [P1]."),
        ("R&D grew (by 10%) [P1].", "R&D grew (by 10%) [P1]."),
        ("R&D grew (10% [P1]).", "R&D grew (10% [P1])."),
    ],
)
def test_only_changes_the_brackets_of_a_listed_passage(text: str, expected: str) -> None:
    listed = [Citation(passage_id=each) for each in ("P1", "P2")]
    answer = GroundedAnswer(answer=text, citations=listed)
    assert use_square_brackets(answer).answer == expected
