import pytest
from mdtable import render_table


def test_plain_table_layout() -> None:
    text = render_table(["name", "qty"], [["bolt", "4"], ["nut", "12"]])
    assert text == ("| name | qty |\n| ---- | --- |\n| bolt | 4   |\n| nut  | 12  |\n")


def test_escapes_pipes_in_headers_and_cells() -> None:
    text = render_table(["a|b"], [["x|y"]])
    assert text == "| a\\|b |\n| ---- |\n| x\\|y |\n"


def test_escapes_newlines_in_headers_and_cells() -> None:
    text = render_table(["a\nb"], [["x\ny"]])
    assert text == "| a<br>b |\n| ------ |\n| x<br>y |\n"


def test_minimum_column_width_is_three() -> None:
    text = render_table(["a"], [["1"]])
    assert text == "| a   |\n| --- |\n| 1   |\n"


def test_alignment_markers_and_widths() -> None:
    text = render_table(
        ["a", "b", "c", "d"],
        [["1", "2", "3", "4"]],
        align=["left", "right", "center", "left"],
    )
    assert text.splitlines()[1] == "| :-- | --: | :-: | :-- |"
    assert text.splitlines()[2] == "| 1   | 2   | 3   | 4   |"


def test_no_alignment_gives_plain_dashes() -> None:
    text = render_table(["col"], [["value"]], align=None)
    assert text.splitlines()[1] == "| ----- |"


def test_empty_rows_has_header_and_separator_only() -> None:
    text = render_table(["x", "y"], [])
    assert text == "| x   | y   |\n| --- | --- |\n"


def test_raises_on_empty_headers() -> None:
    with pytest.raises(ValueError):
        render_table([], [])


def test_raises_on_row_with_wrong_cell_count() -> None:
    with pytest.raises(ValueError):
        render_table(["a", "b"], [["only-one"]])
    with pytest.raises(ValueError):
        render_table(["a", "b"], [["1", "2", "3"]])


def test_raises_on_align_length_mismatch() -> None:
    with pytest.raises(ValueError):
        render_table(["a", "b"], [["1", "2"]], align=["left"])


def test_raises_on_unknown_alignment() -> None:
    with pytest.raises(ValueError):
        render_table(["a"], [["1"]], align=["justify"])


def test_escaped_pipes_count_toward_width() -> None:
    text = render_table(["h"], [["a|b|c"]])
    assert text == "| h       |\n| ------- |\n| a\\|b\\|c |\n"


def test_raises_on_row_that_is_not_a_list_of_cells() -> None:
    with pytest.raises(ValueError):
        render_table(["a"], [["1"], ["2", "3"]])
