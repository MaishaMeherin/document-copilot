"""Compare an answer with the passages that the agent was shown, before anyone sees it.

This is ordinary Python: it uses no LLM, network or database. It proves that a figure is in the
passage cited for it, or is the result of a calculation that calculations.py repeated, and that
quotes.py found the words in quotation marks. It does not prove that a figure is from the right
year or segment, or that a claim in other words is true.
"""

from collections.abc import Mapping, Sequence

from app.assistant.outputs import GroundedAnswer
from app.grounding.calculations import (
    Calculation,
    check_calculations,
    get_units,
    gives,
    is_stated,
)
from app.grounding.figures import (
    SMALL,
    Figure,
    Source,
    find_figures,
    find_passage_ids,
    normalise,
    read_passage,
    read_scales,
    round_like,
)
from app.grounding.quotes import check_quotes
from app.retrieval.passages import SourcePassage


def find_problems(answer: GroundedAnswer, passages: Mapping[str, SourcePassage]) -> list[str]:
    """Return what is wrong with the answer, in words for the model. Empty if it passes.

    The passages are those that the model still sees, so it cannot cite one from memory.
    """
    in_text = find_cited_ids(answer)
    listed = list(dict.fromkeys(citation.passage_id for citation in answer.citations))
    problems = [
        f"You do not see {passage_id}: it was removed, or never shown to you. Cite only passages "
        "that you see now. Search for it again, or leave out what you cite it for."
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

    found = read_cited_passages(answer, passages)
    calculations = check_calculations(answer.calculations, found)
    problems += [each.problem for each in calculations if each.problem]
    for figure in find_figures(answer.answer):
        if is_checked(figure):
            scales = get_scales(figure, answer.answer)
            problem = check_figure(figure, scales, found, calculations)
            if problem and not figure.passage_ids and not figure.is_marked_calculated:
                problem += say_where_to_cite(figure, scales, found)
            problems += [problem] if problem else []
    problems += check_quotes(answer.answer, passages)
    return list(dict.fromkeys(problems))


def find_cited_ids(answer: GroundedAnswer) -> list[str]:
    """Return the passages cited in the answer's text and its calculations."""
    return find_passage_ids("\n".join([answer.answer, *answer.calculations]))


def read_cited_passages(
    answer: GroundedAnswer, passages: Mapping[str, SourcePassage]
) -> dict[str, list[Source]]:
    """Return the figures of each passage that the answer cites, if it was shown."""
    return {
        passage_id: read_passage(passages[passage_id].text)
        for passage_id in find_cited_ids(answer)
        if passage_id in passages
    }


def get_scales(figure: Figure, answer: str) -> frozenset[int]:
    """Return what the figure may be counted in.

    Without a unit of its own, it may have one that the answer gives for the whole table.
    """
    return figure.scales or read_scales(normalise(answer)) | {1}


def is_checked(figure: Figure) -> bool:
    is_whole = figure.value == figure.value.to_integral_value()
    has_unit = figure.is_percent or figure.scales or not figure.is_plain
    return bool(has_unit or not is_whole or figure.value > SMALL)


def check_figure(
    figure: Figure,
    scales: frozenset[int],
    found: Mapping[str, Sequence[Source]],
    calculations: Sequence[Calculation],
) -> str | None:
    units = get_units(figure, scales)
    if any(
        gives(value, figure, units)
        for calculation in calculations
        # A later mark may belong to another figure, so only the exact result counts then.
        if figure.is_marked_calculated
        or (figure.is_marked_later and is_stated(figure, calculation.result, units))
        for value in calculation.values
    ):
        return None
    if not figure.passage_ids and figure.is_marked_later and not figure.is_marked_calculated:
        return f"{figure.text} has no citation, and no line in `calculations` gives exactly that."
    if not figure.passage_ids and not figure.is_marked_calculated:
        return f"{figure.text} has no citation, and is not marked as (calculated)."
    known = [passage_id for passage_id in figure.passage_ids if passage_id in found]
    if any(is_in(figure, scales, found[passage_id]) for passage_id in known):
        return None
    if figure.is_marked_calculated:
        return f"{figure.text} is marked as calculated, but nothing in `calculations` gives it."
    # A passage that the model does not see is already reported.
    if not known:
        return None
    return (
        f"{figure.text} is not in {' or '.join(known)}, which you cite for it. Check the digits, "
        "the unit, the minus sign and the passage ID. If you calculated it, write (calculated) "
        "directly after it, and add the calculation to `calculations`."
    )


def say_where_to_cite(
    figure: Figure, scales: frozenset[int], found: Mapping[str, Sequence[Source]]
) -> str:
    """Name the cited passages that have this figure. Its citation is often one sentence away."""
    having = [each for each, sources in found.items() if is_in(figure, scales, sources)]
    if not having:
        return ""
    place = "cell" if figure.in_table else "sentence"
    # Only if, because a margin that was calculated can be the same as some other percentage.
    ids = " or ".join(f"[{each}]" for each in having)
    return f" If it is from there, write {ids} in the same {place}."


def is_in(figure: Figure, scales: frozenset[int], sources: Sequence[Source]) -> bool:
    return any(supports(source, units, figure, scales) for source, units in sources)


def supports(
    source: Figure, source_scales: frozenset[int], figure: Figure, scales: frozenset[int]
) -> bool:
    """Whether the passage's figure is the answer's figure, or rounds to exactly that."""
    if figure.is_percent:
        if not source.may_be_percent:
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
    # An expense in brackets is still an amount that was spent, whatever the answer calls it.
    if source.is_expense and not figure.is_percent:
        return True
    # One has a minus sign or brackets. The other must then say it in words, such as "a loss of".
    return figure.has_negative_words if source.is_negative else source.has_negative_words
