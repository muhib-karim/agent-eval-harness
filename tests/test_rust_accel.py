"""Rust-vs-Python parity, corner-case, provenance, and atomic-write tests."""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from agent_eval import _accel
from agent_eval.engine import atomic_write_text
from agent_eval.isolation import IsolationRecord
from agent_eval.results import (
    Attempt,
    compute_evidence_chain,
    hash_manifest_files,
    load_attempts,
    pass_at_k,
    pass_at_k_batch,
    summarize,
    summarize_jsonl,
    unified_diff_hash,
    validate_jsonl_evidence,
    verify_evidence_chain,
)
from agent_eval.stats import bootstrap_mean_ci, bootstrap_mean_ci_batch, wilson_ci, wilson_ci_batch


def _sample_attempt(index: int, *, task: str = "t1", model: str = "m1") -> Attempt:
    return Attempt(
        attempt_id=f"attempt-{index:06d}",
        model=model,
        runner="mock",
        task_id=task,
        repeat=(index // 3) + 1,
        outcome="pass" if index % 2 == 0 else "fail",
        tests_passed=3 if index % 2 == 0 else 1,
        tests_total=3,
        wall_time_s=0.5 + index * 0.1,
        generation_time_s=0.3,
        grading_time_s=0.2,
        input_tokens=100,
        output_tokens=50,
        cost_usd=0.001,
        artifacts=f"attempts/attempt-{index:06d}",
        category="algorithms",
        isolation=IsolationRecord(requested="local", used="local") if index == 0 else None,
    )


def _assert_interval_lists_close(
    actual: list[tuple[float, float]],
    expected: list[tuple[float, float]],
    *,
    rel: float = 1e-12,
    abs_tol: float = 1e-14,
) -> None:
    assert len(actual) == len(expected)
    for (lo_a, hi_a), (lo_e, hi_e) in zip(actual, expected, strict=True):
        assert lo_a == pytest.approx(lo_e, rel=rel, abs=abs_tol)
        assert hi_a == pytest.approx(hi_e, rel=rel, abs=abs_tol)


def test_pass_at_k_parity_small_and_large(monkeypatch: pytest.MonkeyPatch) -> None:
    cases = [
        (1, 0, 1),
        (1, 1, 1),
        (10, 3, 1),
        (10, 0, 4),
        (10, 3, 4),
        (10, 8, 5),
        (500, 12, 20),
        (600, 300, 295),
        (5000, 400, 300),
        (100_000, 500, 500),
        (10**9, 1, 100),
    ]
    for n, c, k in cases:
        py_val = _accel.py_pass_at_k(n, c, k)
        monkeypatch.setenv("AGENT_EVAL_PURE_PYTHON", "1")
        assert pass_at_k(n, c, k) == pytest.approx(py_val, rel=1e-13, abs=1e-15)
        monkeypatch.delenv("AGENT_EVAL_PURE_PYTHON", raising=False)
        rust_or_py = pass_at_k(n, c, k)
        assert rust_or_py == pytest.approx(py_val, rel=1e-13, abs=1e-15)
        assert 0.0 <= rust_or_py <= 1.0

    direct = -math.expm1(math.fsum(math.log1p(-500 / (100_000 - i)) for i in range(500)))
    assert pass_at_k(100_000, 500, 500) == pytest.approx(direct, rel=1e-13, abs=1e-15)

    batch_py = _accel.py_pass_at_k_batch(cases)
    monkeypatch.setenv("AGENT_EVAL_PURE_PYTHON", "1")
    assert pass_at_k_batch(cases) == pytest.approx(batch_py, rel=1e-13, abs=1e-15)
    monkeypatch.delenv("AGENT_EVAL_PURE_PYTHON", raising=False)
    assert pass_at_k_batch(cases) == pytest.approx(batch_py, rel=1e-13, abs=1e-15)

    for bad in [(0, 0, 1), (5, 6, 1), (5, -1, 1), (5, 1, 0), (5, 1, 6)]:
        with pytest.raises(ValueError):
            pass_at_k(*bad)
        with pytest.raises(ValueError):
            pass_at_k_batch([bad])
        with pytest.raises(ValueError):
            _accel.py_pass_at_k(*bad)


def test_bootstrap_mt19937_parity(monkeypatch: pytest.MonkeyPatch) -> None:
    values = [0.0, 1.0, 1.0, 0.5, 1 / 3, 0.0, 1.0, 2 / 3, 0.25, 0.75]
    for seed in (0, 7, 20261021, -42, 2**40 + 13):
        py_ci = _accel.py_bootstrap_mean_ci(values, seed, 400, 0.95)
        monkeypatch.setenv("AGENT_EVAL_PURE_PYTHON", "1")
        assert bootstrap_mean_ci(values, seed=seed, resamples=400) == pytest.approx(
            py_ci, rel=1e-12, abs=1e-14
        )
        monkeypatch.delenv("AGENT_EVAL_PURE_PYTHON", raising=False)
        active_ci = bootstrap_mean_ci(values, seed=seed, resamples=400)
        assert active_ci == pytest.approx(py_ci, rel=1e-12, abs=1e-14)

    series = [values, [0.0, 0.0, 1.0, 1.0], [0.5, 0.5, 0.5]]
    py_batch = _accel.py_bootstrap_mean_ci_batch(series, 99, 200, 0.9)
    monkeypatch.setenv("AGENT_EVAL_PURE_PYTHON", "1")
    _assert_interval_lists_close(
        bootstrap_mean_ci_batch(series, seed=99, resamples=200, confidence=0.9), py_batch
    )
    monkeypatch.delenv("AGENT_EVAL_PURE_PYTHON", raising=False)
    _assert_interval_lists_close(
        bootstrap_mean_ci_batch(series, seed=99, resamples=200, confidence=0.9), py_batch
    )

    for bad_args in [
        ([], 1, 10, 0.95),
        ([1.0], 1, 0, 0.95),
        ([1.0], 1, 10, 0.0),
        ([1.0], 1, 10, 1.0),
    ]:
        vals, s, r, c = bad_args
        with pytest.raises(ValueError):
            _accel.py_bootstrap_mean_ci(vals, s, r, c)
        with pytest.raises(ValueError):
            bootstrap_mean_ci(vals, seed=s, resamples=r, confidence=c)
    with pytest.raises(ValueError):
        bootstrap_mean_ci_batch([values], resamples=0)
    with pytest.raises(ValueError):
        bootstrap_mean_ci_batch([values], confidence=1.0)


def test_wilson_ci_parity_and_tails(monkeypatch: pytest.MonkeyPatch) -> None:
    pairs = [(0, 1), (1, 1), (0, 20), (20, 20), (50, 100), (1, 10_000), (9999, 10_000)]
    for conf in (0.5, 0.95, 0.99, 0.999):
        py_batch = _accel.py_wilson_ci_batch(pairs, conf)
        monkeypatch.setenv("AGENT_EVAL_PURE_PYTHON", "1")
        _assert_interval_lists_close(
            wilson_ci_batch(pairs, confidence=conf), py_batch, rel=1e-12, abs_tol=1e-15
        )
        monkeypatch.delenv("AGENT_EVAL_PURE_PYTHON", raising=False)
        active_batch = wilson_ci_batch(pairs, confidence=conf)
        _assert_interval_lists_close(active_batch, py_batch, rel=1e-12, abs_tol=1e-15)
        for (passed, total), (lo, hi) in zip(pairs, active_batch, strict=True):
            single = wilson_ci(passed, total, confidence=conf)
            assert single == pytest.approx((lo, hi), rel=1e-12, abs=1e-15)
            assert 0.0 <= lo <= passed / total <= hi <= 1.0

    assert _accel._py_norm_ppf(0.01) == pytest.approx(-_accel._py_norm_ppf(0.99), rel=1e-9)
    with pytest.raises(ValueError):
        _accel._py_norm_ppf(0.0)
    with pytest.raises(ValueError):
        _accel.py_wilson_ci(2, 1, 0.95)
    with pytest.raises(ValueError):
        _accel.py_wilson_ci(0, 1, 1.0)
    with pytest.raises(ValueError):
        wilson_ci(0, 0)
    with pytest.raises(ValueError):
        wilson_ci(-1, 5)
    with pytest.raises(ValueError):
        wilson_ci_batch([(2, 1)])


def test_jsonl_summarize_validate_and_chain_parity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rows = [_sample_attempt(i, task=f"t{i % 3}", model=f"m{i % 2}") for i in range(18)]
    path = tmp_path / "results.jsonl"
    path.write_text("\n".join(r.model_dump_json() for r in rows) + "\n\n", encoding="utf-8")

    monkeypatch.setenv("AGENT_EVAL_PURE_PYTHON", "1")
    py_loaded = load_attempts(path)
    py_count = validate_jsonl_evidence(path)
    py_summary = summarize_jsonl(path, (1, 2), seed=7, resamples=300)
    py_direct = summarize(py_loaded, (1, 2), seed=7, resamples=300)
    py_chain = compute_evidence_chain(path)
    assert py_summary == py_direct
    assert py_count == 18
    assert verify_evidence_chain(path, py_chain[1])

    monkeypatch.delenv("AGENT_EVAL_PURE_PYTHON", raising=False)
    active_count = validate_jsonl_evidence(path)
    active_summary = summarize_jsonl(path, (1, 2), seed=7, resamples=300)
    active_chain = compute_evidence_chain(path)
    assert active_count == 18
    assert active_summary.attempts == py_summary.attempts
    assert active_summary.task_ids == py_summary.task_ids
    assert active_summary.task_categories == py_summary.task_categories
    assert len(active_summary.models) == len(py_summary.models)
    for m_act, m_py in zip(active_summary.models, py_summary.models, strict=True):
        assert m_act.model == m_py.model
        assert m_act.attempts == m_py.attempts
        assert m_act.passed == m_py.passed
        assert m_act.outcomes == m_py.outcomes
        assert m_act.pass_at_1 == pytest.approx(m_py.pass_at_1, rel=1e-13)
        assert m_act.pass_at_k == pytest.approx(m_py.pass_at_k, rel=1e-13)
        assert m_act.pass_at_1_ci == pytest.approx(m_py.pass_at_1_ci, rel=1e-12)
        assert m_act.mean_wall_time_s == pytest.approx(m_py.mean_wall_time_s, rel=1e-13)
        assert m_act.median_wall_time_s == pytest.approx(m_py.median_wall_time_s, rel=1e-13)
        assert m_act.cost_usd == pytest.approx(m_py.cost_usd, rel=1e-13)
        assert m_act.tasks == m_py.tasks
        assert m_act.categories == m_py.categories
        assert m_act.isolation == m_py.isolation
    assert active_chain == py_chain
    assert verify_evidence_chain(path, active_chain[1])
    assert not verify_evidence_chain(path, "0" * 64)

    with pytest.raises(ValueError):
        summarize_jsonl(path, (0,))

    # Tampering one character invalidates chain
    tampered = tmp_path / "tampered.jsonl"
    tampered.write_text(
        path.read_text(encoding="utf-8").replace('"pass"', '"fail"', 1), encoding="utf-8"
    )
    assert not verify_evidence_chain(tampered, active_chain[1])


def test_manifest_hashing_and_unified_diff_parity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    files = []
    for i in range(4):
        p = tmp_path / f"f{i}.txt"
        p.write_text(f"payload-{i}\n" * (i + 1), encoding="utf-8")
        files.append(p)
    assert hash_manifest_files([]) == {}
    monkeypatch.setenv("AGENT_EVAL_PURE_PYTHON", "1")
    py_hashes = hash_manifest_files(files)
    monkeypatch.delenv("AGENT_EVAL_PURE_PYTHON", raising=False)
    active_hashes = hash_manifest_files(files)
    assert active_hashes == py_hashes

    diff_pairs = [
        ("a\nb\nc\n", "a\nb\nc\n"),
        ("", "x\ny\n"),
        ("x\ny\n", ""),
        ("a\nb\nc\nd\n", "a\nx\nc\ny\nz\n"),
        ("head\n1\n2\n3\ntail\n", "head\n1\n9\n3\n4\ntail\n"),
        ("x\ny\nz\n", "p\nq\nr\n"),
    ]
    for old_text, new_text in diff_pairs:
        monkeypatch.setenv("AGENT_EVAL_PURE_PYTHON", "1")
        py_diff = unified_diff_hash(old_text, new_text)
        monkeypatch.delenv("AGENT_EVAL_PURE_PYTHON", raising=False)
        active_diff = unified_diff_hash(old_text, new_text)
        assert active_diff == py_diff
        assert len(active_diff[0]) == 64


def test_atomic_write_text_replaces_and_cleans_up_on_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "nested" / "report.json"
    atomic_write_text(target, '{"ok": true}\n')
    assert target.read_text(encoding="utf-8") == '{"ok": true}\n'
    assert len(list(target.parent.iterdir())) == 1

    def boom(_src: Path, _dst: Path) -> None:
        raise OSError("simulated disk error")

    monkeypatch.setattr("agent_eval.engine.os.replace", boom)
    with pytest.raises(OSError, match="simulated disk error"):
        atomic_write_text(target, '{"corrupt": true}\n')
    assert target.read_text(encoding="utf-8") == '{"ok": true}\n'
    assert len(list(target.parent.iterdir())) == 1
    assert not math.isnan(pass_at_k(10, 5, 2))
