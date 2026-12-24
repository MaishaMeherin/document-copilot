"""Compare an answer with the passages that the agent was shown, before anyone sees it.

This is ordinary Python: it uses no LLM, network or database. It proves that a figure is in the
passage cited for it, and not that it is the right year or segment.
"""

from collections.abc import Mapping
from decimal import ROUND_HALF_UP, Decimal

from app.assistant.outputs import GroundedAnswer
from app.grounding.figures import (
    Figure,
    find_figures,
    find_passage_ids,
    normalise,
    read_scales,
)
from app.retrieval.passages import SourcePassage

ANY_SCALE = frozenset([1, 10**3, 10**6, 10**9])
# Whole numbers up to this one, without a unit, are not checked: "in 2 of the 5 years".
SMALL = 10


def find_problems(answer: GroundedAnswer, passages: Mapping[str, SourcePassage]) -> list[str]:
    """Return what is wrong with the answer, in words for the model. Empty if it passes."""
    in_text = find_passage_ids(answer.answer)
    listed = list(dict.fromkeys(citation.passage_id for citation in answer.citations))
    problems = [
        f"{passage_id} was never shown to you."
        for passage_id in dict.fromkeys(in_text + listed)
        if passage_id not in passages
    ]
    problems += [
        f"{passage_id} is cited in the answer but missing from `citations`."
        for passage_id in in_text
        if passage_id not in listed
    ]
    problems += [
        f"{passage_id} is in `citations` but not cited in the answer."
        for passage_id in listed
        if passage_id not in in_text
    ]
    if answer.answered and not in_text:
        problems.append(
            "The answer cites no passage. If the filings do not answer the question, or you must "
            "decline it, say so and set `answered` to false."
        )

    found = {
        passage_id: read_passage(passages[passage_id].text)
        for passage_id in in_text
        if passage_id in passages
    }
    # Without a unit of its own, a figure may have one that the answer gives for the whole table.
    answer_scales = read_scales(normalise(answer.answer)) | {1}
    for figure in find_figures(answer.answer):
        if is_checked(figure):
            scales = figure.scales or answer_scales
            problem = check_figure(figure, scales, found, has_citations=bool(in_text))
            problems += [problem] if problem else []
    return list(dict.fromkeys(problems))


def is_checked(figure: Figure) -> bool:
    is_whole = figure.value == figure.value.to_integral_value()
    has_unit = figure.is_percent or figure.scales or not figure.is_plain
    return bool(has_unit or not is_whole or figure.value > SMALL)


def check_figure(
    figure: Figure,
    scales: frozenset[int],
    found: Mapping[str, list[tuple[Figure, frozenset[int]]]],
    has_citations: bool,
) -> str | None:
    # A calculation needs figures from the filings, so an answer without citations has none.
    if figure.is_marked_calculated and has_citations:
        return None
    if not figure.passage_ids:
        return f"{figure.text} has no citation, and is not marked as (calculated)."
    known = [passage_id for passage_id in figure.passage_ids if passage_id in found]
    for passage_id in known:
        if any(supports(source, units, figure, scales) for source, units in found[passage_id]):
            return None
    # A passage that was never shown is already reported.
    if not known:
        return None
    return (
        f"{figure.text} is not in {' or '.join(known)}, which you cite for it. Check the digits, "
        "the unit, the minus sign and the passage ID. If you calculated it, write (calculated) "
        "after it."
    )


def read_passage(text: str) -> list[tuple[Figure, frozenset[int]]]:
    """Return the passage's figures, each with what it may be counted in."""
    text = normalise(text)
    # A few tables do not give their unit, so any will do there.
    table_scales = read_scales(text) or ANY_SCALE
    return [
        (figure, figure.scales or (table_scales if figure.in_table else frozenset([1])))
        for figure in find_figures(text)
    ]


def supports(
    source: Figure, source_scales: frozenset[int], figure: Figure, scales: frozenset[int]
) -> bool:
    """Whether the passage's figure is the answer's figure, or rounds to exactly that."""
    if figure.is_percent:
        # Tables often have a percent sign in the first row only.
        if not (source.is_percent or (source.in_table and source.is_plain)):
            return False
        source_scales = scales = frozenset([1])
    elif source.is_percent:
        return False
    if not has_same_sign(source, figure):
        return False
    return any(
        round_like(source.value * source_scale / scale, figure.value) == figure.value
        for source_scale in source_scales
        for scale in scales
    )


def has_same_sign(source: Figure, figure: Figure) -> bool:
    if source.is_negative is None or figure.is_negative is None:
        return True
    if source.is_negative == figure.is_negative:
        return True
    # One has a minus sign or brackets. The other must then say it in words, such as "a loss of".
    return figure.has_negative_words if source.is_negative else source.has_negative_words


def round_like(value: Decimal, example: Decimal) -> Decimal:
    """Round to as many decimals as the example has."""
    return value.quantize(example, ROUND_HALF_UP)
