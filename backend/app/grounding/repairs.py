"""Repair three small slips in an answer, so that the model does not have to write it again.

Only these three, and only if it is clear which figure or passage is meant:
- the last digit of a calculated result is one off, as in 27.2% for 27.1%
- "(calculated)" is missing after a figure that is exactly the result of a right calculation
- a line of `calculations` leaves out a passage that it uses, but the answer cites it elsewhere

Also writes citations in round brackets with square ones, before the check.
"""

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from decimal import Decimal
from re import Match

from app.assistant.outputs import GroundedAnswer
from app.grounding.calculations import (
    Calculation,
    check_calculations,
    get_units,
    gives,
    is_stated,
    write_ids,
)
from app.grounding.figures import (
    NUMBER,
    SMALL,
    Figure,
    Source,
    find_figures,
    find_passage_ids,
)
from app.grounding.validator import (
    check_figure,
    find_problems,
    get_scales,
    is_checked,
    read_cited_passages,
)
from app.retrieval.passages import SourcePassage

MARK = " (calculated)"
# As in "(P6)", "(P6, P7)" and "(both from P6)".
ROUND_BRACKETS = re.compile(r"\(([^()\[\]\n]*\bP\d+\b[^()\[\]\n]*)\)")


@dataclass(frozen=True)
class Repaired:
    answer: GroundedAnswer
    # What was changed, in words for the log.
    changes: list[str]


@dataclass(frozen=True)
class Line:
    """A line of `calculations`, and what the check found out about it."""

    text: str
    passage_ids: frozenset[str]
    calculation: Calculation

    @property
    def is_slip(self) -> bool:
        return self.calculation.right_digits is not None


def use_square_brackets(answer: GroundedAnswer) -> GroundedAnswer:
    """Write "(P6)" as "[P6]", which is how the check and the chat find a citation.

    Only for passages that the answer lists, because "P5" can also be the name of a product.
    """
    listed = {citation.passage_id for citation in answer.citations}

    def change(match: Match[str]) -> str:
        ids = re.findall(r"P\d+", match[1])
        if listed.issuperset(ids) and not re.sub(r"P\d+|\band\b|[,;\s]", "", match[1]):
            return write_ids(ids)
        return re.sub(
            r"\bP\d+\b", lambda each: f"[{each[0]}]" if each[0] in listed else each[0], match[0]
        )

    return answer.model_copy(update={"answer": ROUND_BRACKETS.sub(change, answer.answer)})


def repair_slips(answer: GroundedAnswer, passages: Mapping[str, SourcePassage]) -> Repaired | None:
    """Return the answer with its slips repaired, or None if that is not enough for it to pass."""
    found = read_cited_passages(answer, passages)
    answer, changes = add_missing_ids(answer, found)
    lines = [
        Line(text, frozenset(find_passage_ids(text)), calculation)
        for text, calculation in zip(
            answer.calculations, check_calculations(answer.calculations, found), strict=True
        )
    ]
    calculations = [line.calculation for line in lines]
    text = answer.answer
    corrected: dict[str, str] = {}
    for index, figure in enumerate(find_figures(answer.answer)):
        scales = get_scales(figure, answer.answer)
        claims = [line for line in lines if may_be_from(line, figure, scales)]
        if is_marked(figure):
            if not any(line.is_slip for line in claims):
                continue
            owners = find_owners(figure, claims)
            if len(owners) != 1:
                return None
            [line] = owners
            if not line.is_slip:
                continue
            edited = replace_digits(text, index, line.calculation.right_digits)
            corrected[line.text] = correct_line(line)
            change = f"from {corrected[line.text]}"
        elif is_checked(figure) and check_figure(figure, scales, found, calculations):
            owners = find_owners(figure, claims)
            if not owners or any(line.is_slip for line in owners):
                return None
            edited = add_mark(text, index)
            change = f"marked (calculated), from {owners[0].text}"
        else:
            continue
        if edited is None:
            return None
        text = edited
        changes.append(f"{figure.text} is now {find_figures(text)[index].text}, {change}")
    if not changes:
        return None
    repaired = answer.model_copy(
        update={
            "answer": text,
            "calculations": [corrected.get(line.text, line.text) for line in lines],
        }
    )
    # This also finds a wrong result that no figure shows, which may be hidden in the words.
    return None if find_problems(repaired, passages) else Repaired(repaired, changes)


