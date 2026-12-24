"""Repeat the calculations behind an answer, such as "24,631 / 90,757 = 27.1% [P5]"."""

import ast
import operator
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from decimal import Decimal

from app.grounding.figures import (
    ANY_SCALE,
    CITATION,
    SCALES,
    SMALL,
    Figure,
    Source,
    find_figures,
    find_passage_ids,
    normalise,
    round_like,
)

OPERATORS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
}
PERCENT = Decimal("0.01")

# Read after all spaces are removed.
INPUT = re.compile(
    r"""
    \$?(?P<minus>(?<![\w.%)])-)?                        # a sign, and not "a - b"
    \$?(?P<bracket>\((?=\$?[\d,.]+%?[a-z]*\)))?\$?      # "(924)" alone in brackets means -924
    (?P<digits>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?|\.\d+)
    (?P<percent>%)?
    (?P<scale>thousand|million|billion|trillion)?
    (?(bracket)\))
    """,
    re.VERBOSE | re.IGNORECASE,
)


@dataclass(frozen=True)
class Calculation:
    # What it gives. There are several values if its figures may be in several units, and none if
    # it cannot be read. If it has a problem, these are what the model says that it gives.
    values: tuple[Decimal, ...]
    # The figure after its equals sign.
    result: Figure | None = None
    problem: str | None = None
    # The right result, without its sign, if only the last digit of the stated one is one off.
    right_digits: Decimal | None = None
    # The passages to cite too, if each missing figure is in exactly one other cited passage.
    missing_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class Input:
    """A figure that a calculation starts from."""

    text: str
    # With its sign, and as written: 924 for "$924 million", and 5 for "5%".
    value: Decimal
    is_percent: bool
    # None if it has no unit of its own.
    scale: int | None
    # A number of the formula itself, such as the 1 in "a / b - 1". It needs no passage.
    is_constant: bool


def check_calculations(
    texts: Iterable[str], found: Mapping[str, Sequence[Source]]
) -> list[Calculation]:
    calculations: list[Calculation] = []
    for text in texts:
        calculations.append(check_calculation(text, found, calculations))
    return calculations


def check_calculation(
    text: str, found: Mapping[str, Sequence[Source]], earlier: Iterable[Calculation]
) -> Calculation:
    """Repeat a calculation, whose figures must be in its passages or be an earlier result."""
    unreadable = Calculation(
        (),
        problem=f'"{text}" in `calculations` cannot be read. Write it like '
        '"24,631 / 90,757 = 27.1% [P5]", with only figures, + - * / and brackets.',
    )
    # Without a label, as in "AWS 2023: 24,631 / 90,757".
    formula = clean(text).partition("=")[0].rpartition(":")[2]
    result = read_result(text)
    if result is None:
        return unreadable
    stated = tuple(result.value * unit * get_sign(result) for unit in get_units(result))

    inputs = [read_input(match) for match in INPUT.finditer(formula)]
    if all(each.is_constant for each in inputs):
        problem = f'"{text}" in `calculations` uses no figure from a passage.'
        return Calculation(stated, result, problem)
    ids = find_passage_ids(text)
    sources = [source for each in ids for source in found.get(each, ())]
    # Such as two margins, for their difference.
    results = [each.result for each in earlier if each.result]
    sources += [(each, each.scales or ANY_SCALE) for each in results]
    # Figures without a unit are as their table has them, so they must all be in the same one.
    missing = {
        scale: [each for each in inputs if not is_known(each, each.scale or scale, sources)]
        for scale in sorted(ANY_SCALE)
    }
    fewest = min(missing.values(), key=len)
    if fewest:
        # Without any citation, every unit misses all the figures, so each has to be tried.
        possible = {
            find_missing_ids(figures, scale, found)
            for scale, figures in missing.items()
            if len(figures) == len(fewest)
        } - {()}
        missing_ids = possible.pop() if len(possible) == 1 else ()
        problem = describe_missing(text, fewest, ids, missing_ids)
        return Calculation(stated, result, problem, missing_ids=missing_ids)

    # The names are what is left of the formula, for ast to read.
    numbers = iter(range(len(inputs)))
    tree = INPUT.sub(lambda match: f"x{next(numbers)}", formula).replace("^", "**")
    is_times_100 = any(each.text == "100" for each in inputs)
    # An expense may keep its brackets, but it is still an amount that was spent.
    positive = [
        replace(each, value=abs(each.value)) if is_expense(each, sources) else each
        for each in inputs
    ]
    try:
        body = ast.parse(tree, mode="eval").body

        def calculate(version: Sequence[Input], scale: int) -> Decimal:
            values = {f"x{i}": get_value(each, scale) for i, each in enumerate(version)}
            # As in "24,631 / 90,757 * 100 = 27.1%".
            return evaluate(body, values) * (PERCENT if result.is_percent and is_times_100 else 1)

        known = [scale for scale, unknown in missing.items() if not unknown]
        as_written = [calculate(inputs, scale) for scale in known]
        as_spent = [calculate(positive, scale) for scale in known]
        if any(gives(value, result, get_units(result)) for value in as_written + as_spent):
            # Even if the line says -8.3%, the answer may say "8.3% of net sales".
            size = replace(result, is_negative=False)
            same = [value for value in as_spent if gives(abs(value), size, get_units(size))]
            return Calculation(tuple(as_written + same), result)
        right = describe_value(as_written + as_spent, result)
        # Without a unit, the result is only compared with the line as it is written. A ratio
        # could otherwise be read in thousands.
        scales = known if result.is_percent or result.scales else [1]
        values = [calculate(version, scale) for version in (inputs, positive) for scale in scales]
        right_digits = find_right_digits(values, result)
    except (SyntaxError, ValueError, ArithmeticError, RecursionError):
        return unreadable
    return Calculation(
        stated,
        result,
        f'"{text}" in `calculations` is wrong: it is {right}, not {result.text}. Correct it there '
        "and in the answer.",
        right_digits,
    )


