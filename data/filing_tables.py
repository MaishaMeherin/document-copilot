"""Compact the tables of SEC filings.

Filings lay out tables with merged cells and narrow spacer columns. Docling copies a merged
cell into every column it covers, so one amount can appear three times next to rows of blanks.
Here each cell is written once, "$" and "%" rejoin their numbers, and blank columns and rows go.

Docling also drops row indentation, which is how a filing shows that "Compute" is part of
"Data Center". Each level of indentation becomes a leading "- " on the row label.
"""

import re
from dataclasses import dataclass
from pathlib import Path

from docling_core.transforms.serializer.markdown import (
    MarkdownDocSerializer,
    MarkdownParams,
    MarkdownTableSerializer,
)
from docling_core.types.doc import DoclingDocument, TableCell, TableData, TableItem

# lxml is installed with Docling, which uses it to read the same HTML.
from lxml import html

PREFIX = re.compile(r"[$(]+")
SUFFIX = re.compile(r"[)%]+")
# A number with at least one symbol, because a bare "2023" can be a heading.
AMOUNT = re.compile(r"[$(]+[\d,.]+[)%]*|[\d,.]+[)%]+")

LENGTH = re.compile(r"(-?[\d.]+)(pt|%)?")
# Microsoft indents by a percentage of the table width, which is about 540pt.
POINTS_PER_UNIT = {"pt": 1.0, "%": 5.4, None: 1.0}
# Real indentation steps are at least 6pt; differences below 3pt are layout noise.
MIN_INDENT_STEP = 5.0


@dataclass
class Cell:
    """A non-empty cell, covering rows [row, end_row) and columns [start, end)."""

    text: str
    row: int
    end_row: int
    start: int
    end: int

    def overlaps(self, start: int, end: int) -> bool:
        return self.start < end and start < self.end


class FilingTableSerializer(MarkdownTableSerializer):
    """Writes compact tables, given the HTML tree the document was converted from."""

    def __init__(self, tree: html.HtmlElement):
        self.indents = read_indents(tree)

    def serialize(self, *, item, doc_serializer, doc, **kwargs):
        result = super().serialize(item=item, doc_serializer=doc_serializer, doc=doc, **kwargs)
        rows = self.compact_rows(item, result.text)
        if rows:
            separator = ["-"] * len(rows[0])
            rows.insert(1, separator)
        result.text = "\n".join("| " + " | ".join(row) + " |" for row in rows)
        return result

    def compact_rows(self, item: TableItem, markdown: str) -> list[list[str]]:
        """Return the table's compact rows, given the Markdown that Docling writes for it."""
        lines = markdown.split("\n")
        # Docling escapes pipes inside cells, so splitting on them is safe. Line 1 is the separator.
        rendered = [line[1:-1].split("|") for line in lines[:1] + lines[2:]]
        indents = self.indents[int(item.self_ref.rsplit("/", 1)[1])]
        if not len(rendered) == item.data.num_rows == len(indents):
            raise ValueError(f"{item.self_ref}: rows do not line up with the source HTML")

        cells = [
            Cell(
                text=" ".join(
                    rendered[cell.start_row_offset_idx][cell.start_col_offset_idx].split()
                ),
                row=cell.start_row_offset_idx,
                end_row=cell.end_row_offset_idx,
                start=cell.start_col_offset_idx,
                end=cell.end_col_offset_idx,
            )
            for cell in item.data.table_cells
        ]
        return compact_table([cell for cell in cells if cell.text], indents)


def compact_tables(document: DoclingDocument, tree: html.HtmlElement) -> None:
    """Replace every table in the document with its compact version."""
    tables = FilingTableSerializer(tree)
    # Escaping is for writing Markdown files; here it would turn "&" into "&amp;" for good.
    params = MarkdownParams(escape_html=False, escape_underscores=False)
    writer = MarkdownDocSerializer(doc=document, params=params)
    nested_items = []
    for item in document.tables:
        markdown = MarkdownTableSerializer().serialize(
            item=item, doc_serializer=writer, doc=document
        )
        rows = tables.compact_rows(item, markdown.text)
        item.data = TableData(
            num_rows=len(rows),
            num_cols=len(rows[0]) if rows else 0,
            table_cells=[
                TableCell(
                    # Docling escapes pipes again whenever it writes the table.
                    text=text.replace("&#124;", "|"),
                    start_row_offset_idx=r,
                    end_row_offset_idx=r + 1,
                    start_col_offset_idx=c,
                    end_col_offset_idx=c + 1,
                )
                for r, row in enumerate(rows)
                for c, text in enumerate(row)
            ],
        )
        # The cells now hold their own text, so the items they used to point to are left over.
        nested_items += [child.resolve(document) for child in item.children]
    if nested_items:
        document.delete_items(node_items=nested_items)


def compact_table(cells: list[Cell], indents: list[float]) -> list[list[str]]:
    if not cells:
        return []
    add_indentation(cells, indents)

    rows: list[list[Cell]] = [[] for _ in indents]
    for cell in sorted(cells, key=lambda cell: cell.start):
        rows[cell.row].append(cell)
    rows = [join_symbols(row) for row in rows]

    columns = find_columns(rows)
    grid: list[list[Cell | None]] = [[None] * len(columns) for _ in rows]
    for cell in (cell for row in rows for cell in row):
        covered = [i for i, column in enumerate(columns) if cell.overlaps(*column)]
        if not is_group_heading(cell, covered, rows, len(columns)):
            covered = covered[:1]
        for r in range(cell.row, cell.end_row):
            for c in covered:
                if grid[r][c] is not None:
                    raise ValueError(f"{cell.text!r} and {grid[r][c].text!r} share a table column")
                grid[r][c] = cell

    return [[cell.text if cell else "" for cell in row] for row in drop_redundant_rows(grid)]