def add_missing_ids(
    answer: GroundedAnswer, found: Mapping[str, Sequence[Source]]
) -> tuple[GroundedAnswer, list[str]]:
    """Let each calculation cite all its passages, if it is clear which one it leaves out."""
    lines, changes = [], []
    for text, calculation in zip(
        answer.calculations, check_calculations(answer.calculations, found), strict=True
    ):
        if ids := write_ids(calculation.missing_ids):
            changes.append(f"{ids} added to {text}")
            text = f"{text} {ids}"
        lines.append(text)
    return answer.model_copy(update={"calculations": lines}), changes


def is_marked(figure: Figure) -> bool:
    return figure.is_marked_calculated or figure.is_marked_later


def may_be_from(line: Line, figure: Figure, scales: frozenset[int]) -> bool:
    """Whether the figure says what this line gives. Only a marked one may be rounded."""
    units = get_units(figure, scales)
    if is_stated(figure, line.calculation.result, units):
        return True
    return (
        figure.is_marked_calculated
        and not line.is_slip
        and any(gives(value, figure, units) for value in line.calculation.values)
    )


def find_owners(figure: Figure, claims: Sequence[Line]) -> Sequence[Line]:
    """Narrow down the lines that a figure may be from, by what the answer has around it."""
    cited = claims
    if figure.passage_ids:
        cited = [line for line in claims if line.passage_ids.intersection(figure.passage_ids)]
    if not figure.in_table:
        # The next citation may belong to another figure of the sentence. So it cannot settle
        # which of two lines is meant.
        return claims if cited else []
    # A row often has a figure that its result comes from, such as the operating income of a margin.
    around = read_numbers(figure.row) - {figure.value}
    in_row = [line for line in cited if read_numbers(line.text) & around]
    return in_row if len(in_row) == 1 else cited


def read_numbers(text: str) -> set[Decimal]:
    """Return the numbers in a text, except the small ones that a formula may have itself."""
    numbers = {read_digits(match) for match in NUMBER.finditer(text)}
    return {each for each in numbers if each > SMALL or each != each.to_integral_value()}


def replace_digits(text: str, index: int, digits: Decimal) -> str | None:
    def change(match: Match[str]) -> str:
        start, end = (place - match.start() for place in match.span("digits"))
        return match.group()[:start] + write_digits(digits, match) + match.group()[end:]

    return edit_figure(text, index, change, value=digits)


def add_mark(text: str, index: int) -> str | None:
    return edit_figure(text, index, lambda match: match.group() + MARK, is_marked_calculated=True)


def edit_figure(
    text: str, index: int, change: Callable[[Match[str]], str], **expected: object
) -> str | None:
    """Change one figure of the text, and make sure that it is this one and no other.

    find_figures reads a cleaned copy, in which places have moved. So each number that may be the
    figure is changed in turn, until exactly the right one of the figures is different.
    """
    figures = find_figures(text)
    wanted = [get_key(figure) for figure in figures]
    wanted[index] = get_key(replace(figures[index], **expected))
    for match in NUMBER.finditer(text):
        if read_digits(match) == figures[index].value:
            edited = text[: match.start()] + change(match) + text[match.end() :]
            if [get_key(figure) for figure in find_figures(edited)] == wanted:
                return edited
    return None


def get_key(figure: Figure) -> tuple:
    """What a figure says. Its text is left out, and so is a mark later in the sentence."""
    details = (figure.value, figure.is_negative, figure.is_percent, figure.scales)
    return *details, figure.passage_ids, figure.is_marked_calculated


def correct_line(line: Line) -> str:
    """Put the right result in the line, whose last number it is."""
    matches = [
        match
        for match in NUMBER.finditer(line.text)
        if read_digits(match) == line.calculation.result.value
    ]
    start, end = matches[-1].span("digits")
    digits = write_digits(line.calculation.right_digits, matches[-1])
    return line.text[:start] + digits + line.text[end:]


def read_digits(match: Match[str]) -> Decimal:
    return Decimal(match["digits"].replace(",", ""))


def write_digits(digits: Decimal, match: Match[str]) -> str:
    """Write a number with thousands separators, if the one that it replaces has them."""
    return f"{digits:,}" if "," in match["digits"] else str(digits)
