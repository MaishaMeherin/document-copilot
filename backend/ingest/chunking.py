"""Split a parsed filing into passages that are small enough to embed, search and cite.

Docling's HybridChunker finds the passages and splits long paragraphs. The rest is here: preparing
and splitting the tables, skipping parts that would only add noise, and merging short neighbours
without crossing a page.
"""

import re
from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, replace

from docling_core.transforms.chunker.hierarchical_chunker import (
    ChunkingDocSerializer,
    ChunkingSerializerProvider,
)
from docling_core.transforms.chunker.hybrid_chunker import HybridChunker
from docling_core.transforms.chunker.tokenizer.base import BaseTokenizer
from docling_core.transforms.serializer.common import create_ser_result
from docling_core.transforms.serializer.markdown import MarkdownParams, MarkdownTableSerializer
from docling_core.types.doc import (
    DocItem,
    DoclingDocument,
    SectionHeaderItem,
    TableItem,
    TextItem,
    TitleItem,
)

# The embedding model adds a start and an end token, which the tokenizer does not count.
SPECIAL_TOKENS = 2

LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
ITEM = re.compile(r"item (\d{1,2}[abc]?)\.", re.IGNORECASE)
# data/filing_tables.py writes each level of indentation as "- ".
INDENTS = re.compile(r"(?:- )*")
AMOUNT = re.compile(r"[$(<\s]*[\d.,]*\d[\d.,]*[)%\s]*")
YEAR = re.compile(r"(19|20)\d\d")
# Such as "(In millions, except per-share amounts)".
UNITS = re.compile(r"\([^()]*\bin (?:thousands|millions|billions)\b[^()]*\)", re.IGNORECASE)
MAX_HEADER_ROWS = 4

# Shorter tables that mention Items are not the contents page.
MIN_CONTENTS_ROWS = 10
CONTENTS_TITLES = {"table of contents", "index"}
EXHIBIT_HEADER = re.compile(
    r"exhibit\s+(number|no\.|description)|incorporated\s+by\s+reference", re.IGNORECASE
)
EXHIBIT_TITLE = "exhibit index"
CLOSING_SECTIONS = {"signatures", "power of attorney"}


@dataclass(frozen=True)
class Chunk:
    # Only the filing's own words, because this is what a citation shows.
    content: str
    headings: tuple[str, ...]
    page: int | None
    # Which of the document's paragraphs and tables it comes from.
    sources: tuple[str, ...]
    # What is embedded: the company, year and headings, then the content.
    embedded_text: str
    token_count: int

    @property
    def section(self) -> str | None:
        return " > ".join(self.headings) or None

    @property
    def item(self) -> str | None:
        """The Item the chunk is in, such as "7" or "1A"."""
        matches = (ITEM.match(heading) for heading in self.headings)
        return next((match[1].upper() for match in matches if match), None)


@dataclass(frozen=True)
class ChunkedFiling:
    chunks: list[Chunk]
    # The skipped paragraphs and tables, with the reason for each.
    skipped: dict[str, str]
    split_tables: int
    split_paragraphs: int


@dataclass
class TableSection:
    """A subheading in a table, and how far the first row below it is indented."""

    index: int
    level: int
    row_level: int | None = None


class PassageTableSerializer(MarkdownTableSerializer):
    """Writes Markdown tables, except for one-row tables, which are bullets and footnotes."""

    def serialize(self, *, item, doc_serializer, doc, **kwargs):
        if item.data.num_rows == 1:
            return create_ser_result(text=write_one_row_table(item), span_source=item)
        return super().serialize(item=item, doc_serializer=doc_serializer, doc=doc, **kwargs)


class FilingSerializerProvider(ChunkingSerializerProvider):
    def get_serializer(self, doc: DoclingDocument) -> ChunkingDocSerializer:
        return ChunkingDocSerializer(
            doc=doc,
            # Docling's default rewrites tables as "row, column = value" sentences.
            table_serializer=PassageTableSerializer(),
            params=MarkdownParams(
                compact_tables=True,
                image_placeholder="",
                escape_underscores=False,
                escape_html=False,
            ),
        )