def add_indentation(cells: list[Cell], indents: list[float]) -> None:
    labels = [cell for cell in cells if cell.start == 0]
    steps: list[float] = []
    for indent in sorted({indents[cell.row] for cell in labels}):
        if not steps or indent - steps[-1] >= MIN_INDENT_STEP:
            steps.append(indent)
    for cell in labels:
        level = sum(step <= indents[cell.row] for step in steps) - 1
        cell.text = "- " * level + cell.text


def join_symbols(row: list[Cell]) -> list[Cell]:
    """Rejoin "$", ")" and "%" with their number, which filings put in separate cells."""
    joined: list[Cell] = []
    for cell in row:
        previous = joined[-1] if joined else None
        gap = cell.start - previous.end if previous else None
        # Microsoft sometimes leaves a spacer column between "$" and its number.
        if previous and (
            (gap <= 1 and PREFIX.fullmatch(previous.text))
            or (gap == 0 and SUFFIX.fullmatch(cell.text))
        ):
            previous.text += cell.text
            previous.end = cell.end
        else:
            joined.append(cell)
    return joined


def find_columns(rows: list[list[Cell]]) -> list[tuple[int, int]]:
    """Group the source columns into the columns a reader sees.

    A cell that sits above or below two cells of another row spans several columns, so it says
    nothing about where one column ends. The others do: those that overlap share a column.
    """
    ranges = sorted(
        {
            (cell.start, cell.end)
            for row in rows
            for cell in row
            if all(sum(c.overlaps(cell.start, cell.end) for c in other) < 2 for other in rows)
        }
    )
    columns: list[tuple[int, int]] = []
    for start, end in ranges:
        if columns and start < columns[-1][1]:
            columns[-1] = (columns[-1][0], max(end, columns[-1][1]))
        else:
            columns.append((start, end))
    return columns


def is_group_heading(
    cell: Cell, covered: list[int], rows: list[list[Cell]], column_count: int
) -> bool:
    """Tell whether a cell heads some of the columns below it, such as "2023" over two of four.

    Such a heading is repeated over each of its columns, or they could not be told apart. One
    that covers every value column, such as "Years ended", is written once.
    """
    covers_all_values = covered[0] <= 1 and covered[-1] == column_count - 1
    if len(covered) < 2 or covers_all_values or cell.start == 0:
        return False
    # An amount covers two columns when its ")" or "%" is in the column for footnotes.
    if AMOUNT.fullmatch(cell.text):
        return False

    def is_split_by(row: list[Cell]) -> bool:
        return sum(c.overlaps(cell.start, cell.end) for c in row) > 1

    # A label and one wide cell below rows of values is a description, such as an exhibit's name.
    row = rows[cell.row]
    if len(row) == 2 and row[0].start == 0 and any(is_split_by(r) for r in rows[: cell.row]):
        return False
    return is_split_by(next((row for row in rows[cell.end_row :] if row), []))


def drop_redundant_rows(grid: list[list[Cell | None]]) -> list[list[Cell | None]]:
    """Drop blank rows, and rows whose cells all continue in the row above or below."""
    contents = [{id(cell) for cell in row if cell} for row in grid]
    kept: list[int] = []
    for r, content in enumerate(contents):
        continues_below = r + 1 < len(grid) and content <= contents[r + 1]
        repeats_above = bool(kept) and content <= contents[kept[-1]]
        if content and not continues_below and not repeats_above:
            kept.append(r)
    return [grid[r] for r in kept]


def read_html(source: Path) -> html.HtmlElement:
    parser = html.HTMLParser(encoding="utf-8", huge_tree=True)
    return html.fromstring(source.read_bytes(), parser=parser)


def read_indents(tree: html.HtmlElement) -> list[list[float]]:
    """Return the indentation in points of each row's first cell, for every table."""
    return [[first_cell_indent(row) for row in table.iter("tr")] for table in tree.iter("table")]


def first_cell_indent(row) -> float:
    element = next((cell for cell in row if cell.tag in ("td", "th")), None)
    padding = text_indent = 0.0
    # The indentation can be split over the cell and the elements that wrap its text.
    while element is not None:
        for declaration in (element.get("style") or "").split(";"):
            name, _, value = (part.strip() for part in declaration.partition(":"))
            if name in ("padding", "margin"):
                sides = value.split()
                padding += to_points(sides[{1: 0, 4: 3}.get(len(sides), 1)])
            elif name in ("padding-left", "margin-left"):
                padding += to_points(value)
            elif name == "text-indent":
                text_indent = to_points(value)
        if (element.text or "").strip():
            break
        element = next(
            (e for e in element if isinstance(e.tag, str) and e.text_content().strip()), None
        )
    return padding + text_indent


def to_points(value: str) -> float:
    match = LENGTH.fullmatch(value)
    return float(match[1]) * POINTS_PER_UNIT[match[2]] if match else 0.0
