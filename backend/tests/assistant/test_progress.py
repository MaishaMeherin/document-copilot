import pytest

from app.assistant.progress import describe_search

ALL = ["AAPL", "AMZN", "GOOGL", "MSFT", "NVDA"]


@pytest.mark.parametrize(
    ("tickers", "fiscal_years", "text"),
    [
        (["AAPL"], [2025], " of AAPL for fiscal 2025"),
        (
            ["AAPL", "NVDA"],
            [2021, 2022, 2023, 2024, 2025],
            " of AAPL and NVDA for fiscal 2021 to 2025",
        ),
        (["AAPL"], [2025, 2024], " of AAPL for fiscal 2024 and 2025"),
        (
            ALL,
            [2021, 2023, 2024],
            " of AAPL, AMZN, GOOGL, MSFT and NVDA for fiscal 2021, 2023 and 2024",
        ),
        (["MSFT"], None, " of MSFT"),
        (None, [2022], " for fiscal 2022"),
        (None, None, ""),
    ],
)
def test_names_the_companies_and_years(
    tickers: list[str] | None, fiscal_years: list[int] | None, text: str
) -> None:
    assert describe_search(tickers, fiscal_years) == f"Searching the 10-Ks{text}"


def test_names_only_what_there_is() -> None:
    """The model fills these in, and nothing that it wrote may be shown unchecked."""
    assert describe_search(["Apple is a buy", "AAPL"], [2025, 1999]) == (
        "Searching the 10-Ks of AAPL for fiscal 2025"
    )
    assert describe_search(["TSLA"], [2019]) == "Searching the 10-Ks"
