"""Versioned attempts, provenance verification, and task-macro-averaged statistics."""

from __future__ import annotations

import json
import statistics
from collections import Counter, defaultdict
from collections.abc import Sequence
from fractions import Fraction
from pathlib import Path
from typing import Literal, cast

from pydantic import Field, model_validator

from agent_eval._accel import (
    fast_aggregate_jsonl_file,
    fast_compute_evidence_chain,
    fast_hash_files,
    fast_pass_at_k,
    fast_pass_at_k_batch,
    fast_unified_diff_hash,
    fast_validate_jsonl_file,
)
from agent_eval.grader import Outcome
from agent_eval.isolation import IsolationMode, IsolationRecord
from agent_eval.specs import StrictModel
from agent_eval.stats import (
    DEFAULT_CONFIDENCE,
    DEFAULT_RESAMPLES,
    DEFAULT_SEED,
    bootstrap_mean_ci_batch,
    paired_bootstrap_diff,
)

UNCATEGORIZED = "uncategorized"


class Attempt(StrictModel):
    schema_version: Literal["1.0"] = "1.0"
    attempt_id: str
    model: str
    runner: str
    task_id: str
    repeat: int = Field(ge=1)
    outcome: Outcome
    tests_passed: int = Field(default=0, ge=0)
    tests_total: int = Field(default=0, ge=0)
    wall_time_s: float = Field(ge=0, allow_inf_nan=False)
    generation_time_s: float = Field(ge=0, allow_inf_nan=False)
    grading_time_s: float = Field(ge=0, allow_inf_nan=False)
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    cost_usd: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    error: str | None = None
    artifacts: str
    # Added in 1.3.0; absent in older result files, which load as uncategorized.
    category: str | None = None
    # Added in 1.4.0; absent in older result files, which predate isolation.
    isolation: IsolationRecord | None = None
    # Added in 1.4.0; older result files load as never retried.
    retries: int = Field(default=0, ge=0)
    retry_reasons: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def consistent_test_counts(self) -> Attempt:
        if self.tests_passed > self.tests_total:
            raise ValueError("passed test count exceeds total test count")
        if self.retries != len(self.retry_reasons):
            raise ValueError("retry count does not match the recorded retry reasons")
        return self


class TaskScore(StrictModel):
    task_id: str
    attempts: int
    passed: int
    pass_at_1: float


class CategoryScore(StrictModel):
    category: str
    tasks: int
    attempts: int
    passed: int
    pass_at_1: float


class PricingInfo(StrictModel):
    """The versioned pricing file an estimate came from."""

    version: str
    currency: Literal["USD"] = "USD"
    source: str | None = None


class IsolationUsage(StrictModel):
    """How many of a model's attempts asked for one isolation mode and ran under another."""

    requested: IsolationMode
    used: IsolationMode
    attempts: int


class BootstrapInfo(StrictModel):
    method: Literal["task-level percentile bootstrap"] = "task-level percentile bootstrap"
    seed: int
    resamples: int
    confidence: float


class Comparison(StrictModel):
    """Paired task-level bootstrap of ``model_a - model_b`` for overlapping intervals."""

    model_a: str
    model_b: str
    shared_tasks: int
    diff: float
    ci_low: float
    ci_high: float
    significant: bool
    note: str


class ModelSummary(StrictModel):
    model: str
    attempts: int
    passed: int
    outcomes: dict[str, int]
    pass_at_1: float
    pass_at_k: dict[int, float]
    pass_at_1_ci: tuple[float, float]
    mean_wall_time_s: float
    median_wall_time_s: float
    wall_times_s: list[float]
    input_tokens: int | None
    output_tokens: int | None
    cost_usd: float | None
    input_tokens_reported: int
    output_tokens_reported: int
    cost_reported: int
    # Transient provider errors retried with backoff, summed over attempts.
    retries: int = 0
    # Added in 1.4.0: list-price estimate from a versioned pricing file, in its own column.
    # Never added to or substituted for cost_usd, which only holds provider-reported cost.
    estimated_cost_usd: float | None = None
    estimated_cost_attempts: int = 0
    # Added in 1.4.0: where attempts actually ran. Attempts recorded before isolation
    # existed are not counted, so an older run has an empty list.
    isolation: list[IsolationUsage] = Field(default_factory=list)
    tasks: list[TaskScore]
    categories: list[CategoryScore]


