"""These tests count words instead of tokens, so they need no download."""

import pytest
from docling_core.transforms.chunker.tokenizer.base import BaseTokenizer
from docling_core.types.doc import (
    BoundingBox,
    DocItemLabel,
    DoclingDocument,
    ProvenanceItem,
    TableCell,
    TableData,
)

from ingest import chunking
from ingest.chunking import (
    SPECIAL_TOKENS,
    Chunk,
    ChunkedFiling,
    chunk_filing,
    count_header_rows,
    find_subheadings,
)

CONTEXT = "Example Inc. | Fiscal year 2025 | 10-K"
CONTENTS_ROWS = [[f"Item {n}.", "Title", str(n)] for n in range(1, 12)]
EXHIBIT_ROWS = [["Exhibit Number", "Description"], ["3.1", "Certificate of Incorporation"]]


class WordTokenizer(BaseTokenizer):
    max_tokens: int = 60

    def count_tokens(self, text: str) -> int:
        return len(text.split())

    def get_max_tokens(self) -> int:
        return self.max_tokens

    def get_tokenizer(self):
        return self.count_tokens


class Filing:
    """Builds a small parsed filing, one call per heading, paragraph or table."""

    def __init__(self) -> None:
        self.document = DoclingDocument(name="filing")
        self.page: int | None = 1

    def on_page(self, page: int | None) -> "Filing":
        self.page = page
        return self

    def part(self, text: str) -> "Filing":
        self.document.add_title(text, prov=self.prov())
        return self

    def heading(self, text: str, level: int = 1) -> "Filing":
        self.document.add_heading(text, level=level, prov=self.prov())
        return self

    def text(self, *texts: str) -> "Filing":
        for text in texts:
            self.document.add_text(DocItemLabel.TEXT, text, prov=self.prov())
        return self

    def table(self, rows: list[list[str]]) -> "Filing":
        cells = [
            TableCell(
                text=text,
                start_row_offset_idx=r,
                end_row_offset_idx=r + 1,
                start_col_offset_idx=c,
                end_col_offset_idx=c + 1,
            )
            for r, row in enumerate(rows)
            for c, text in enumerate(row)
        ]
        data = TableData(num_rows=len(rows), num_cols=len(rows[0]), table_cells=cells)
        self.document.add_table(data, prov=self.prov())
        return self

    def prov(self) -> ProvenanceItem | None:
        if self.page is None:
            return None
        return ProvenanceItem(
            page_no=self.page, bbox=BoundingBox(l=0, t=0, r=0, b=0), charspan=(0, 0)
        )

    def chunk(self, max_tokens: int = 60) -> ChunkedFiling:
        return chunk_filing(self.document, CONTEXT, WordTokenizer(max_tokens=max_tokens))

    def contents(self, max_tokens: int = 60) -> list[str]:
        return [chunk.content for chunk in self.chunk(max_tokens).chunks]


def test_embeds_the_context_and_headings_but_keeps_them_out_of_the_content() -> None:
    filing = Filing().part("PART I").heading("Item 1A. Risk Factors").heading("Supply", level=3)
    (chunk,) = filing.text("Parts may run out.").chunk().chunks
    assert chunk.content == "Parts may run out."
    assert chunk.section == "PART I > Item 1A. Risk Factors > Supply"
    assert (chunk.item, chunk.page) == ("1A", 1)
    assert chunk.embedded_text == (
        f"{CONTEXT}\nPART I\nItem 1A. Risk Factors\nSupply\nParts may run out."
    )
    assert chunk.token_count == len(chunk.embedded_text.split()) + SPECIAL_TOKENS


def test_text_before_the_first_heading_has_no_section_or_page() -> None:
    (chunk,) = Filing().on_page(None).text("FORM 10-K").chunk().chunks
    assert (chunk.section, chunk.item, chunk.page) == (None, None, None)


def test_splits_a_long_paragraph_within_the_limit() -> None:
    sentences = [f"Sentence number {n} has exactly eight words here." for n in range(20)]
    result = Filing().heading("Item 1. Business").text(" ".join(sentences)).chunk()
    assert len(result.chunks) > 1
    assert max(chunk.token_count for chunk in result.chunks) <= 60 + SPECIAL_TOKENS
    assert " ".join(chunk.content for chunk in result.chunks) == " ".join(sentences)
    assert (result.split_tables, result.split_paragraphs) == (0, 1)


def test_merges_neighbours_until_the_limit() -> None:
    filing = Filing().text(*(" ".join(["word"] * 20) for _ in range(3)))
    # The context is 9 words, so two paragraphs fit and three do not.
    assert [content.count("word") for content in filing.contents()] == [40, 20]


def test_never_merges_across_pages_or_sections() -> None:
    filing = Filing().heading("Item 1. Business").text("One.", "Two.")
    filing.on_page(2).text("Three.").heading("Item 2. Properties").text("Four.")
    chunks = filing.chunk().chunks
    assert [(c.content, c.page, c.item) for c in chunks] == [
        ("One.\n\nTwo.", 1, "1"),
        ("Three.", 2, "1"),
        ("Four.", 2, "2"),
    ]


