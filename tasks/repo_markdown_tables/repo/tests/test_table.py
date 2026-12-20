from mdtable import render_table


def test_basic_table() -> None:
    text = render_table(["name", "qty"], [["bolt", "4"]])
    assert text == "| name  | qty |\n| ----- | --- |\n| bolt  | 4   |\n"


def test_alignment_markers() -> None:
    text = render_table(["a", "b", "c"], [["1", "2", "3"]], align=["left", "right", "center"])
    assert text.splitlines()[1] == "| :-- | --: | :-: |"