class Summary(StrictModel):
    schema_version: Literal["1.0"] = "1.0"
    attempts: int
    task_ids: list[str]
    task_categories: dict[str, str]
    models: list[ModelSummary]
    bootstrap: BootstrapInfo
    comparisons: list[Comparison]
    # Set only when the report was rendered with a pricing file.
    pricing: PricingInfo | None = None


def pass_at_k(n: int, c: int, k: int) -> float:
    """Unbiased estimator: 1 - choose(n-c, k) / choose(n, k)."""
    return fast_pass_at_k(n, c, k)


def pass_at_k_batch(triples: Sequence[tuple[int, int, int]]) -> list[float]:
    """Compute unbiased pass@k for a batch of ``(n, c, k)`` triples."""
    return fast_pass_at_k_batch(triples)


def compute_evidence_chain(path: Path) -> tuple[int, str]:
    """Return ``(record_count, sha256_chain_head)`` for a ``results.jsonl`` file."""
    return fast_compute_evidence_chain(path)


def verify_evidence_chain(path: Path, expected_head: str) -> bool:
    """Verify that ``path`` reproduces ``expected_head`` under chained SHA-256 hashing."""
    _, actual_head = compute_evidence_chain(path)
    return actual_head == expected_head


def hash_manifest_files(paths: Sequence[Path]) -> dict[str, str]:
    """Stream-hash manifest files with SHA-256 (parallelized when Rust engine is active)."""
    return fast_hash_files(paths)


def unified_diff_hash(old_text: str, new_text: str) -> tuple[str, int, int, int]:
    """Return ``(sha256_hex, added, removed, unchanged)`` for a canonical line diff."""
    return fast_unified_diff_hash(old_text, new_text)


def validate_jsonl_evidence(path: Path) -> int:
    """Strictly validate every attempt in a ``results.jsonl`` file and return record count."""
    count = fast_validate_jsonl_file(path)
    if count is not None:
        return count
    return len(load_attempts(path))


def load_attempts(path: Path) -> list[Attempt]:
    attempts: list[Attempt] = []
    seen: set[str] = set()
    repeats: set[tuple[str, str, int]] = set()
    with path.open(encoding="utf-8") as stream:
        for index, line in enumerate(stream, 1):
            if not line.strip():
                continue
            try:
                attempt = Attempt.model_validate_json(line)
            except ValueError as exc:
                raise ValueError(f"invalid attempt on line {index}") from exc
            if attempt.attempt_id in seen:
                raise ValueError(f"duplicate attempt id on line {index}")
            identity = (attempt.model, attempt.task_id, attempt.repeat)
            if identity in repeats:
                raise ValueError(f"duplicate model/task/repeat on line {index}")
            repeats.add(identity)
            seen.add(attempt.attempt_id)
            attempts.append(attempt)
    if not attempts:
        raise ValueError("results contain no attempts")
    return attempts


