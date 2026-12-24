"""Find the figures in an answer or a passage, with the words around them that give them meaning."""

import re
from collections.abc import Iterator
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

SCALES = {"k": 10**3, "thousand": 10**3, "m": 10**6, "mm": 10**6, "mn": 10**6, "million": 10**6}
SCALES |= {"b": 10**9, "bn": 10**9, "billion": 10**9, "t": 10**12, "trillion": 10**12}
ANY_SCALE = frozenset([1, 10**3, 10**6, 10**9])
# Whole numbers up to this one, without a unit, are not checked: "in 2 of the 5 years".
SMALL = 10

# The model writes some dashes and brackets as other characters. An em dash is never a minus.
SAME_CHARACTERS = str.maketrans(
    dict.fromkeys("\u2010\u2011\u2012\u2013\u2212", "-")
    | {"\u2014": " - ", "\u3010": "[", "\u3011": "]", "*": None, "`": None, "\\": None}
)

NUMBER = re.compile(
    r"""
    (?<![\w/])(?<![A-Za-z]-)(?<!\d[.,])          # not the 4 in "GPT-4", or the 5 in "2.5"
    (?P<minus>-(?=[\d.$(]))?
    (?P<bracket>\(\s*)?
    (?P<currency>(?:US)?\$\s*|USD\s*|[€£¥]\s*)?
    (?P<inner>-|\(\s*)?                          # as in "$ (924)"
    (?P<digits>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?|\.\d+)
    (?P<close>\s*\))?
    (?:
        \s*(?P<percent>%|percent(?:age\ points?)?\b|p?pts?\b|pp\b)
        | [\s-]?(?P<scale>thousand|million|billion|trillion)s?\b
        | \s?(?P<short>bn|mm|mn|[bkmt])\b
        | \s?(?P<other>x|bps|basis\ points?)\b
    )?
    """,
    re.VERBOSE | re.IGNORECASE,
)
MONTH = (
    r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?"
    r"|Sept?(?:ember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\b\.?"
)
# Days, and years written as "2021-25". A year on its own is skipped by is_name.
DATE = re.compile(
    rf"\b{MONTH}\s+\d{{1,2}}\b(?![,.]\d)|\b\d{{1,2}}\s+{MONTH}"
    r"|\b\d{1,4}[-/]\d{1,2}[-/]\d{2,4}\b|(?<![\d,.$])\b(?:19|20)\d\d\s?[-/]\s?\d\d(?:\d\d)?\b(?!%)"
)
# As in "(in millions)", "USD m" and "$ billions", but not "$5 billion".
UNIT = re.compile(
    r"(?:\bin|\$|\bUSD|\()\s*(?:(thousand|million|billion|trillion)s?|(bn|mm|mn|[bkm]))\b",
    re.IGNORECASE,
)
PERCENT_HEADING = re.compile(r"(?<!\d)%|\bpercent", re.IGNORECASE)

CITATION = re.compile(r"\[\s*(P\d+[^\]]*)\]")
CITATIONS = re.compile(rf"{CITATION.pattern}(?:[\s,;]*{CITATION.pattern})*")
CALCULATED = re.compile(r"\bcalculated\b", re.IGNORECASE)
MARK = re.compile(rf"\s*(?:{CITATIONS.pattern}\s*)?\(?\s*calculated\b", re.IGNORECASE)

# What belongs to the figure just before it.
ATTACHED = re.compile(
    rf"(?:\s*{CITATIONS.pattern})?(?:\s*\(?\s*calculated\b\s*\)?)?", re.IGNORECASE
)

# A citation after the full stop still belongs to the sentence before it.
LATE_CITATION = re.compile(rf"([.!?])\s*({CITATIONS.pattern})")
SENTENCE_END = re.compile(r"(?<!\bInc\.)(?<!\bCorp\.)(?<!\bU\.S\.)(?<!\bvs\.)(?<=[.!?])\s+")