class FilingChunker(HybridChunker):
    """Splits long tables between rows, repeating the header and any subheadings on each part."""

    def segment(self, doc_chunk, available_length, doc_serializer):
        (item,) = doc_chunk.meta.doc_items
        if not isinstance(item, TableItem) or item.data.num_rows == 1:
            return super().segment(doc_chunk, available_length, doc_serializer)

        header_row, separator, *rows = doc_chunk.text.split("\n")
        header = [header_row, separator]
        subheadings = find_subheadings(read_rows(item)[-len(rows) :])
        parts = [header]
        for index, row in enumerate(rows):
            longer = "\n".join([*parts[-1], row])
            if index > 0 and self.tokenizer.count_tokens(longer) > available_length:
                parts.append([*header, *(rows[i] for i in subheadings[index])])
            parts[-1] = [*parts[-1], row]
        return ["\n".join(part) for part in parts]


def chunk_filing(
    document: DoclingDocument, context: str, tokenizer: BaseTokenizer
) -> ChunkedFiling:
    """Split a filing into chunks, and raise an error if one is too long or text is missing.

    `context` is the line put in front of each chunk before embedding it. The tokenizer's limit
    must leave room for SPECIAL_TOKENS. The document's tables are changed in place.
    """
    prepare_tables(document)
    skipped = find_skipped(document)
    pieces = split(document, skipped, context, tokenizer)
    chunks = merge_neighbours(pieces, tokenizer)

    limit = tokenizer.get_max_tokens() + SPECIAL_TOKENS
    for index, chunk in enumerate(chunks):
        if chunk.token_count > limit:
            raise ValueError(f"Chunk {index} has {chunk.token_count} tokens; the limit is {limit}")
    check_nothing_is_lost(document, skipped, chunks)

    pieces_per_source = Counter(source for piece in pieces for source in piece.sources)
    tables = {table.self_ref for table in document.tables}
    split_sources = {source for source, count in pieces_per_source.items() if count > 1}
    return ChunkedFiling(
        chunks=chunks,
        skipped=skipped,
        split_tables=len(split_sources & tables),
        split_paragraphs=len(split_sources - tables),
    )


def prepare_tables(document: DoclingDocument) -> None:
    """Drop link addresses, and complete the header rows, which Docling repeats on split tables."""
    units = None
    for item in read_items(document):
        if isinstance(item, TableItem):
            for cell in item.data.table_cells:
                cell.text = LINK.sub(r"\1", cell.text)
            mark_header(item, units)
        elif not isinstance(item, TitleItem | SectionHeaderItem):
            units = next(reversed(UNITS.findall(item.text)), None)


def mark_header(table: TableItem, units: str | None) -> None:
    """Mark the header rows, and add the units given in the paragraph above the table.

    That paragraph can end up in another chunk, and amounts without units mislead. Microsoft
    prints them in the table's first cell, so they go there for the other companies too.
    """
    rows = read_rows(table)
    header_rows = count_header_rows(rows)
    header, body = rows[:header_rows], rows[header_rows:]
    # Percentages have no other units, and a table without a body is a bullet or footnote.
    has_amounts = any(is_amount(text) and "%" not in text for row in body for text in row)
    if units and has_amounts and not any(UNITS.search(text) for row in header for text in row):
        if not header:
            table.data.insert_row(0, [""] * table.data.num_cols)
            header_rows = 1
        first_cell = table.data.grid[0][0]
        first_cell.text = f"{first_cell.text} {units}".strip()
    for cell in table.data.table_cells:
        cell.column_header = cell.start_row_offset_idx < header_rows


def read_rows(table: TableItem) -> list[list[str]]:
    return [[cell.text for cell in row] for row in table.data.grid]


def count_header_rows(rows: list[list[str]]) -> int:
    """Count the rows above the first one with an amount, or above the first subheading.

    A table that starts with an amount has none. Docling then still uses its first row.
    """
    above_has_values = False
    for index, (label, *values) in enumerate(rows):
        starts_body = any(is_amount(value) for value in (label, *values))
        is_subheading = above_has_values and label and not any(values)
        if starts_body or is_subheading:
            return index if index <= MAX_HEADER_ROWS else 1
        above_has_values = above_has_values or any(values)
    return 1


