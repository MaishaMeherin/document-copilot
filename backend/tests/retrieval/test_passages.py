import pytest

from app.retrieval.passages import Section, read_section


@pytest.mark.parametrize(
    ("text", "section"),
    [
        *[(section.value, section) for section in Section],
        ("Item 8", Section.FINANCIAL_STATEMENTS),
        ("item 15.", Section.FINANCIAL_STATEMENTS),
        ("Item 1", Section.BUSINESS),
        ("ITEM 1A", Section.RISK_FACTORS),
        ("Item 1A. Risk Factors", Section.RISK_FACTORS),
        ("Risk Factors", Section.RISK_FACTORS),
        ("Item 7. Management's Discussion and Analysis", Section.MANAGEMENT_DISCUSSION),
    ],
)
def test_reads_a_section_by_its_name_or_item(text: str, section: Section) -> None:
    assert read_section(text) == section


@pytest.mark.parametrize("text", ["", "Item 3", "Item 7A", "Item 1C", "Item", "notes"])
def test_other_sections_cannot_be_searched(text: str) -> None:
    assert read_section(text) is None
