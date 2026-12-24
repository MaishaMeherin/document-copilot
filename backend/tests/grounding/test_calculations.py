import pytest

from app.grounding.calculations import check_calculations
from app.grounding.figures import read_passage

TABLE = """\
| (in millions, except per share amounts) | 2024 | 2025 |
| - | - | - |
| Research and development | $31,370 | $34,550 |
| Purchases of property and equipment | (82,999) | (131,819) |
| International operating income (loss) | 3,792 | $ (924) |
| Diluted earnings per share | $6.08 | $7.46 |
| Share of net sales | 12% | 11 |
| Cost of sales | (18,000) | (20,000) |

We had approximately 164,000 employees. Cash fell by $2.5 billion."""
FOUND = {"P1": read_passage(TABLE), "P2": read_passage("Demand was strong in 45 countries.")}


def check(*texts: str) -> list[str]:
    return [each.problem for each in check_calculations(texts, FOUND) if each.problem]


@pytest.mark.parametrize(
    "text",
    [
        "34,550 / 31,370 - 1 = 10.1% [P1]",
        "(34,550 - 31,370) / 31,370 = 10.1% [P1]",
        "($34,550 - $31,370) / $31,370 * 100 = 10.1% [P1]",
        "(34,550 \u2212 31,370) \u00f7 31,370 \u00d7 100 \u2248 10.1%\u3010P1\u3011",
        "34,550 [P1] / 31,370 [P1] - 1 = 10.1%",
        "R&D growth in 2025: 34,550 / 31,370 - 1 = **10.1%** [P1]",
        "34,550 / 31,370 - 1 = 0.101 [P1]",
        "7.46 / 6.08 - 1 = 22.7% [P1]",
        "(34,550 + 31,370) / 2 = 32,960 [P1]",
        "(34,550 / 31,370) ^ (1/2) - 1 = 4.9% [P1]",
        "34,550 * 11% = 3,801 [P1]",
        "100% - 12% = 88% [P1]",
        # A loss, in all the ways to write it.
        "(924) / 34,550 = -2.7% [P1]",
        "$(924) / 34,550 = (2.7)% [P1]",
        "-924 / $34,550 = -2.7% [P1]",
        "3,792 - (924) = 4,716 [P1]",
        "(924) / 34,550 = -3% [P1]",
        "-(3,792 + 31,370) / 34,550 = -101.8% [P1]",
        "(924) / 34,550 / 100 = 0.0 [P1]",
        # Filings put spending in brackets, but it is used as a positive figure.
        "131,819 / 34,550 = 3.8x [P1]",
        "20,000 / 34,550 = 57.9% [P1]",
        # Its brackets may stay, with either sign for the result.
        "(20,000) / 34,550 = 57.9% [P1]",
        "(20,000) / 34,550 = -57.9% [P1]",
        "(20,000) / (18,000) - 1 = 11.1% [P1]",
        "(20,000) - (18,000) = 2,000 [P1]",
        "34,550 - (20,000) = 14,550 [P1]",
        # In different units, if each is given.
        "2.5 billion / 34,550 million = 7.2% [P1]",
        "$34,550 million / 164,000 = $210,671 [P1]",
    ],
)
def test_accepts_a_right_calculation(text: str) -> None:
    assert check(text) == []


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("34,550 / 31,370 - 1 = 10.2% [P1]", "it is 10.1%, not 10.2%"),
        ("34,550 / 31,370 - 1 = 1.1% [P1]", "it is 10.1%, not 1.1%"),
        ("31,370 / 34,550 - 1 = 9.2% [P1]", "it is -9.2%, not 9.2%"),
        ("34,550 + 31,370 = 65,900 [P1]", "it is 65,920, not 65,900"),
        ("34,550 + 31,370 = $65.8 billion [P1]", "it is 65.9, not $65.8 billion"),
        ("34,550 / 31,370 * 100 = 1.1% [P1]", "it is 110.1%, not 1.1%"),
        ("(20,000) / 34,550 = 57.8% [P1]", "it is 57.9%, not 57.8%"),
        ("20,000 / 34,550 = -57.9% [P1]", "it is 57.9%, not -57.9%"),
        # A loss, unlike an expense, keeps its sign.
        ("(924) / 34,550 = 2.7% [P1]", "it is -2.7%, not 2.7%"),
    ],
)
def test_gives_the_right_result_of_a_wrong_calculation(text: str, message: str) -> None:
    (problem,) = check(text)
    assert f"is wrong: {message}." in problem


