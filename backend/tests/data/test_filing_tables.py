from filing_tables import Cell, compact_table


def build_cells(*rows: list[tuple[str, int, int]]) -> list[Cell]:
    """Build cells from (text, first column, column after the last) in each row."""
    return [
        Cell(text, r, r + 1, start, end) for r, row in enumerate(rows) for text, start, end in row
    ]


def test_writes_an_amount_once_when_its_bracket_is_in_the_footnote_column() -> None:
    # As in Microsoft's goodwill table of fiscal 2024.
    cells = build_cells(
        [("Other", 2, 3), ("Total", 5, 6)],
        [("Cloud", 0, 1), ("(28", 2, 3), (")", 3, 4), ("30,441", 5, 6)],
        [("Gaming", 0, 1), ("125", 2, 3), ("(a)", 3, 4), ("64,002", 5, 6)],
    )
    assert compact_table(cells, [0, 0, 0]) == [
        ["", "Other", "", "Total"],
        ["Cloud", "(28)", "", "30,441"],
        ["Gaming", "125", "(a)", "64,002"],
    ]


def test_writes_a_percentage_once_when_its_sign_is_in_the_footnote_column() -> None:
    cells = build_cells(
        [("Change", 2, 3), ("Total", 5, 6)],
        [("Cloud", 0, 1), ("28", 2, 3), ("%", 3, 4), ("30,441", 5, 6)],
        [("Gaming", 0, 1), ("n/m", 2, 3), ("(a)", 3, 4), ("64,002", 5, 6)],
    )
    assert compact_table(cells, [0, 0, 0])[1] == ["Cloud", "28%", "", "30,441"]


def test_repeats_a_year_over_each_of_its_columns() -> None:
    cells = build_cells(
        [("2023", 1, 3), ("2024", 3, 5)],
        [("Cost", 1, 2), ("Value", 2, 3), ("Cost", 3, 4), ("Value", 4, 5)],
        [("Bonds", 0, 1), ("10", 1, 2), ("11", 2, 3), ("12", 3, 4), ("13", 4, 5)],
    )
    assert compact_table(cells, [0, 0, 0])[0] == ["", "2023", "2023", "2024", "2024"]
