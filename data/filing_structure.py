"""Find the pages and headings of an SEC filing in its HTML, and carry them through Docling.

Filings have page breaks and headings, but only as styling, which Docling ignores. So before the
conversion `mark_structure` turns headings into <h1> to <h6>, which Docling understands, and marks
page starts and running headers with characters that never occur in a filing. After the
conversion `apply_marks` turns those marks into page numbers and page furniture.
"""

import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field

from docling_core.types.doc import (
    BoundingBox,
    ContentLayer,
    DocItemLabel,
    DoclingDocument,
    ProvenanceItem,
    Size,
)
from lxml import html

# Unicode private-use characters, followed by the printed page number or the furniture's text.
# Docling uses U+E000 itself, for line breaks.
PAGE_MARK = "\ue010"
HEADER_MARK = "\ue011"
FOOTER_MARK = "\ue012"

PAGE_BREAK = re.compile(r"break-(after|before)\s*:\s*(always|page)")
# "7" or "7.", and "Apple Inc. | 2025 Form 10-K | 7".
PAGE_NUMBER = re.compile(r"(?:.*\| )?(\d{1,3})\.?")
# A line that opens at least this many pages, ignoring its numbers, is a running header.
MIN_HEADER_PAGES = 5

PART = re.compile(r"part (i|ii|iii|iv)", re.IGNORECASE)
ITEM = re.compile(r"item (\d{1,2}[abc]?)\. ?(.*)", re.IGNORECASE)
NOTE = re.compile(r"note \d{1,2}\b.*", re.IGNORECASE)
# These follow the last Item but are not part of it.
CLOSING_SECTIONS = {"signatures", "power of attorney", "exhibit index"}
LONGEST_ITALIC_HEADING = 100

BLOCK_TAGS = {"div", "p", "table", "ul", "ol", "li", "hr"}


@dataclass
class Style:
    """How all of a block's text looks. Mixed text counts as plain."""

    bold: bool
    italic: bool
    underlined: bool
    centered: bool
    size: float


@dataclass
class Block:
    element: html.HtmlElement
    text: str
    style: Style


@dataclass
class Page:
    """A page's blocks, and the element it starts at. The cover has no printed number."""

    start: html.HtmlElement | None
    blocks: list[Block] = field(default_factory=list)
    number: int | None = None


def mark_structure(tree: html.HtmlElement) -> list[int]:
    """Mark the pages and headings in the tree, and return the printed page numbers."""
    pages = split_pages(tree)
    body_size = find_body_size(pages)
    running_headers = find_running_headers(pages)
    contents_page = find_contents_page(pages)

    for i, page in enumerate(pages):
        blocks = page.blocks
        if page.number is not None:
            replace(blocks[-1].element, "p", FOOTER_MARK + blocks[-1].text)
            blocks = blocks[:-1]
        while blocks and header_key(blocks[0]) in running_headers:
            replace(blocks[0].element, "p", HEADER_MARK + blocks[0].text)
            blocks = blocks[1:]
        # The cover and the contents page are full of bold text that heads nothing.
        if i > contents_page:
            for block in blocks:
                level = heading_level(block, body_size)
                if level:
                    replace(block.element, f"h{level}", clean_heading(block.text))
        if page.start is not None:
            replace(page.start, "p", f"{PAGE_MARK}{page.number or ''}")

    check_items(tree, pages[contents_page])
    return check_pages(pages)


def split_pages(tree: html.HtmlElement) -> list[Page]:
    pages = [Page(start=None)]
    for element in walk_blocks(tree.find("body")):
        if element.tag == "hr":
            if PAGE_BREAK.search(element.get("style") or ""):
                pages.append(Page(start=element))
        elif text := clean_text(element):
            pages[-1].blocks.append(Block(element, text, read_style(element)))

    for page in pages:
        if page.blocks and (match := PAGE_NUMBER.fullmatch(page.blocks[-1].text)):
            page.number = int(match[1])
    return pages


def walk_blocks(element: html.HtmlElement) -> Iterator[html.HtmlElement]:
    """Yield tables, rules and the innermost blocks of text, in reading order."""
    for child in list(element):
        if not isinstance(child.tag, str) or is_hidden(child):
            continue
        if child.tag in ("table", "hr"):
            yield child
        elif any(e.tag in BLOCK_TAGS for e in child.iterdescendants()):
            yield from walk_blocks(child)
        elif child.tag in BLOCK_TAGS:
            yield child


def is_hidden(element: html.HtmlElement) -> bool:
    return "display:none" in (element.get("style") or "").replace(" ", "")


def clean_text(element: html.HtmlElement) -> str:
    return " ".join(element.text_content().split())


def read_style(element: html.HtmlElement) -> Style:
    looks = [style for text, style in walk_text(element, {}) if text.strip()]
    return Style(
        bold=all(s.get("font-weight") in ("bold", "700") for s in looks),
        italic=all(s.get("font-style") == "italic" for s in looks),
        underlined=all("underline" in s.get("text-decoration", "") for s in looks),
        centered=all(s.get("text-align") == "center" for s in looks),
        size=max((points(s.get("font-size", "")) for s in looks), default=0.0),
    )


def walk_text(element: html.HtmlElement, inherited: dict) -> Iterator[tuple[str, dict]]:
    declarations = (part.partition(":") for part in (element.get("style") or "").split(";"))
    style = inherited | {name.strip(): value.strip() for name, _, value in declarations}
    yield element.text or "", style
    for child in element:
        if isinstance(child.tag, str):
            yield from walk_text(child, style)
        yield child.tail or "", style