def test_repeats_years_and_units_on_each_part_of_a_split_table() -> None:
    rows = [["", "Years ended", ""], ["", "2025", "2024"]]
    rows += [[f"Product {n}", f"${n},100", f"${n},200"] for n in range(1, 13)]
    result = Filing().text("Net sales were as follows (in millions):").table(rows).chunk()
    parts = [chunk.content for chunk in result.chunks if "Product" in chunk.content]
    assert len(parts) > 1
    assert all("| (in millions) | Years ended - 2025 | 2024 |\n| - | - | - |" in p for p in parts)
    assert (result.split_tables, result.split_paragraphs) == (1, 0)


def test_repeats_the_subheading_on_a_later_part_of_a_table() -> None:
    # Apple's income statement, where "Diluted" is also a line under earnings per share.
    rows = [["", "2025"], ["Earnings per share:", ""], ["- Basic", "$7.49"], ["- Diluted", "$7.46"]]
    rows += [["Shares used in computing earnings per share:", ""]]
    rows += [["- Basic", "14,948,500"], ["- Diluted", "15,004,697"]]
    header = "|  | 2025 |\n| - | - |\n"
    assert Filing().table(rows).contents(max_tokens=51) == [
        header + "| Earnings per share: |  |\n| - Basic | $7.49 |\n| - Diluted | $7.46 |\n"
        "| Shares used in computing earnings per share: |  |\n| - Basic | 14,948,500 |",
        header + "| Shares used in computing earnings per share: |  |\n| - Diluted | 15,004,697 |",
    ]


@pytest.mark.parametrize(
    ("labels", "expected"),
    [
        (["Assets:*", "- Cash", "- Debt", "- - Total assets"], [[], [0], [0], [0]]),
        (
            ["Current:*", "- Tax", "- - Total current", "- - - Total liabilities"],
            [[], [0], [0], []],
        ),
        (["Current:*", "- Tax", "Long-term debt", "- - Total liabilities"], [[], [0], [], []]),
        (["Investing*", "Purchases", "Sales", "- Net cash", "Cash"], [[], [0], [0], [0], []]),
        (["Assets:*", "- Cash", "Equity:*", "- Stock"], [[], [0], [], [2]]),
        (
            ["EPS:*", "- Shares:*", "- - Basic", "- Income:*", "- - Net"],
            [[], [0], [0, 1], [0], [0, 3]],
        ),
        (["Investing*", "Purchases", "Financing*", "Dividends"], [[], [0], [], [2]]),
        (["A:*", "- Cash", "- - Held:*", "- - - Bonds", "- Debt"], [[], [0], [0], [0, 2], [0]]),
        (["Assets:*", "- Cash", "", "- Debt"], [[], [0], [0], [0]]),
        (["Net sales", "- Products"], [[], []]),
    ],
    ids=[
        "up to the total",
        "not the grand total",
        "not a less indented row",
        "rows that are not indented",
        "until the next subheading",
        "nested",
        "new section after rows that are not indented",
        "back to the outer subheading",
        "row without a label",
        "no subheading",
    ],
)
def test_finds_the_subheadings_a_row_is_under(labels: list[str], expected: list[list[int]]) -> None:
    # A star marks a row with only a label.
    rows = [[label.removesuffix("*"), "" if label.endswith("*") else "5"] for label in labels]
    assert find_subheadings(rows) == expected


def test_adds_a_header_for_the_units_when_a_table_has_none() -> None:
    (content,) = Filing().text("Payments (in millions):").table([["2026", "$4,752"]]).contents()
    assert content.endswith("| (in millions) |  |\n| - | - |\n| 2026 | $4,752 |")


@pytest.mark.parametrize(
    ("text", "rows"),
    [
        ("Margins (in millions):", [["", "2025"], ["Products", "36.8%"]]),
        ("Sales (in millions):", [["(In thousands)", "2025"], ["Products", "$5"]]),
        ("Sales (in millions):", [["Note:", "Excludes hedging."]]),
        ("Sales rose.", [["", "2025"], ["Products", "$5"]]),
    ],
    ids=["percentages", "has its own", "one row", "none stated"],
)
def test_adds_no_units_where_they_would_be_wrong(text: str, rows: list[list[str]]) -> None:
    (content,) = Filing().text(text).table(rows).contents()
    assert "(in millions)" not in content.removeprefix(text)


def test_forgets_the_units_after_another_paragraph() -> None:
    rows = [["", "2025"], ["Products", "5"]]
    filing = Filing().text("Sales (in millions):").table(rows).heading("Other", level=3).table(rows)
    filing.text("Employees by type:").table(rows)
    first, second = filing.contents()
    assert "| (in millions) | 2025 |" in first
    before, after = second.split("Employees by type:")
    assert "(in millions)" in before
    assert "(in millions)" not in after