DECREASES = r"fell|fall|decreas\w+|declin\w+|drop\w*|down|lower|reduc\w+|shrank|shrunk"
INCREASES = r"rose|risen|increas\w+|grew|grown|growth|higher|up"
LOSSES = r"loss|losses|lost|negative|deficits?|outflows?"
SPENDING = (
    r"spen[dt]\w*|(?:re)?purchas\w+|(?:re)?bought|buybacks?|(?:re)?pa(?:id|yments?)|dividends?"
    r"|expenses?|costs?|charges?|provisions?|taxes|invest(?:ed|ments?)|capex|capital expenditures?"
    r"|outlays?|used"
)
POSITIVE = r"income(?!\s+tax)|profits?|earn\w+|gains?|margins?|sales|revenues?|provided|inflows?"
DIRECTION = re.compile(
    rf"\b(?:(?P<decrease>{DECREASES})|(?P<increase>{INCREASES})|(?P<minus>{LOSSES}|{SPENDING})"
    rf"|{POSITIVE})\b",
    re.IGNORECASE,
)
# The whole name of a row, because "Research and development credit" is not an expense.
EXPENSE_ROW = re.compile(
    r"\W*(?:research and development|costs? of (?:sales|revenues?)|general and administrative"
    r"|(?:selling|sales)(?: and marketing|, general and administrative))(?: expenses?)?\W*",
    re.IGNORECASE,
)
# After "fell to" or "compared with", a figure is the amount itself, and not the change.
LEVEL = re.compile(r"\b(?:to|from|at|with|versus|vs\.|reached|reaching)\s*$", re.IGNORECASE)
# As in "Operating income (loss)", which names the row and says nothing about the figure.
EITHER_SIGN = re.compile(r"\([^()]*\)|(?:/|\bor)\s*loss(?:es)?\b", re.IGNORECASE)
# As in "a $924 million operating loss" and "$83 billion in capital expenditures".
AFTERWARDS = re.compile(
    rf"\s*(?:(?!and\b|or\b|but\b|while\b|versus\b|from\b)[\w-]+\s+){{0,2}}"
    rf"(?:{LOSSES}|{SPENDING}|decrease|decline|drop|reduction)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Figure:
    """A number, and what the text says about it."""

    text: str
    # Without its sign and unit: 924 for "$(924) million".
    value: Decimal
    # None if it is only in brackets inside a sentence, which can mean a minus or an aside.
    is_negative: bool | None
    # Whether words such as "loss" or "spent" say that the amount is negative.
    has_negative_words: bool
    # Whether it is in brackets because its table's row is an expense, such as (34,550) for R&D.
    is_expense: bool
    is_percent: bool
    # What it may be counted in: 1,000,000 for "million". Empty if neither the figure nor its
    # table's heading says so.
    scales: frozenset[int]
    # Only digits: no currency, unit or thousands separator.
    is_plain: bool
    in_table: bool
    # The whole row of its table. Empty in a sentence.
    row: str
    # The passages cited for it. Always empty for a figure in a passage.
    passage_ids: tuple[str, ...]
    is_marked_calculated: bool
    # Whether the mark comes later in the sentence, as in "26.2% of net sales (calculated)".
    is_marked_later: bool

    @property
    def may_be_percent(self) -> bool:
        # Tables often have a percent sign in the first row only.
        return self.is_percent or (self.in_table and self.is_plain)


# A figure of a passage, with what it may be counted in.
type Source = tuple[Figure, frozenset[int]]


@dataclass(frozen=True)
class Span:
    """A sentence, or a table cell with its column heading and the first cell of its row."""

    text: str
    heading: str = ""
    label: str = ""
    row: str = ""

    @property
    def in_table(self) -> bool:
        return bool(self.row)


def normalise(text: str) -> str:
    return text.translate(SAME_CHARACTERS)


def find_figures(text: str) -> list[Figure]:
    return [
        build_figure(span, match)
        for span in read_spans(normalise(text))
        for match in NUMBER.finditer(blank_dates(span.text))
        if not is_name(span.text, match)
    ]


def read_passage(text: str) -> list[Source]:
    """Return the passage's figures, each with what it may be counted in."""
    text = normalise(text)
    # A few tables do not give their unit, so any will do there.
    table_scales = read_scales(text) or ANY_SCALE
    return [
        (figure, figure.scales or (table_scales if figure.in_table else frozenset([1])))
        for figure in find_figures(text)
    ]


def round_like(value: Decimal, example: Decimal) -> Decimal:
    """Round to as many decimals as the example has."""
    return value.quantize(example, ROUND_HALF_UP)


def find_passage_ids(text: str) -> list[str]:
    """Return the passage IDs in square brackets, in order and without repeats."""
    groups = CITATION.findall(normalise(text))
    return list(dict.fromkeys(each for group in groups for each in re.findall(r"P\d+", group)))


def read_scales(text: str) -> frozenset[int]:
    """Return the units that a heading or a table's text gives, such as "in millions"."""
    units = {(word or short).lower() for word, short in UNIT.findall(text)}
    scales = {SCALES[unit] for unit in units}
    # Amounts per share are in dollars, even in a table that is in millions.
    if scales and re.search(r"\bexcept\b|\bper\b.{0,20}\bshare\b", text, re.IGNORECASE):
        scales.add(1)
    return frozenset(scales)


def read_spans(text: str) -> Iterator[Span]:
    headings: list[str] | None = None
    for line in text.splitlines():
        if not line.strip().startswith("|"):
            headings = None
            for sentence in SENTENCE_END.split(LATE_CITATION.sub(r" \2\1", line)):
                yield Span(sentence)
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if headings is None:
            headings = [drop_figures(cell) for cell in cells]
            yield from (Span(cell, row=line) for cell in cells)
        elif any(cell.strip("-: ") for cell in cells):
            for number, cell in enumerate(cells):
                heading = headings[number] if number < len(headings) else ""
                label = drop_figures(cells[0]) if number else ""
                yield Span(cell, heading, label, line)


def drop_figures(text: str) -> str:
    """Remove the figures of a heading or label, whose citations and marks are only their own."""
    kept = ""
    end = 0
    for match in NUMBER.finditer(blank_dates(text)):
        if not is_name(text, match):
            kept += text[end : match.start()]
            end = ATTACHED.match(text, match.end()).end()
    return kept + text[end:]


def blank_dates(text: str) -> str:
    return DATE.sub(lambda match: " " * len(match.group()), text)


def is_name(text: str, match: re.Match[str]) -> bool:
    """Whether the number is a year, or part of a name such as "10-K", "Item 15" or "Windows 11"."""
    if not is_plain(match) or "." in match["digits"]:
        return False
    is_year = re.fullmatch(r"(?:19|20)\d\d", match["digits"])
    before, after = text[: match.start("digits")], text[match.end() :]
    follows_name = re.search(r"\b[A-Z][\w&]*\s$", before) and len(match["digits"]) <= 3
    return bool(is_year or follows_name or re.match(r"-?[A-Za-z]|\([a-z]\)", after))


def is_plain(match: re.Match[str]) -> bool:
    units = (match["currency"], match["percent"], match["scale"], match["short"], match["other"])
    return not any(units) and "," not in match["digits"]


def build_figure(span: Span, match: re.Match[str]) -> Figure:
    before, after = span.text[: match.start()], span.text[match.end() :]
    context = f"{span.heading} {span.label}"
    unit = match["scale"] or match["short"]
    is_amount = bool(match["currency"] or unit)
    is_percent = bool(match["percent"]) or (not is_amount and bool(PERCENT_HEADING.search(context)))
    if unit:
        scales = frozenset([SCALES[unit.lower()]])
    else:
        scales = frozenset([1]) if is_percent else read_scales(context)
    is_negative = read_sign(match, after, starts_span=not before.strip())
    return Figure(
        text=match.group().strip(),
        value=Decimal(match["digits"].replace(",", "")),
        is_negative=is_negative,
        has_negative_words=has_negative_words(f"{context} {before}", after, is_percent),
        is_expense=bool(is_negative and EXPENSE_ROW.fullmatch(span.label)),
        is_percent=is_percent,
        scales=scales,
        is_plain=is_plain(match),
        in_table=span.in_table,
        row=span.row,
        passage_ids=find_citation(span, before, after),
        is_marked_calculated=bool(MARK.match(after) or CALCULATED.search(context)),
        is_marked_later=bool(CALCULATED.search(after)),
    )


def read_sign(match: re.Match[str], after: str, starts_span: bool) -> bool | None:
    is_closed = bool(match["close"]) or after.lstrip().startswith(")")
    if match["minus"] or match["inner"] == "-" or (match["inner"] and is_closed):
        return True
    if not (match["bracket"] and is_closed):
        return False
    # "(5)%" is always negative, and so is a cell with "(924)". In a sentence it may be an aside.
    return True if starts_span or (match["close"] and match["percent"]) else None


def has_negative_words(before: str, after: str, is_percent: bool) -> bool:
    if AFTERWARDS.match(after):
        return True
    is_level = LEVEL.search(before)
    is_negative = False
    # The last word that says something about the direction counts.
    for match in DIRECTION.finditer(EITHER_SIGN.sub(" ", before)):
        if is_level and (match["decrease"] or match["increase"]):
            continue
        # Spending that rose is still spending. Only a percentage is about the increase itself.
        if match["increase"] and not is_percent:
            continue
        is_negative = bool(match["decrease"] or match["minus"])
    return is_negative


def find_citation(span: Span, before: str, after: str) -> tuple[str, ...]:
    """Return the IDs after the figure, or else those before it, or else its table heading's."""
    if following := CITATIONS.search(after):
        return tuple(find_passage_ids(following.group()))
    if earlier := list(CITATIONS.finditer(before)):
        return tuple(find_passage_ids(earlier[-1].group()))
    return tuple(find_passage_ids(span.heading) or find_passage_ids(span.label))
