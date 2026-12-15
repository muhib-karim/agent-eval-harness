"""Seeded task-level bootstrap confidence intervals and Wilson score intervals.

Pass@1 is averaged over tasks, so the unit of resampling is the task: each replicate
draws ``len(tasks)`` tasks with replacement and averages their per-task pass rates.
The interval is the percentile interval of those replicate means. Repeats within a task
are kept together, so the interval reflects uncertainty about the task sample rather
than pretending repeated attempts are independent tasks.
"""

from __future__ import annotations

import statistics
from collections.abc import Mapping, Sequence

from agent_eval._accel import (
    fast_bootstrap_mean_ci,
    fast_bootstrap_mean_ci_batch,
    fast_wilson_ci,
    fast_wilson_ci_batch,
)

DEFAULT_SEED = 20261021
DEFAULT_RESAMPLES = 2000
DEFAULT_CONFIDENCE = 0.95


def percentile(sorted_values: Sequence[float], q: float) -> float:
    """Linear-interpolation percentile of already sorted values, ``0 <= q <= 1``."""
    if not sorted_values:
        raise ValueError("need at least one value")
    if not 0 <= q <= 1:
        raise ValueError("q must be between 0 and 1")
    position = q * (len(sorted_values) - 1)
    low = int(position)
    high = min(low + 1, len(sorted_values) - 1)
    return sorted_values[low] + (sorted_values[high] - sorted_values[low]) * (position - low)


def bootstrap_mean_ci(
    values: Sequence[float],
    *,
    seed: int = DEFAULT_SEED,
    resamples: int = DEFAULT_RESAMPLES,
    confidence: float = DEFAULT_CONFIDENCE,
) -> tuple[float, float]:
    """Percentile bootstrap interval for the mean of ``values`` (one value per task)."""
    return fast_bootstrap_mean_ci(values, seed, resamples, confidence)


def bootstrap_mean_ci_batch(
    series: Sequence[Sequence[float]],
    *,
    seed: int = DEFAULT_SEED,
    resamples: int = DEFAULT_RESAMPLES,
    confidence: float = DEFAULT_CONFIDENCE,
) -> list[tuple[float, float]]:
    """Compute seeded percentile bootstrap intervals for multiple task-score series."""
    return fast_bootstrap_mean_ci_batch(series, seed, resamples, confidence)


def wilson_ci(
    passed: int,
    total: int,
    *,
    confidence: float = DEFAULT_CONFIDENCE,
) -> tuple[float, float]:
    """Wilson score interval for a binomial pass proportion ``passed / total``."""
    return fast_wilson_ci(passed, total, confidence)


def wilson_ci_batch(
    pairs: Sequence[tuple[int, int]],
    *,
    confidence: float = DEFAULT_CONFIDENCE,
) -> list[tuple[float, float]]:
    """Vectorized Wilson score intervals for multiple ``(passed, total)`` counts."""
    return fast_wilson_ci_batch(pairs, confidence)


def paired_bootstrap_diff(
    first: Mapping[str, float],
    second: Mapping[str, float],
    *,
    seed: int = DEFAULT_SEED,
    resamples: int = DEFAULT_RESAMPLES,
    confidence: float = DEFAULT_CONFIDENCE,
) -> tuple[float, float, float]:
    """Mean difference ``first - second`` over shared tasks and its paired bootstrap interval.

    Resampling the same tasks for both models removes between-task variance that the two
    marginal intervals double count, so overlapping marginal intervals can still hide a
    difference whose paired interval excludes zero.
    """
    shared = sorted(set(first) & set(second))
    if not shared:
        raise ValueError("models share no tasks")
    diffs = [first[task] - second[task] for task in shared]
    low, high = bootstrap_mean_ci(diffs, seed=seed, resamples=resamples, confidence=confidence)
    return statistics.fmean(diffs), low, high