def summarize_jsonl(
    path: Path,
    ks: tuple[int, ...] = (1, 2, 5, 10),
    *,
    seed: int = DEFAULT_SEED,
    resamples: int = DEFAULT_RESAMPLES,
    confidence: float = DEFAULT_CONFIDENCE,
) -> Summary:
    """Stream, validate, and summarize a ``results.jsonl`` file end-to-end."""
    if any(k < 1 for k in ks):
        raise ValueError("need attempts and positive k values")
    agg = fast_aggregate_jsonl_file(path)
    if agg is None:
        return summarize(
            load_attempts(path), ks, seed=seed, resamples=resamples, confidence=confidence
        )
    total_attempts, cat_pairs, raw_models = agg
    categories = dict(cat_pairs)
    sorted_ks = sorted(set(ks) | {1})

    per_model_scores: list[list[TaskScore]] = []
    boot_inputs: list[list[float]] = []
    for _head, tail in raw_models:
        task_tuples = tail[8]
        scores = [
            TaskScore(task_id=tid, attempts=att, passed=pas, pass_at_1=pas / att)
            for tid, att, pas in task_tuples
        ]
        per_model_scores.append(scores)
        boot_inputs.append([s.pass_at_1 for s in scores])

    cis = bootstrap_mean_ci_batch(
        boot_inputs, seed=seed, resamples=resamples, confidence=confidence
    )

    models: list[ModelSummary] = []
    for (head, tail), scores, ci in zip(raw_models, per_model_scores, cis, strict=True):
        (
            model_name,
            attempts_cnt,
            passed_cnt,
            outcomes_tuple,
            mean_wt,
            median_wt,
            wall_times_s,
        ) = head
        (
            in_tok,
            out_tok,
            cost_usd,
            in_rep,
            out_rep,
            cost_rep,
            retries,
            iso_list,
            _task_tuples,
        ) = tail
        min_attempts = min(s.attempts for s in scores)
        estimates = {
            k: statistics.mean(pass_at_k(s.attempts, s.passed, k) for s in scores)
            for k in sorted_ks
            if min_attempts >= k
        }
        exact = sum((Fraction(s.passed, s.attempts) for s in scores), Fraction(0)) / len(scores)
        estimates[1] = float(exact)
        by_category: dict[str, list[TaskScore]] = defaultdict(list)
        for score in scores:
            by_category[categories[score.task_id]].append(score)
        category_scores = [
            CategoryScore(
                category=name,
                tasks=len(rows),
                attempts=sum(s.attempts for s in rows),
                passed=sum(s.passed for s in rows),
                pass_at_1=statistics.mean(s.pass_at_1 for s in rows),
            )
            for name, rows in sorted(by_category.items())
        ]
        models.append(
            ModelSummary(
                model=model_name,
                attempts=attempts_cnt,
                passed=passed_cnt,
                outcomes={
                    "pass": outcomes_tuple[0],
                    "fail": outcomes_tuple[1],
                    "error": outcomes_tuple[2],
                    "timeout": outcomes_tuple[3],
                },
                pass_at_1=estimates[1],
                pass_at_k=estimates,
                pass_at_1_ci=ci,
                mean_wall_time_s=mean_wt,
                median_wall_time_s=median_wt,
                wall_times_s=wall_times_s,
                input_tokens=in_tok,
                output_tokens=out_tok,
                cost_usd=cost_usd,
                input_tokens_reported=in_rep,
                output_tokens_reported=out_rep,
                cost_reported=cost_rep,
                retries=retries,
                isolation=[
                    IsolationUsage(
                        requested=cast(IsolationMode, req),
                        used=cast(IsolationMode, used),
                        attempts=cnt,
                    )
                    for req, used, cnt in iso_list
                ],
                tasks=scores,
                categories=category_scores,
            )
        )
    models.sort(key=lambda m: (-m.pass_at_1, m.mean_wall_time_s, m.model))
    return Summary(
        attempts=total_attempts,
        task_ids=list(categories),
        task_categories=categories,
        models=models,
        bootstrap=BootstrapInfo(seed=seed, resamples=resamples, confidence=confidence),
        comparisons=compare_overlapping(
            models, seed=seed, resamples=resamples, confidence=confidence
        ),
    )


