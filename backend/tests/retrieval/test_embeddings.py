from collections.abc import Iterable

import numpy as np

from app.retrieval.embeddings import embed_passages, embed_question


class StandInModel:
    """Embeds a text as its length, and marks questions with a 1."""

    def passage_embed(self, texts: Iterable[str], batch_size: int) -> Iterable[np.ndarray]:
        return (np.array([len(text), 0], dtype=np.float32) for text in texts)

    def query_embed(self, query: str) -> Iterable[np.ndarray]:
        yield np.array([len(query), 1], dtype=np.float32)


def test_embeds_each_passage_in_order() -> None:
    vectors = list(embed_passages(StandInModel(), ["four", "seventy"]))
    assert vectors == [[4.0, 0.0], [7.0, 0.0]]
    # The database driver takes plain floats, not NumPy's.
    assert type(vectors[0][0]) is float


def test_yields_passages_before_all_are_embedded() -> None:
    def texts() -> Iterable[str]:
        yield "four"
        raise AssertionError("asked for the next text too early")

    assert next(embed_passages(StandInModel(), texts())) == [4.0, 0.0]


def test_embeds_a_question_as_one_vector() -> None:
    assert embed_question(StandInModel(), "Why?") == [4.0, 1.0]
