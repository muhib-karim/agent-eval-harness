"""Inclusive date range helpers."""

from __future__ import annotations

from datetime import date


def _parse(value: str) -> date:
    return date.fromisoformat(value)


def merge_ranges(ranges: list[tuple[str, str]]) -> list[tuple[str, str]]:
    merged: list[tuple[date, date]] = []
    for start_text, end_text in ranges:
        start, end = _parse(start_text), _parse(end_text)
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return [(start.isoformat(), end.isoformat()) for start, end in merged]


def total_days(ranges: list[tuple[str, str]]) -> int:
    return sum((_parse(end) - _parse(start)).days for start, end in ranges)
