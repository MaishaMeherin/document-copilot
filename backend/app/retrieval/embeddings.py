"""Embed passages and questions with the same local model, so that they can be compared.

Embedding is CPU-bound and synchronous: in a request, run it in a worker thread.
"""

from collections.abc import Iterator

from fastembed import TextEmbedding

from app.config import settings

# Small batches limit memory use.
BATCH_SIZE = 32


def load_model() -> TextEmbedding:
    """Load the embedding model, which is downloaded first if it is not on this computer."""
    return TextEmbedding(settings.embedding_model)


def embed_passages(model: TextEmbedding, texts: list[str]) -> Iterator[list[float]]:
    """Embed each text, in order, yielding a batch at a time so that callers can show progress.

    The model silently cuts off texts over its token limit.
    """
    for vector in model.passage_embed(texts, batch_size=BATCH_SIZE):
        yield vector.tolist()


def embed_question(model: TextEmbedding, question: str) -> list[float]:
    (vector,) = model.query_embed(question)
    return vector.tolist()