def find_missing_ids(
    missing: Iterable[Input], scale: int, found: Mapping[str, Sequence[Source]]
) -> tuple[str, ...]:
    """Return the passages that have these figures, or none if that is not clear for all."""
    ids = []
    for given in missing:
        owners = [each for each in found if is_known(given, given.scale or scale, found[each])]
        if len(owners) != 1:
            return ()
        ids += owners
    return tuple(dict.fromkeys(ids))


def find_right_digits(values: Iterable[Decimal], result: Figure) -> Decimal | None:
    """Return the right result, without its sign, if the stated one's last digit is one off."""
    [unit] = get_units(result, [1])
    stated = result.value * get_sign(result)
    step = Decimal(1).scaleb(result.value.as_tuple().exponent)
    rounded = {round_like(value / unit, result.value) for value in values}
    # A result of zero, or one with the other sign, says something else.
    near = [each for each in rounded if abs(each - stated) == step and each * stated > 0]
    return abs(near[0]) if len(near) == 1 else None


def read_result(text: str) -> Figure | None:
    """Return the figure after the last equals sign, if there is exactly one."""
    _, equals, after = clean(text, spaces=True).rpartition("=")
    figures = find_figures(after)
    return figures[0] if equals and len(figures) == 1 else None


def clean(text: str, spaces: bool = False) -> str:
    """Remove the citations, and use the same signs everywhere."""
    # normalise removes asterisks, because in an answer they only make text bold.
    text = normalise(text.replace("**", "^").replace("*", "×")).replace("≈", "=")
    text = CITATION.sub("", text).replace("×", "*").replace("÷", "/")
    return text if spaces else re.sub(r"\s", "", text)


def read_input(match: re.Match[str]) -> Input:
    value = Decimal(match["digits"].replace(",", ""))
    is_whole = value == value.to_integral_value()
    is_plain = match.group() == match["digits"] and "," not in match["digits"]
    is_negative = bool(match["minus"]) != bool(match["bracket"])
    return Input(
        text=match.group(),
        value=-value if is_negative else value,
        is_percent=bool(match["percent"]),
        scale=SCALES[match["scale"].lower()] if match["scale"] else None,
        is_constant=match.group() in ("100", "100%") or (is_plain and is_whole and value <= SMALL),
    )