@pytest.mark.parametrize(
    ("text", "missing"),
    [
        ("34,560 / 31,370 - 1 = 10.2% [P1]", "34,560, which is not in P1"),
        ("34,550 / 31,370 - 1 = 10.1% [P2]", "34,550, 31,370, which is not in P2"),
        ("34,550 / 31,370 - 1 = 10.1%", "34,550, 31,370, which is not from a passage"),
        # Without its brackets, a loss would become a profit.
        ("924 / 34,550 = 2.7% [P1]", "924, which is not in P1"),
        ("(34,550) / 31,370 = -110.1% [P1]", "(34,550), which is not in P1"),
        # A rounded figure would make the result less exact.
        ("34.6 billion / 31,370 million - 1 = 10.3% [P1]", "34.6billion, which is not in P1"),
        # Billions and millions, without saying so.
        ("2.5 / 34,550 = 0.0% [P1]", "2.5, which is not in P1"),
        ("34,550 * 13% = 4,492 [P1]", "13%, which is not in P1"),
        ("34,550 * 12 = 414,600 [P1]", "12, which is not in P1"),
    ],
)
def test_finds_a_figure_that_is_not_in_the_passage(text: str, missing: str) -> None:
    (problem,) = check(text)
    assert f"uses {missing}" in problem


@pytest.mark.parametrize("unit", ["percentage points", "pts", "pt", "ppts", "pp"])
def test_a_difference_may_be_in_percentage_points(unit: str) -> None:
    shares = ["31,370 / 82,999 = 37.8% [P1]", "34,550 / 131,819 = 26.2% [P1]"]
    assert check(*shares, f"26.2% - 37.8% = -11.6 {unit}") == []
    (problem,) = check(*shares, f"26.2% - 37.8% = -12.6 {unit}")
    assert "it is -11.6%, not -12.6" in problem


def test_a_calculation_needs_a_figure_from_a_passage() -> None:
    (problem,) = check("1 / 4 = 25% [P1]")
    assert "uses no figure from a passage" in problem


def test_a_calculation_can_use_an_earlier_result() -> None:
    first, second = "31,370 / 82,999 = 37.8% [P1]", "34,550 / 131,819 = 26.2% [P1]"
    difference = "26.2% - 37.8% = -11.6 percentage points"
    assert check(first, second, difference) == []
    # But not a later one, or two could prove each other.
    assert len(check(first, difference, second)) == 1


@pytest.mark.parametrize(
    "text",
    [
        "",
        "10.1% [P1]",
        "34,550 / 31,370 - 1 = [P1]",
        "34,550 / 31,370 = 10.1% or 11% [P1]",
        "34,550 over 31,370 = 110.1% [P1]",
        "(34,550 / 31,370 = 110.1% [P1]",
        "34,550 // 31,370 = 1 [P1]",
        "print(34,550 + 1) = 1 [P1]",
        "34,550 / (31,370 - 31,370) = 5% [P1]",
        "34,550 ^ 34,550 ^ 34,550 = 5 [P1]",
        "34,550" + " + 31,370" * 5000 + " = 5 [P1]",
    ],
)
def test_says_when_a_calculation_cannot_be_read(text: str) -> None:
    (problem,) = check(text)
    assert "cannot be read" in problem
