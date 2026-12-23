"""The made-up pages here copy how the five companies style their filings."""

from pathlib import Path

import pytest
from docling_core.types.doc import ContentLayer
from filing_structure import FOOTER_MARK, HEADER_MARK, PAGE_MARK, mark_structure
from lxml import html
from parse_filings import parse_filing

PAGE_BREAK = '<hr style="page-break-after:always">'
BOLD = "font-weight:700"
ITALIC = "font-style:italic"
UNDERLINED = "text-decoration:underline"


def line(text: str, *styles: str, align: str = "justify", size: int = 10) -> str:
    style = ";".join([f"font-size:{size}pt", *styles])
    return f'<div style="text-align:{align}"><span style="{style}">{text}</span></div>'


def table(*rows: list[str], style: str = "") -> str:
    def cells(row: list[str]) -> str:
        return "".join(
            f'<td><span style="font-size:10pt;{style}">{text}</span></td>' for text in row
        )

    return "<table>" + "".join(f"<tr>{cells(row)}</tr>" for row in rows) + "</table>"


def item(number: str, title: str = "Title") -> str:
    return line(f"Item {number}.&#160;&#160;{title}", BOLD)


def filing(*pages: list[str], items: tuple[str, ...] = ("1",)) -> str:
    """Put a cover and a contents page, both without a page number, before the given pages."""
    cover = [line("FORM 10-K", BOLD, align="center"), line("Annual report")]
    contents = [
        line("TABLE OF CONTENTS", BOLD),
        table(*([f"Item {number}.", "Title", "1"] for number in items)),
    ]
    body = PAGE_BREAK.join("".join(blocks) for blocks in [cover, contents, *pages])
    return f"<html><body>{body}</body></html>"


def headings(tree: html.HtmlElement) -> list[tuple[str, str]]:
    return [(h.tag, h.text) for h in tree.iter("h1", "h2", "h3", "h4", "h5", "h6")]


def marked(tree: html.HtmlElement, mark: str) -> list[str]:
    return [p.text[1:] for p in tree.iter("p") if p.text.startswith(mark)]


@pytest.mark.parametrize("footer", ["{}", "{}.&#160;", "Apple Inc. | 2025 Form 10-K | {}"])
def test_reads_each_companys_page_numbers(footer: str) -> None:
    pages = [
        [item("1"), line("Our business."), line(footer.format(3), align="center")],
        [line("More on our business."), line(footer.format(4), align="center")],
    ]
    tree = html.fromstring(filing(*pages))
    assert mark_structure(tree) == [3, 4]
    assert len(marked(tree, FOOTER_MARK)) == 2


@pytest.mark.parametrize(
    "last_lines",
    [["1", "3"], ["1", "No number here.", "3"], ["1", "1"], ["No number here."]],
    ids=["skipped", "missing", "repeated", "none at all"],
)
def test_rejects_gaps_in_the_page_numbers(last_lines: list[str]) -> None:
    pages = [[line("Our business."), line(last)] for last in last_lines]
    pages[0].insert(0, item("1"))
    with pytest.raises(ValueError, match="page numbers have gaps"):
        mark_structure(html.fromstring(filing(*pages)))


def test_ignores_plain_rules_and_hidden_text() -> None:
    page = [item("1"), "<hr>", line("Our business."), line("1")]
    hidden = '<div style="display: none">0000320193</div>'
    tree = html.fromstring(filing([*page, hidden]))
    assert mark_structure(tree) == [1]
    # The contents page and page 1; the cover has no page break before it.
    assert marked(tree, PAGE_MARK) == ["", "1"]


def test_sets_aside_running_headers_but_not_the_real_heading() -> None:
    # Microsoft repeats the Part and Item in small print, so the numbers change along the way.
    def page(number: int, part: str, *blocks: str) -> list[str]:
        running = [
            line(f"PART {part}", UNDERLINED, align="center", size=8),
            line(f"Item {number}", align="center", size=8),
        ]
        return [*running, *blocks, line("Our business."), line(str(number), align="center")]

    tree = html.fromstring(
        filing(
            page(1, "I", line("PART I", BOLD), item("1")),
            page(2, "I"),
            page(3, "I"),
            page(4, "II", line("PART II", BOLD), item("5")),
            page(5, "II"),
            items=("1", "5"),
        )
    )
    mark_structure(tree)
    assert marked(tree, HEADER_MARK) == [
        *("PART I", "Item 1", "PART I", "Item 2", "PART I", "Item 3"),
        *("PART II", "Item 4", "PART II", "Item 5"),
    ]
    assert headings(tree) == [
        ("h1", "PART I"),
        ("h2", "Item 1. Title"),
        ("h1", "PART II"),
        ("h2", "Item 5. Title"),
    ]


