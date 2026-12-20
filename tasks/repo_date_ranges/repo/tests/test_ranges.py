from dateranges import merge_ranges


def test_overlapping_ranges_merge() -> None:
    assert merge_ranges([("2026-01-01", "2026-01-10"), ("2026-01-05", "2026-01-12")]) == [
        ("2026-01-01", "2026-01-12")
    ]


def test_single_range_and_empty() -> None:
    assert merge_ranges([("2026-03-01", "2026-03-02")]) == [("2026-03-01", "2026-03-02")]
    assert merge_ranges([]) == []