def test_does_not_repeat_a_line_with_only_the_units() -> None:
    filing = Filing().heading("BALANCE SHEETS").text("(In millions)")
    result = filing.table([["", "2025"], ["Cash", "$5"]]).chunk()
    assert [chunk.content for chunk in result.chunks] == [
        "| (In millions) | 2025 |\n| - | - |\n| Cash | $5 |"
    ]
    assert list(result.skipped.values()) == ["units also in the table"]


def test_drops_link_addresses_from_tables() -> None:
    rows = [["Index", "Page"], ["[Balance Sheets](#i719_73)", "[31](#i719_73)"]]
    assert "| Balance Sheets | 31 |" in Filing().table(rows).contents()[0]


def test_writes_a_one_row_table_as_text() -> None:
    assert Filing().table([["•", "", "Windows revenue grew."]]).contents() == [
        "• Windows revenue grew."
    ]


def test_skips_the_whole_contents_page_but_keeps_the_cover() -> None:
    filing = Filing().on_page(None).text("Shares outstanding: 14 billion")
    filing.on_page(2).text("EXAMPLE INC.", "Fiscal year 2025", "INDEX").table(CONTENTS_ROWS)
    filing.on_page(3).text("This report looks ahead.").heading("Item 1. Business").text("We sell.")
    result = filing.chunk()
    assert [chunk.content for chunk in result.chunks] == [
        "Shares outstanding: 14 billion",
        "This report looks ahead.",
        "We sell.",
    ]
    assert set(result.skipped.values()) == {"contents page"}


def test_keeps_the_cover_when_the_contents_page_has_no_number() -> None:
    filing = Filing().on_page(None).text("Shares outstanding: 14 billion", "TABLE OF CONTENTS")
    assert filing.table(CONTENTS_ROWS).contents() == ["Shares outstanding: 14 billion"]


def test_skips_exhibits_but_keeps_financial_statements_in_item_15() -> None:
    # NVIDIA prints its statements there, not in Item 8.
    filing = Filing().part("PART IV").heading("Item 15. Exhibits").text("The statements follow.")
    filing.table([["", "2025"], ["Revenue", "$130,497"]]).text("Exhibit Index")
    filing.table(EXHIBIT_ROWS).text("* Filed herewith.")
    filing.heading("Item 16. Form 10-K Summary").text("None.")
    result = filing.chunk()
    statements, summary = [chunk.content for chunk in result.chunks]
    assert "| Revenue | $130,497 |" in statements
    assert summary == "None."
    assert list(result.skipped.values()) == ["exhibit index"] * 3


def test_exhibit_tables_outside_part_iv_are_kept() -> None:
    filing = Filing().part("PART II").heading("Item 5. Market").table(EXHIBIT_ROWS)
    assert "Certificate of Incorporation" in filing.contents()[0]


def test_skips_signatures_and_separator_lines() -> None:
    filing = Filing().heading("Item 1. Business").text("We sell.", "______")
    filing.heading("SIGNATURES").text("Signed by us.").heading("Power of Attorney").text("Granted.")
    result = filing.chunk()
    assert [chunk.content for chunk in result.chunks] == ["We sell."]
    assert list(result.skipped.values()) == ["separator lines", "signatures", "signatures"]


def test_fails_if_a_chunk_is_over_the_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    # Docling should never return one, but the model would cut it off without warning.
    too_long = Chunk("Text.", (), 1, ("#/texts/0",), "Text.", token_count=60 + SPECIAL_TOKENS + 1)
    monkeypatch.setattr(chunking, "split", lambda *_: [too_long])
    with pytest.raises(ValueError, match="Chunk 0 has 63 tokens; the limit is 62"):
        Filing().text("Text.").chunk()


def test_fails_if_a_table_row_is_too_wide_for_a_chunk() -> None:
    row = ["Products", *(" ".join(["wide"] * 20) for _ in range(4))]
    filing = Filing().table([["", "2025", "2024", "2023", "2022"], row])
    with pytest.raises(ValueError, match="the limit is 62"):
        filing.chunk()


def test_fails_if_text_is_missing_from_the_chunks(monkeypatch: pytest.MonkeyPatch) -> None:
    split = chunking.split
    monkeypatch.setattr(chunking, "split", lambda *args: split(*args)[:-1])
    with pytest.raises(ValueError, match="is missing from the chunks: Two."):
        Filing().text("One.", "Two.").chunk()


@pytest.mark.parametrize(
    ("rows", "expected"),
    [
        ([["", "2025", "2024"], ["Net sales", "$5", "$4"]], 1),
        ([["", "Years ended", ""], ["", "2025", "2024"], ["Net sales", "$5", "$4"]], 2),
        ([["", "2025", "2024"], ["Current assets:", "", ""], ["Cash", "$5", "$4"]], 1),
        ([["2026", "$4,752"], ["2027", "$9"]], 0),
        ([["Name", "Role"], ["Jane", "Director"]], 1),
        ([["", "a"]] * 5 + [["Cash", "$5"]], 1),
    ],
    ids=["years", "two rows", "subheading", "no header", "no amounts", "too many"],
)
def test_counts_header_rows(rows: list[list[str]], expected: int) -> None:
    assert count_header_rows(rows) == expected