def find_subheadings(rows: list[list[str]]) -> list[list[int]]:
    """Return the indexes of the subheadings that each row is under, outermost first.

    A subheading is a row with only a label. It covers rows indented as far as the first one below
    it, up to and including their total, which is indented further. A wrong subheading misleads
    more than a missing one, so anything after that total is under none.
    """
    sections: list[TableSection] = []
    subheadings = []
    for index, (label, *values) in enumerate(rows):
        level = len(INDENTS.match(label)[0]) // 2
        is_subheading = bool(label) and not any(values)
        while label and sections and has_ended(sections[-1], level, is_subheading):
            sections.pop()
        subheadings.append([section.index for section in sections])
        if label and sections:
            parent = sections[-1]
            if parent.row_level is None:
                parent.row_level = level
            elif level > parent.row_level and not is_subheading:
                sections.pop()
        if is_subheading:
            sections.append(TableSection(index, level))
    return subheadings


def has_ended(section: TableSection, level: int, is_subheading: bool) -> bool:
    first_level = section.level if section.row_level is None else section.row_level
    return level < first_level or (is_subheading and level <= section.level)


def is_amount(text: str) -> bool:
    # Bare years are column headings.
    return bool(AMOUNT.fullmatch(text)) and not YEAR.fullmatch(text)


def write_one_row_table(table: TableItem) -> str:
    return " ".join(cell.text for cell in table.data.table_cells if cell.text)


def find_skipped(document: DoclingDocument) -> dict[str, str]:
    """Find the paragraphs and tables to leave out, and the reason for each."""
    items = list(read_items(document))
    skipped = find_contents_page(items)
    part = section = ""
    in_exhibits = False
    for item, following in zip(items, [*items[1:], None], strict=True):
        if isinstance(item, TitleItem):
            part, section, in_exhibits = item.text.upper(), "", False
        elif isinstance(item, SectionHeaderItem):
            if item.level == 1:
                section, in_exhibits = item.text.lower(), False
        elif isinstance(item, TextItem) and not any(c.isalnum() for c in item.text):
            skipped[item.self_ref] = "separator lines"
        elif is_repeated_units(item, following):
            skipped[item.self_ref] = "units also in the table"
        else:
            # NVIDIA's financial statements are also in Part IV, above its exhibits.
            if part == "PART IV" and starts_exhibits(item):
                in_exhibits = True
            if section in CLOSING_SECTIONS:
                skipped[item.self_ref] = "signatures"
            elif in_exhibits:
                skipped[item.self_ref] = "exhibit index"
    return skipped


def read_items(document: DoclingDocument) -> Iterator[DocItem]:
    """Yield headings, paragraphs and tables with text, in reading order."""
    for item, _ in document.iterate_items():
        if isinstance(item, TableItem) and item.data.num_rows or getattr(item, "text", ""):
            yield item


def find_contents_page(items: list[DocItem]) -> dict[str, str]:
    front = []
    for item in items:
        if isinstance(item, TitleItem | SectionHeaderItem):
            break
        front.append(item)
    table = next((item for item in front if is_contents_table(item)), None)
    if table is None:
        return {}
    page = get_page(table)
    return {
        item.self_ref: "contents page"
        for item in front
        # Apple's contents page has no number, like the cover.
        if item is table
        or (page is not None and get_page(item) == page)
        or (isinstance(item, TextItem) and item.text.lower() in CONTENTS_TITLES)
    }


def is_contents_table(item: DocItem) -> bool:
    return (
        isinstance(item, TableItem)
        and item.data.num_rows > MIN_CONTENTS_ROWS
        and any(ITEM.match(cell.text) for cell in item.data.table_cells)
    )


def is_repeated_units(item: DocItem, following: DocItem | None) -> bool:
    """Tell whether a line only has units that mark_header copied to the table below it."""
    return (
        isinstance(item, TextItem)
        and isinstance(following, TableItem)
        and bool(UNITS.fullmatch(item.text))
        and item.text in following.data.grid[0][0].text
    )


