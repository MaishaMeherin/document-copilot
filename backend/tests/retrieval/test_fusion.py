from uuid import UUID

import pytest

from app.retrieval.fusion import reciprocal_rank_fusion

A, B, C, D = (UUID(int=number) for number in range(1, 5))


def make_ids(count: int) -> list[UUID]:
    return [UUID(int=number) for number in range(100, 100 + count)]


def test_a_chunk_in_both_lists_beats_one_that_is_first_in_a_single_list() -> None:
    assert reciprocal_rank_fusion([[A, B], [C, B]]) == [B, A, C]


def test_even_last_place_in_both_lists_beats_first_place_in_one() -> None:
    others = make_ids(97)
    semantic, keyword = [A, *others[:48], B], [*others[48:], B]
    assert len(semantic) == len(keyword) == 50
    assert reciprocal_rank_fusion([semantic, keyword])[0] == B


def test_better_positions_win_among_chunks_in_both_lists() -> None:
    assert reciprocal_rank_fusion([[A, B, C], [B, A, C]]) == [A, B, C]
    assert reciprocal_rank_fusion([[A, B, C], [B, C, A]]) == [B, A, C]


def test_ties_keep_the_order_in_which_chunks_were_seen() -> None:
    assert reciprocal_rank_fusion([[A, B], [C, D]]) == [A, C, B, D]
    assert reciprocal_rank_fusion([[D, C], [B, A]]) == [D, B, C, A]


@pytest.mark.parametrize(
    ("rankings", "fused"),
    [([], []), ([[], []], []), ([[A, B], []], [A, B]), ([[], [A, B]], [A, B])],
)
def test_empty_lists_change_nothing(rankings: list[list[UUID]], fused: list[UUID]) -> None:
    assert reciprocal_rank_fusion(rankings) == fused
