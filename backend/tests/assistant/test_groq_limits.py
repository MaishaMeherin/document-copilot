import pytest

from app.assistant.groq_limits import estimate_tokens


@pytest.mark.parametrize(
    ("text", "tokens"),
    [
        ("", 0),
        ("Total net sales", 3),
        # Digits go in threes, and each sign is one.
        ("| $416,161 |", 6),
        ("2025", 2),
        ("telecommunications", 2),
    ],
)
def test_estimates_tokens(text: str, tokens: int) -> None:
    assert estimate_tokens(text) == tokens