def starts_exhibits(item: DocItem) -> bool:
    if isinstance(item, TableItem):
        return any(EXHIBIT_HEADER.search(cell) for row in read_rows(item)[:3] for cell in row)
    return item.text.lower() == EXHIBIT_TITLE


def get_page(item: DocItem) -> int | None:
    return item.prov[0].page_no if item.prov else None


def split(
    document: DoclingDocument, skipped: dict[str, str], context: str, tokenizer: BaseTokenizer
) -> list[Chunk]:
    """Make a chunk of each paragraph and table, or several if it is over the limit."""
    room = tokenizer.get_max_tokens() - tokenizer.count_tokens(context)
    chunker = FilingChunker(
        tokenizer=tokenizer.model_copy(update={"max_tokens": room}),
        serializer_provider=FilingSerializerProvider(),
        # Docling merges across pages, so merge_neighbours does this instead.
        merge_peers=False,
    )
    pieces = []
    for piece in chunker.chunk(document):
        # Filings have no lists or other groups, so every piece comes from one item.
        (item,) = piece.meta.doc_items
        if item.self_ref in skipped:
            continue
        embedded_text = f"{context}\n{chunker.contextualize(piece)}"
        pieces.append(
            Chunk(
                content=piece.text,
                headings=tuple(piece.meta.headings or ()),
                page=get_page(item),
                sources=(item.self_ref,),
                embedded_text=embedded_text,
                token_count=tokenizer.count_tokens(embedded_text) + SPECIAL_TOKENS,
            )
        )
    return pieces


def merge_neighbours(pieces: list[Chunk], tokenizer: BaseTokenizer) -> list[Chunk]:
    """Join neighbours with the same headings and page for as long as they fit the limit."""
    limit = tokenizer.get_max_tokens() + SPECIAL_TOKENS
    chunks: list[Chunk] = []
    for piece in pieces:
        previous = chunks[-1] if chunks else None
        if previous and (previous.headings, previous.page) == (piece.headings, piece.page):
            # Without the blank line, Markdown reads text below a table as another row.
            embedded_text = f"{previous.embedded_text}\n\n{piece.content}"
            token_count = tokenizer.count_tokens(embedded_text) + SPECIAL_TOKENS
            if token_count <= limit:
                chunks[-1] = replace(
                    previous,
                    content=f"{previous.content}\n\n{piece.content}",
                    sources=previous.sources + piece.sources,
                    embedded_text=embedded_text,
                    token_count=token_count,
                )
                continue
        chunks.append(piece)
    return chunks


def check_nothing_is_lost(
    document: DoclingDocument, skipped: dict[str, str], chunks: list[Chunk]
) -> None:
    """Make sure that each paragraph and table row is in a chunk, apart from the skipped ones."""
    contents: defaultdict[str, str] = defaultdict(str)
    for chunk in chunks:
        for source in chunk.sources:
            contents[source] += squeeze(chunk.content)

    for item in read_items(document):
        if isinstance(item, TitleItem | SectionHeaderItem) or item.self_ref in skipped:
            continue
        for text, count in Counter(read_passages(item)).items():
            if contents[item.self_ref].count(text) < count:
                raise ValueError(f"{item.self_ref} is missing from the chunks: {text[:200]}")


def read_passages(item: DocItem) -> list[str]:
    """Return the item's paragraph, or its table rows, without spaces."""
    if isinstance(item, TextItem):
        return [squeeze(item.text)]
    if item.data.num_rows == 1:
        return [squeeze(write_one_row_table(item))]
    # Docling escapes pipes, and joins the header rows into one.
    rows = [[squeeze(text.replace("|", "&#124;")) for text in row] for row in read_rows(item)]
    header_rows = max(count_header_rows(read_rows(item)), 1)
    headers = {text for row in rows[:header_rows] for text in row if text}
    return [*headers, *(f"|{'|'.join(row)}|" for row in rows[header_rows:])]


def squeeze(text: str) -> str:
    return "".join(text.split())