def is_known(given: Input, scale: int, sources: Iterable[Source]) -> bool:
    """Whether a passage has exactly this figure. A rounded one would make the result less exact."""
    return given.is_constant or any(
        has_same_amount(given, scale, source, source_scales)
        # Filings put spending in brackets, and it is used as a positive figure.
        and (
            source.is_negative in (None, given.value < 0)
            or source.has_negative_words
            or (source.is_expense and not given.is_percent)
        )
        for source, source_scales in sources
    )


def is_expense(given: Input, sources: Iterable[Source]) -> bool:
    """Whether it has the brackets of an expense in a passage, and not those of a loss."""
    return not given.is_percent and any(
        source.is_expense and has_same_amount(given, given.scale or scale, source, [scale])
        for source, source_scales in sources
        for scale in source_scales
    )


def has_same_amount(given: Input, scale: int, source: Figure, source_scales: Iterable[int]) -> bool:
    if given.is_percent:
        return source.may_be_percent and source.value == abs(given.value)
    amount = abs(given.value) * scale
    return not source.is_percent and any(source.value * each == amount for each in source_scales)


def get_value(given: Input, scale: int) -> Decimal:
    if given.is_percent:
        return given.value * PERCENT
    return given.value if given.is_constant else given.value * (given.scale or scale)


def evaluate(node: ast.expr, values: Mapping[str, Decimal]) -> Decimal:
    match node:
        case ast.Name(id=name) if name in values:
            return values[name]
        case ast.UnaryOp(op=ast.USub(), operand=operand):
            return -evaluate(operand, values)
        case ast.BinOp(left=left, op=op, right=right) if type(op) in OPERATORS:
            return OPERATORS[type(op)](evaluate(left, values), evaluate(right, values))
    raise ValueError("not a calculation")


def gives(value: Decimal, figure: Figure, units: Iterable[Decimal | int]) -> bool:
    """Whether the exact value rounds to exactly this figure."""
    is_negative = value < 0
    has_sign = figure.is_negative in (None, is_negative) or figure.value == 0
    # As in "fell 5%", for -5%.
    if not has_sign and not (is_negative and figure.has_negative_words):
        return False
    return any(round_like(abs(value) / unit, figure.value) == figure.value for unit in units)


def is_stated(figure: Figure, result: Figure | None, units: Iterable[Decimal | int]) -> bool:
    """Whether the figure is the result that a line gives, and not a rounded one."""
    return result is not None and any(
        figure.value * unit == result.value * result_unit
        for unit in units
        for result_unit in get_units(result)
    )


def get_units(figure: Figure, otherwise: Iterable[int] = ANY_SCALE) -> Iterable[Decimal | int]:
    """Return what the figure may be counted in, for one that has no unit of its own."""
    return (PERCENT,) if figure.is_percent else figure.scales or otherwise


def get_sign(figure: Figure) -> int:
    return -1 if figure.is_negative else 1


def describe_value(values: Iterable[Decimal], result: Figure) -> str:
    """Write the right result like the stated one, in the unit that brings it closest."""
    amounts = (value / unit for value in values for unit in get_units(result))
    closest = min(amounts, key=lambda amount: abs(amount - result.value * get_sign(result)))
    return f"{round_like(closest, result.value):,}{'%' if result.is_percent else ''}"


def describe_missing(
    text: str, missing: Sequence[Input], ids: Sequence[str], missing_ids: Sequence[str]
) -> str:
    figures = ", ".join(each.text for each in missing)
    where = f"not in {' or '.join(ids)}" if ids else "not from a passage, because it cites none"
    problem = f'"{text}" in `calculations` uses {figures}, which is {where}.'
    if missing_ids:
        return (
            f"{problem} {' and '.join(missing_ids)} has it, so write "
            f"{write_ids(missing_ids)} in that line too."
        )
    return (
        f"{problem} Use the figures exactly as the passage has them, with the brackets of a loss, "
        "and cite the passage."
    )


def write_ids(ids: Iterable[str]) -> str:
    return "".join(f"[{each}]" for each in ids)
