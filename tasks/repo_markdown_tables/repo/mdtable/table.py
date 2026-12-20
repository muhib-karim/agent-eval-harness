"""GitHub-flavoured Markdown table rendering."""

from __future__ import annotations

_ALIGN_MARKERS = {"left": ":---", "right": "---:", "center": ":---:"}


def _escape(text: str) -> str:
    return text.replace("\n", "<br>")


def _separator(align: str | None, width: int) -> str:
    return _ALIGN_MARKERS.get(align or "", "---").center(width, "-")


def render_table(
    headers: list[str],
    rows: list[list[str]],
    align: list[str] | None = None,
) -> str:
    if not headers:
        raise ValueError("headers must not be empty")
    escaped_headers = [_escape(header) for header in headers]
    escaped_rows = [[_escape(cell) for cell in row] for row in rows]
    widths = [
        max([3, len(escaped_headers[i]), *(len(row[i]) for row in escaped_rows)])
        for i in range(len(escaped_headers))
    ]

    def line(cells: list[str]) -> str:
        padded = [cell.ljust(width) for cell, width in zip(cells, widths, strict=True)]
        return "| " + " | ".join(padded) + " |"

    output = [line(escaped_headers)]
    markers = [_separator(align[i] if align else None, widths[i]) for i in range(len(widths))]
    output.append("| " + " | ".join(markers) + " |")
    output.extend(line(row) for row in escaped_rows)
    return "\n".join(output) + "\n"
