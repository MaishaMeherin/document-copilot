import pytest
from pydantic_ai.exceptions import ModelHTTPError

from app.assistant.groq_limits import estimate_tokens, get_excess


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


def test_reads_how_far_over_the_limit_a_request_was() -> None:
    body = {"error": {"message": "(TPM): Limit 8000, Requested 8045, please reduce your message"}}
    assert get_excess(ModelHTTPError(413, "gpt-oss", body)) == 45
    # A limit per minute has the same words, but waiting is enough then.
    assert get_excess(ModelHTTPError(429, "gpt-oss", body)) is None
    assert get_excess(ModelHTTPError(413, "gpt-oss", "Payload Too Large")) is None
