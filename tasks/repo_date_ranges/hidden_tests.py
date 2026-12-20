import pytest
from dateranges import merge_ranges, total_days


def test_merges_overlapping_ranges() -> None:
    assert merge_ranges([("2026-01-01", "2026-01-10"), ("2026-01-05", "2026-01-12")]) == [
        ("2026-01-01", "2026-01-12")
    ]


def test_merges_adjacent_ranges() -> None:
    assert merge_ranges([("2026-01-01", "2026-01-03"), ("2026-01-04", "2026-01-05")]) == [
        ("2026-01-01", "2026-01-05")
    ]


def test_keeps_gap_of_one_day_unmerged() -> None:
    assert merge_ranges([("2026-01-01", "2026-01-03"), ("2026-01-05", "2026-01-06")]) == [
        ("2026-01-01", "2026-01-03"),
        ("2026-01-05", "2026-01-06"),
    ]


def test_sorts_unsorted_input_and_merges() -> None:
    assert merge_ranges(
        [
            ("2026-02-01", "2026-02-02"),
            ("2026-01-01", "2026-01-05"),
            ("2026-01-03", "2026-01-10"),
        ]
    ) == [("2026-01-01", "2026-01-10"), ("2026-02-01", "2026-02-02")]


def test_contains_nested_range() -> None:
    assert merge_ranges([("2026-05-01", "2026-05-31"), ("2026-05-10", "2026-05-12")]) == [
        ("2026-05-01", "2026-05-31")
    ]


def test_crosses_leap_day() -> None:
    assert merge_ranges([("2024-02-28", "2024-02-29"), ("2024-03-01", "2024-03-01")]) == [
        ("2024-02-28", "2024-03-01")
    ]


def test_empty_and_single_range() -> None:
    assert merge_ranges([]) == []
    assert merge_ranges([("2026-12-31", "2026-12-31")]) == [("2026-12-31", "2026-12-31")]


@pytest.mark.parametrize(
    "bad",
    [
        ("2026-02-30", "2026-03-01"),
        ("20260101", "2026-01-02"),
        ("2026-1-1", "2026-01-02"),
        ("2026-01-02", "2026-01-01"),
    ],
)
def test_merge_rejects_invalid_ranges(bad: tuple[str, str]) -> None:
    with pytest.raises(ValueError):
        merge_ranges([bad])


def test_merge_rejects_range_with_wrong_arity() -> None:
    with pytest.raises(ValueError):
        merge_ranges([("2026-01-01",)])  # type: ignore[list-item]


def test_total_days_is_inclusive() -> None:
    assert total_days([("2026-01-01", "2026-01-01")]) == 1
    assert total_days([("2026-01-01", "2026-01-03")]) == 3


def test_total_days_deduplicates_overlaps_and_adjacency() -> None:
    ranges = [
        ("2026-01-01", "2026-01-05"),
        ("2026-01-04", "2026-01-08"),
        ("2026-01-09", "2026-01-10"),
    ]
    assert total_days(ranges) == 10


def test_total_days_leap_year() -> None:
    assert total_days([("2024-02-28", "2024-03-01")]) == 3


def test_total_days_empty_is_zero() -> None:
    assert total_days([]) == 0


def test_total_days_validates_ranges() -> None:
    with pytest.raises(ValueError):
        total_days([("2026-01-02", "2026-01-01")])
    with pytest.raises(ValueError):
        total_days([("2026-01-01", "tomorrow")])