def points(size: str) -> float:
    return float(size.removesuffix("pt")) if size.endswith("pt") else 0.0


def find_body_size(pages: list[Page]) -> float:
    sizes: Counter[float] = Counter()
    for block in (block for page in pages for block in page.blocks):
        if block.element.tag != "table":
            sizes[block.style.size] += len(block.text)
    return sizes.most_common(1)[0][0]


def header_key(block: Block) -> tuple:
    """Identify a header whatever its numbers, so "Item 7" and "Item 9, 9A" count as one.

    The style tells a running "PART II" apart from the real heading.
    """
    style = block.style
    text = re.sub(r"\b(\d+[A-C]?|[IVX]+)\b(, (\d+[A-C]?|[IVX]+)\b)*", "#", block.text)
    return text, style.bold, style.underlined, style.size


def find_running_headers(pages: list[Page]) -> set[tuple]:
    counts = Counter(
        key for page in pages for key in {header_key(block) for block in page.blocks[:4]}
    )
    return {
        key
        for key, count in counts.items()
        if count >= MIN_HEADER_PAGES and any(c.isalpha() for c in key[0])
    }


def find_contents_page(pages: list[Page]) -> int:
    """Return the index of the page that lists the most Items."""

    def count_items(page: Page) -> int:
        return len(set(re.findall(r"item\s*\d{1,2}[abc]?", page_text(page), re.IGNORECASE)))

    return max(range(len(pages)), key=lambda i: count_items(pages[i]))


def page_text(page: Page) -> str:
    parts = []
    for block in page.blocks:
        cells = list(block.element.iter("td")) or [block.element]
        parts += [clean_text(cell) for cell in cells]
    return " ".join(parts)


def heading_level(block: Block, body_size: float) -> int | None:
    """Return 1 for a Part, 2 for an Item, 3 to 6 for headings within it, None for other text."""
    style, text = block.style, clean_heading(block.text)
    if style.bold and PART.fullmatch(text):
        return 1
    if style.bold and ITEM.fullmatch(text):
        # Amazon lays out its Item titles as tables with one row of text.
        return 2 if sum(bool(clean_text(row)) for row in block.element.iter("tr")) < 2 else None
    if style.bold and text.lower() in CLOSING_SECTIONS:
        return 2

    is_text = block.element.tag != "table" and any(c.isalpha() for c in text)
    in_brackets = text.startswith("(") and text.endswith(")")
    if not is_text or in_brackets or style.size < body_size:
        return None
    if style.bold and not style.italic:
        is_major = style.centered or style.size > body_size or NOTE.fullmatch(text)
        return 3 if is_major else 4
    if style.underlined and style.centered and not style.italic:
        return 3
    if style.bold:
        return 5
    if style.italic and len(text) <= LONGEST_ITALIC_HEADING and not text.endswith("."):
        return 6
    return None


def clean_heading(text: str) -> str:
    """Drop any bullet, and write "Item 1.Business" as "Item 1. Business"."""
    text = text.lstrip("• ")
    match = ITEM.fullmatch(text)
    return f"{text[:4]} {match[1]}. {match[2]}".strip() if match else text


def replace(element: html.HtmlElement, tag: str, text: str) -> None:
    new = html.Element(tag)
    new.text = text
    new.tail = element.tail
    element.getparent().replace(element, new)


def check_pages(pages: list[Page]) -> list[int]:
    numbers = [page.number for page in pages if page.number is not None]
    if not numbers or numbers != list(range(numbers[0], numbers[0] + len(numbers))):
        raise ValueError(f"The printed page numbers have gaps: {numbers}")
    return numbers


def check_items(tree: html.HtmlElement, contents_page: Page) -> None:
    """Make sure that each Item on the contents page was found once, in the same order."""
    listed = re.findall(r"item\s*(\d{1,2}[abc]?)\b", page_text(contents_page), re.IGNORECASE)
    found = [match[1] for h in tree.iter("h2") if (match := ITEM.fullmatch(h.text))]
    if [item.upper() for item in listed] != [item.upper() for item in found]:
        raise ValueError(f"The contents page lists Items {listed}, but found {found}")


def apply_marks(document: DoclingDocument, page_numbers: list[int]) -> None:
    """Give each item its printed page number, and move page furniture out of the text."""
    page_number: int | None = None
    marks = []
    for item, _ in document.iterate_items():
        text = getattr(item, "text", "")
        if text.startswith(PAGE_MARK):
            page_number = int(text[1:]) if text[1:] else None
            marks.append(item)
            if page_number is not None:
                document.add_page(page_no=page_number, size=Size())
            continue
        if text.startswith((HEADER_MARK, FOOTER_MARK)):
            is_header = text.startswith(HEADER_MARK)
            item.label = DocItemLabel.PAGE_HEADER if is_header else DocItemLabel.PAGE_FOOTER
            item.content_layer = ContentLayer.FURNITURE
            item.text = item.orig = text[1:]
        if page_number is not None:
            # HTML has no positions on the page, but Docling requires a box.
            box = BoundingBox(l=0, t=0, r=0, b=0)
            item.prov = [ProvenanceItem(page_no=page_number, bbox=box, charspan=(0, len(text)))]
    if list(document.pages) != page_numbers:
        raise ValueError(f"Expected pages {page_numbers}, but found {list(document.pages)}")
    document.delete_items(node_items=marks)
