"""Optional Rust native accelerator (`eval_fast`) with 100% parity pure-Python fallback.

Set ``AGENT_EVAL_PURE_PYTHON=1`` to force the pure-Python backend for parity checks or debugging.
"""

from __future__ import annotations

import hashlib
import importlib
import math
import os
import random
import statistics
from collections.abc import Sequence
from pathlib import Path
from typing import Any

_eval_fast: Any
try:
    _eval_fast = importlib.import_module("eval_fast")
except ImportError:
    _eval_fast = None

_DIRECT_PRODUCT_THRESHOLD = 256
_HASH_CHUNK_BYTES = 65_536


def using_rust() -> bool:
    """Return True when the compiled Rust ``eval_fast`` module is active."""
    return _eval_fast is not None and os.environ.get("AGENT_EVAL_PURE_PYTHON") != "1"


def _py_stirling_remainder(z: float) -> float:
    shift = 0.0
    orig = z
    while z < 12.0:
        shift -= math.log(z)
        z += 1.0
    inv = 1.0 / z
    inv2 = inv * inv
    asymp = inv * (
        1.0 / 12.0
        + inv2
        * (-1.0 / 360.0 + inv2 * (1.0 / 1260.0 + inv2 * (-1.0 / 1680.0 + inv2 * (1.0 / 1188.0))))
    )
    if shift == 0.0:
        return asymp
    ln_g_orig = (z - 0.5) * math.log(z) - z + asymp + shift
    return ln_g_orig - (orig - 0.5) * math.log(orig) + orig


def py_pass_at_k(n: int, c: int, k: int) -> float:
    """Pure-Python unbiased pass@k with O(1) log-gamma for large n/k."""
    if not 0 <= c <= n or not 1 <= k <= n:
        raise ValueError("require 0 <= c <= n and 1 <= k <= n")
    if k == 1:
        return c / n
    if c == 0:
        return 0.0
    if n - c < k:
        return 1.0
    if min(c, k) <= _DIRECT_PRODUCT_THRESHOLD:
        steps, num = (k, c) if k <= c else (c, k)
        log_fail = math.fsum(math.log1p(-num / (n - i)) for i in range(steps))
    else:
        a = n - c + 1.0
        b = n - k + 1.0
        c_den = n + 1.0
        d = n - c - k + 1.0
        log_fail = (
            (a - 0.5) * math.log1p(-c / c_den)
            + (b - 0.5) * math.log1p(-k / c_den)
            - (d - 0.5) * math.log1p(-(c + k) / c_den)
            + _py_stirling_remainder(a)
            + _py_stirling_remainder(b)
            - _py_stirling_remainder(c_den)
            - _py_stirling_remainder(d)
        )
    return min(1.0, max(0.0, -math.expm1(log_fail)))


def fast_pass_at_k(n: int, c: int, k: int) -> float:
    if using_rust():
        return float(_eval_fast.pass_at_k(n, c, k))
    return py_pass_at_k(n, c, k)


def py_pass_at_k_batch(triples: Sequence[tuple[int, int, int]]) -> list[float]:
    return [py_pass_at_k(n, c, k) for n, c, k in triples]


def fast_pass_at_k_batch(triples: Sequence[tuple[int, int, int]]) -> list[float]:
    if using_rust():
        return list(
            _eval_fast.pass_at_k_batch(triples if isinstance(triples, list) else list(triples))
        )
    return py_pass_at_k_batch(triples)


def _py_percentile(sorted_values: Sequence[float], q: float) -> float:
    position = q * (len(sorted_values) - 1)
    low = int(position)
    high = min(low + 1, len(sorted_values) - 1)
    return sorted_values[low] + (sorted_values[high] - sorted_values[low]) * (position - low)


def py_bootstrap_mean_ci(
    values: Sequence[float], seed: int, resamples: int, confidence: float
) -> tuple[float, float]:
    if resamples < 1:
        raise ValueError("resamples must be positive")
    if not 0 < confidence < 1:
        raise ValueError("confidence must be between 0 and 1")
    if not values:
        raise ValueError("need at least one value")
    first = values[0]
    if all(v == first for v in values):
        return first, first
    rng = random.Random(seed)
    n = len(values)
    means = sorted(statistics.fmean(rng.choices(values, k=n)) for _ in range(resamples))
    tail = (1 - confidence) / 2
    return _py_percentile(means, tail), _py_percentile(means, 1 - tail)


def fast_bootstrap_mean_ci(
    values: Sequence[float], seed: int, resamples: int, confidence: float
) -> tuple[float, float]:
    if using_rust():
        lo, hi = _eval_fast.bootstrap_mean_ci(
            values if isinstance(values, list) else list(values), seed, resamples, confidence
        )
        return float(lo), float(hi)
    return py_bootstrap_mean_ci(values, seed, resamples, confidence)


