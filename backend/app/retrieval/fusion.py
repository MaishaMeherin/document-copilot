from collections import defaultdict
from collections.abc import Sequence
from uuid import UUID

# The usual value. A higher one narrows the gap between a first place and a tenth.
RANK_CONSTANT = 60


def reciprocal_rank_fusion(rankings: Sequence[Sequence[UUID]]) -> list[UUID]:
    """Combine ranked lists into one, best first, favouring IDs that are in several.

    Only positions count, because the scores of different searches cannot be compared. On a
    tie, the ID that was seen first stays first.
    """
    scores: defaultdict[UUID, float] = defaultdict(float)
    for ranking in rankings:
        for rank, chunk_id in enumerate(ranking, start=1):
            scores[chunk_id] += 1 / (RANK_CONSTANT + rank)
    return sorted(scores, key=scores.__getitem__, reverse=True)