def summarize(
    attempts: list[Attempt],
    ks: tuple[int, ...] = (1, 2, 5, 10),
    *,
    seed: int = DEFAULT_SEED,
    resamples: int = DEFAULT_RESAMPLES,
    confidence: float = DEFAULT_CONFIDENCE,
) -> Summary:
    if not attempts or any(k < 1 for k in ks):
        raise ValueError("need attempts and positive k values")
    seen_ids: set[str] = set()
    seen_identities: set[tuple[str, str, int]] = set()
    categories: dict[str, str] = {}
    grouped: dict[str, list[Attempt]] = defaultdict(list)
    for attempt in attempts:
        if attempt.attempt_id in seen_ids:
            raise ValueError("duplicate attempt id")
        seen_ids.add(attempt.attempt_id)
        identity = (attempt.model, attempt.task_id, attempt.repeat)
        if identity in seen_identities:
            raise ValueError("duplicate model/task/repeat")
        seen_identities.add(identity)
        category = attempt.category or UNCATEGORIZED
        if categories.setdefault(attempt.task_id, category) != category:
            raise ValueError(f"task {attempt.task_id} has conflicting categories")
        grouped[attempt.model].append(attempt)

    sorted_ks = sorted(set(ks) | {1})
    grouped_sorted = sorted(grouped.items())
    per_model_scores: list[list[TaskScore]] = []
    boot_inputs: list[list[float]] = []
    for _model, items in grouped_sorted:
        tasks: dict[str, list[Attempt]] = defaultdict(list)
        for item in items:
            tasks[item.task_id].append(item)
        scores = []
        for task, rows in sorted(tasks.items()):
            passed = sum(row.outcome == "pass" for row in rows)
            scores.append(
                TaskScore(
                    task_id=task, attempts=len(rows), passed=passed, pass_at_1=passed / len(rows)
                )
            )
        per_model_scores.append(scores)
        boot_inputs.append([s.pass_at_1 for s in scores])

    cis = bootstrap_mean_ci_batch(
        boot_inputs, seed=seed, resamples=resamples, confidence=confidence
    )

    models: list[ModelSummary] = []
    for (model, items), scores, ci in zip(grouped_sorted, per_model_scores, cis, strict=True):
        min_attempts = min(s.attempts for s in scores)
        estimates = {
            k: statistics.mean(pass_at_k(s.attempts, s.passed, k) for s in scores)
            for k in sorted_ks
            if min_attempts >= k
        }
        exact = sum((Fraction(s.passed, s.attempts) for s in scores), Fraction(0)) / len(scores)
        estimates[1] = float(exact)
        by_category: dict[str, list[TaskScore]] = defaultdict(list)
        for score in scores:
            by_category[categories[score.task_id]].append(score)
        category_scores = [
            CategoryScore(
                category=name,
                tasks=len(rows),
                attempts=sum(s.attempts for s in rows),
                passed=sum(s.passed for s in rows),
                pass_at_1=statistics.mean(s.pass_at_1 for s in rows),
            )
            for name, rows in sorted(by_category.items())
        ]
        times = [row.wall_time_s for row in items]
        outcome_counts = Counter(r.outcome for r in items)
        ins = [row.input_tokens for row in items if row.input_tokens is not None]
        outs = [row.output_tokens for row in items if row.output_tokens is not None]
        costs = [row.cost_usd for row in items if row.cost_usd is not None]
        models.append(
            ModelSummary(
                model=model,
                attempts=len(items),
                passed=sum(s.passed for s in scores),
                outcomes={
                    state: outcome_counts[state] for state in ("pass", "fail", "error", "timeout")
                },
                pass_at_1=estimates[1],
                pass_at_k=estimates,
                pass_at_1_ci=ci,
                mean_wall_time_s=statistics.mean(times),
                median_wall_time_s=statistics.median(times),
                wall_times_s=times,
                input_tokens=sum(ins) if ins else None,
                output_tokens=sum(outs) if outs else None,
                cost_usd=sum(costs) if costs else None,
                input_tokens_reported=len(ins),
                output_tokens_reported=len(outs),
                cost_reported=len(costs),
                retries=sum(row.retries for row in items),
                isolation=[
                    IsolationUsage(requested=requested, used=used, attempts=count)
                    for (requested, used), count in sorted(
                        Counter(
                            (row.isolation.requested, row.isolation.used)
                            for row in items
                            if row.isolation is not None
                        ).items()
                    )
                ],
                tasks=scores,
                categories=category_scores,
            )
        )
    models.sort(key=lambda m: (-m.pass_at_1, m.mean_wall_time_s, m.model))
    return Summary(
        attempts=len(attempts),
        task_ids=sorted(categories),
        task_categories=dict(sorted(categories.items())),
        models=models,
        bootstrap=BootstrapInfo(seed=seed, resamples=resamples, confidence=confidence),
        comparisons=compare_overlapping(
            models, seed=seed, resamples=resamples, confidence=confidence
        ),
    )


def compare_overlapping(
    models: list[ModelSummary], *, seed: int, resamples: int, confidence: float
) -> list[Comparison]:
    """Paired bootstrap for every model pair whose marginal intervals overlap."""
    comparisons: list[Comparison] = []
    model_task_maps = [{s.task_id: s.pass_at_1 for s in m.tasks} for m in models]
    for index, first in enumerate(models):
        a = model_task_maps[index]
        for second_index in range(index + 1, len(models)):
            second = models[second_index]
            (a_low, a_high), (b_low, b_high) = first.pass_at_1_ci, second.pass_at_1_ci
            if a_high < b_low or b_high < a_low:
                continue
            b = model_task_maps[second_index]
            shared = a.keys() & b.keys()
            if not shared:
                continue
            diff, low, high = paired_bootstrap_diff(
                a, b, seed=seed, resamples=resamples, confidence=confidence
            )
            significant = low > 0 or high < 0
            level = f"{confidence:.0%}"
            note = (
                f"Intervals overlap, but the paired {level} interval for the difference "
                f"excludes zero: {first.model} differs from {second.model}."
                if significant
                else f"Intervals overlap and the paired {level} interval for the difference "
                f"includes zero: no reliable difference between {first.model} and "
                f"{second.model} on these {len(shared)} tasks."
            )
            comparisons.append(
                Comparison(
                    model_a=first.model,
                    model_b=second.model,
                    shared_tasks=len(shared),
                    diff=diff,
                    ci_low=low,
                    ci_high=high,
                    significant=significant,
                    note=note,
                )
            )
    return comparisons


def summary_json(summary: Summary) -> str:
    return json.dumps(summary.model_dump(mode="json"), indent=2) + "\n"