def py_bootstrap_mean_ci_batch(
    series: Sequence[Sequence[float]], seed: int, resamples: int, confidence: float
) -> list[tuple[float, float]]:
    return [py_bootstrap_mean_ci(vals, seed, resamples, confidence) for vals in series]


def fast_bootstrap_mean_ci_batch(
    series: Sequence[Sequence[float]], seed: int, resamples: int, confidence: float
) -> list[tuple[float, float]]:
    if using_rust():
        return [
            (float(lo), float(hi))
            for lo, hi in _eval_fast.bootstrap_mean_ci_batch(
                [vals if isinstance(vals, list) else list(vals) for vals in series],
                seed,
                resamples,
                confidence,
            )
        ]
    return py_bootstrap_mean_ci_batch(series, seed, resamples, confidence)


def _py_norm_ppf(p: float) -> float:
    if not 0 < p < 1:
        raise ValueError("probability must be strictly between 0 and 1")
    a = (
        -3.969683028665376e1,
        2.209460984245205e2,
        -2.759285104469687e2,
        1.38357751867269e2,
        -3.066479806614716e1,
        2.506628277459239,
    )
    b = (
        -5.447609879822406e1,
        1.615858368580409e2,
        -1.556989798598866e2,
        6.680131188771972e1,
        -1.328068155288572e1,
    )
    c = (
        -7.784894002430293e-3,
        -3.223964580411365e-1,
        -2.400758277161838,
        -2.549732539343734,
        4.374664141464968,
        2.938163982698783,
    )
    d = (
        7.784695709041462e-3,
        3.224671290700398e-1,
        2.445134137142996,
        3.754408661907416,
    )
    p_low = 0.02425
    if p < p_low:
        q = math.sqrt(-2.0 * math.log(p))
        return (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / (
            (((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0
        )
    if p <= 1.0 - p_low:
        q = p - 0.5
        r = q * q
        return (
            (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5])
            * q
            / (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1.0)
        )
    q = math.sqrt(-2.0 * math.log(1.0 - p))
    return -(((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / (
        (((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0
    )


def py_wilson_ci(passed: int, total: int, confidence: float) -> tuple[float, float]:
    if total < 1 or not 0 <= passed <= total:
        raise ValueError("require 0 <= passed <= total and total >= 1")
    if not 0 < confidence < 1:
        raise ValueError("confidence must be between 0 and 1")
    z = _py_norm_ppf(0.5 + confidence / 2.0)
    p = passed / total
    z2 = z * z
    denom = 1.0 + z2 / total
    center = p + z2 / (2.0 * total)
    margin = z * math.sqrt((p * (1.0 - p) / total) + z2 / (4.0 * total * total))
    lo = 0.0 if passed == 0 else max(0.0, min(1.0, (center - margin) / denom))
    hi = 1.0 if passed == total else max(0.0, min(1.0, (center + margin) / denom))
    return lo, hi


def fast_wilson_ci(passed: int, total: int, confidence: float) -> tuple[float, float]:
    if using_rust():
        lo, hi = _eval_fast.wilson_ci(passed, total, confidence)
        return float(lo), float(hi)
    return py_wilson_ci(passed, total, confidence)


def py_wilson_ci_batch(
    pairs: Sequence[tuple[int, int]], confidence: float
) -> list[tuple[float, float]]:
    return [py_wilson_ci(passed, total, confidence) for passed, total in pairs]


def fast_wilson_ci_batch(
    pairs: Sequence[tuple[int, int]], confidence: float
) -> list[tuple[float, float]]:
    if using_rust():
        return list(
            _eval_fast.wilson_ci_batch(
                pairs if isinstance(pairs, list) else list(pairs), confidence
            )
        )
    return py_wilson_ci_batch(pairs, confidence)


def py_compute_evidence_chain(path: Path) -> tuple[int, str]:
    """Compute chained SHA-256 over non-empty JSONL evidence lines."""
    count = 0
    prev = "0" * 64
    with path.open(encoding="utf-8") as stream:
        for raw_line in stream:
            trimmed = raw_line.strip()
            if not trimmed:
                continue
            hasher = hashlib.sha256()
            hasher.update(prev.encode("ascii"))
            hasher.update(b"\n")
            hasher.update(trimmed.encode("utf-8"))
            prev = hasher.hexdigest()
            count += 1
    return count, prev


def fast_compute_evidence_chain(path: Path) -> tuple[int, str]:
    if using_rust():
        with path.open("rb"):
            pass
        count, digest = _eval_fast.compute_evidence_chain(str(path))
        return int(count), str(digest)
    return py_compute_evidence_chain(path)


def _py_hash_file(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(_HASH_CHUNK_BYTES):
            hasher.update(chunk)
    return hasher.hexdigest()


def py_hash_files(paths: Sequence[Path]) -> dict[str, str]:
    return {str(p): _py_hash_file(p) for p in paths}


def fast_hash_files(paths: Sequence[Path]) -> dict[str, str]:
    if using_rust() and paths:
        return dict(_eval_fast.hash_files_parallel([str(p) for p in paths]))
    return py_hash_files(paths)


def py_unified_diff_hash(old_text: str, new_text: str) -> tuple[str, int, int, int]:
    """Deterministic Myers shortest-edit-script diff + canonical SHA-256 fingerprint."""
    old_lines = old_text.splitlines()
    new_lines = new_text.splitlines()
    min_len = min(len(old_lines), len(new_lines))
    prefix = 0
    while prefix < min_len and old_lines[prefix] == new_lines[prefix]:
        prefix += 1
    suffix = 0
    while (
        suffix < min_len - prefix
        and old_lines[len(old_lines) - 1 - suffix] == new_lines[len(new_lines) - 1 - suffix]
    ):
        suffix += 1

    a = old_lines[prefix : len(old_lines) - suffix]
    b = new_lines[prefix : len(new_lines) - suffix]
    n, m = len(a), len(b)

    hasher = hashlib.sha256()
    for line in old_lines[:prefix]:
        hasher.update(b"=" + line.encode("utf-8") + b"\n")

    added = 0
    removed = 0
    unchanged = prefix + suffix

    if n == 0:
        for line in b:
            hasher.update(b"+" + line.encode("utf-8") + b"\n")
        added = m
    elif m == 0:
        for line in a:
            hasher.update(b"-" + line.encode("utf-8") + b"\n")
        removed = n
    else:
        max_d = n + m
        offset = max_d
        v = [0] * (2 * max_d + 1)
        trace: list[list[int]] = []
        final_d = max_d
        for d in range(max_d + 1):
            trace.append(v.copy())
            found = False
            for k in range(-d, d + 1, 2):
                idx = k + offset
                x = (
                    v[idx + 1]
                    if k == -d or (k != d and v[idx - 1] < v[idx + 1])
                    else v[idx - 1] + 1
                )
                y = x - k
                while x < n and y < m and a[x] == b[y]:
                    x += 1
                    y += 1
                v[idx] = x
                if x >= n and y >= m:
                    final_d = d
                    found = True
                    break
            if found:
                break

        ops: list[tuple[int, int]] = []
        x, y = n, m
        for d in range(final_d, 0, -1):
            v_prev = trace[d]
            k = x - y
            idx = k + offset
            prev_k = k + 1 if k == -d or (k != d and v_prev[idx - 1] < v_prev[idx + 1]) else k - 1
            prev_x = v_prev[prev_k + offset]
            prev_y = prev_x - prev_k
            while x > prev_x and y > prev_y:
                x -= 1
                y -= 1
                ops.append((0, x))
            if x == prev_x:
                y -= 1
                ops.append((1, y))
            else:
                x -= 1
                ops.append((2, x))
        while x > 0 and y > 0:
            x -= 1
            y -= 1
            ops.append((0, x))

        for op, idx in reversed(ops):
            if op == 0:
                hasher.update(b"=" + a[idx].encode("utf-8") + b"\n")
                unchanged += 1
            elif op == 1:
                hasher.update(b"+" + b[idx].encode("utf-8") + b"\n")
                added += 1
            else:
                hasher.update(b"-" + a[idx].encode("utf-8") + b"\n")
                removed += 1

    for line in old_lines[len(old_lines) - suffix :]:
        hasher.update(b"=" + line.encode("utf-8") + b"\n")

    return hasher.hexdigest(), added, removed, unchanged


def fast_unified_diff_hash(old_text: str, new_text: str) -> tuple[str, int, int, int]:
    if using_rust():
        digest, added, removed, unchanged = _eval_fast.unified_diff_hash(old_text, new_text)
        return str(digest), int(added), int(removed), int(unchanged)
    return py_unified_diff_hash(old_text, new_text)


def fast_validate_jsonl_file(path: Path) -> int | None:
    """Validate a JSONL evidence log in Rust and return record count, or None in Python mode."""
    if not using_rust():
        return None
    with path.open("rb"):
        pass
    return int(_eval_fast.validate_jsonl_file(str(path)))


def fast_aggregate_jsonl_file(
    path: Path,
) -> tuple[int, list[tuple[str, str]], list[tuple[tuple[Any, ...], tuple[Any, ...]]]] | None:
    """Aggregate a JSONL evidence log end-to-end in Rust, or None in pure-Python mode."""
    if not using_rust():
        return None
    with path.open("rb"):
        pass
    result: tuple[int, list[tuple[str, str]], list[tuple[tuple[Any, ...], tuple[Any, ...]]]] = (
        _eval_fast.aggregate_jsonl_file(str(path))
    )
    return result