def test_a_header_that_names_several_items_is_still_a_running_header() -> None:
    names = ["Item 1", "Item 1A", "Item 1B, 1C", "Item 2, 3, 4", "Item 5"]
    pages = [
        [line(name, align="center", size=8), line(text), line(str(number), align="center")]
        for number, (name, text) in enumerate(zip(names, "abcde", strict=True), start=1)
    ]
    pages[0].insert(1, item("1"))
    tree = html.fromstring(filing(*pages))
    mark_structure(tree)
    assert marked(tree, HEADER_MARK) == names


def test_keeps_a_line_that_opens_only_a_few_pages() -> None:
    pages = [[line("Our business."), line(str(number))] for number in range(1, 5)]
    pages[0].insert(1, item("1"))
    tree = html.fromstring(filing(*pages))
    mark_structure(tree)
    assert marked(tree, HEADER_MARK) == []


def test_finds_an_item_split_over_table_cells() -> None:
    # Amazon does this, and the text of its cells runs together as "Item 1.Business".
    title = table(["Item 1.", "Business"], style=BOLD)
    tree = html.fromstring(filing([title, line("Our business."), line("1")]))
    mark_structure(tree)
    assert headings(tree) == [("h2", "Item 1. Business")]


def test_ignores_items_that_are_not_headings() -> None:
    pages = [
        [item("1"), line("Item 2. Title is on the next page."), line("1")],
        [item("2"), table(["Item 1.", "Page 1"], ["Item 2.", "Page 2"], style=BOLD), line("2")],
        [item("3"), line("Our business."), line("3")],
    ]
    tree = html.fromstring(filing(*pages, items=("1", "2", "3")))
    mark_structure(tree)
    assert headings(tree) == [("h2", f"Item {number}. Title") for number in "123"]


@pytest.mark.parametrize(
    "found",
    [["1", "2"], ["1", "2", "1A"], ["1", "1A", "1A", "2"]],
    ids=["missing", "order", "twice"],
)
def test_rejects_items_that_differ_from_the_contents_page(found: list[str]) -> None:
    page = [*(item(number) for number in found), line("Our business."), line("1")]
    with pytest.raises(ValueError, match="The contents page lists Items"):
        mark_structure(html.fromstring(filing(page, items=("1", "1A", "2"))))


def test_ranks_the_headings_within_an_item() -> None:
    page = [
        item("1", "Business"),
        line("Note 1 – Revenue", BOLD),
        line("Products", BOLD),
        line("iPhone", BOLD, ITALIC),
        line("Net sales", ITALIC),
        line("This sentence is only emphasised.", ITALIC),
        line("(In millions)", BOLD),
        line("Small print", BOLD, size=8),
        line("Our business is described in this ordinary paragraph of text."),
        line("Signatures", BOLD),
        line("1"),
    ]
    tree = html.fromstring(filing(page))
    mark_structure(tree)
    assert headings(tree) == [
        ("h2", "Item 1. Business"),
        ("h3", "Note 1 – Revenue"),
        ("h4", "Products"),
        ("h5", "iPhone"),
        ("h6", "Net sales"),
        ("h2", "Signatures"),
    ]


def test_pages_and_sections_survive_the_conversion(tmp_path: Path) -> None:
    header = line("Example Inc.", BOLD, size=8)
    texts = ["Our summary.", "Our products.", "Our results.", "Our risks.", "Our people."]
    pages = [
        [header, line(text), line(str(number), align="center")]
        for number, text in enumerate(texts, start=1)
    ]
    pages[1][1:1] = [line("PART I", BOLD), item("1", "Business")]
    # Docling reads a cell with a link as Markdown, which must not leave "&amp;" behind.
    auditor = '<a href="#auditor">Report of</a> Ernst &amp; Young'
    pages[2].insert(2, table(["Net sales", "$416,161"], [auditor, "33"]))
    source = tmp_path / "filing.htm"
    source.write_text(filing(*pages), encoding="utf-8")

    document = parse_filing(source)
    found = {t.text: t.prov[0].page_no if t.prov else None for t in document.texts}
    assert found["Annual report"] is None
    assert [found[text] for text in texts] == [1, 2, 3, 4, 5]
    assert found["Item 1. Business"] == 2
    assert [t.prov[0].page_no for t in document.tables if t.prov] == [3]
    (cells,) = [t.data.table_cells for t in document.tables if t.prov]
    assert cells[2].text == "[Report of](#auditor) Ernst & Young"

    furniture = [t.text for t in document.texts if t.content_layer == ContentLayer.FURNITURE]
    assert furniture == [text for number in "12345" for text in ("Example Inc.", number)]
    # Docling calls <h1> the title, and counts the levels below it from 1.
    levels = [(t.label.value, getattr(t, "level", None), t.text) for t in document.texts]
    assert ("title", None, "PART I") in levels
    assert ("section_header", 1, "Item 1. Business") in levels
