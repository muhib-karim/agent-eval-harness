"""Reproducible BEFORE (pure Python) vs AFTER (Rust `eval_fast`) benchmark."""

from __future__ import annotations

import json
import os
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

from agent_eval import _accel
from agent_eval.results import (
    Attempt,
    compute_evidence_chain,
    hash_manifest_files,
    pass_at_k_batch,
    summarize_jsonl,
    unified_diff_hash,
    validate_jsonl_evidence,
)
from agent_eval.stats import bootstrap_mean_ci_batch, wilson_ci_batch


def _bench(fn: Callable[[], object], repeats: int = 3) -> float:
    fn()  # warmup
    times = []
    for _ in range(repeats):
        t0 = time.perf_counter()
        fn()
        times.append(time.perf_counter() - t0)
    return min(times) * 1000.0


def main() -> None:
    if not _accel.using_rust():
        raise SystemExit("eval_fast Rust extension is not installed/active")

    with tempfile.TemporaryDirectory(prefix="agent-eval-bench-") as tmp:
        root = Path(tmp)
        jsonl_path = root / "results.jsonl"
        rows = []
        for i in range(20_000):
            row = Attempt(
                attempt_id=f"attempt-{i:06d}",
                model=f"model-{(i // 200) % 10}",
                runner="openai",
                task_id=f"task-{i % 200}",
                repeat=(i // 2000) + 1,
                outcome="pass" if (i * 7) % 10 < 7 else "fail",
                tests_passed=10 if (i * 7) % 10 < 7 else 4,
                tests_total=10,
                wall_time_s=1.25 + (i % 50) * 0.05,
                generation_time_s=1.0,
                grading_time_s=0.25,
                input_tokens=1200 + (i % 300),
                output_tokens=600 + (i % 200),
                cost_usd=0.0042,
                artifacts=f"attempts/attempt-{i:06d}",
                category=("algorithms", "parsing", "stateful", "bug-fix")[i % 4],
            )
            rows.append(row.model_dump_json())
        jsonl_path.write_text("\n".join(rows) + "\n", encoding="utf-8")

        manifest_files = []
        payload = ("# task spec and hidden test fixture line\n" * 1600).encode("utf-8")
        for i in range(128):
            p = root / f"task_{i:03d}.py"
            p.write_bytes(payload + f"# {i}\n".encode())
            manifest_files.append(p)

        triples = [(10_000, 100 + (i % 500), 50 + (i % 400)) for i in range(50_000)]
        boot_series = [[((i + j * 13) % 10) / 10.0 for j in range(100)] for i in range(16)]
        wilson_pairs = [(i % 101, 100) for i in range(100_000)]
        old_doc = "\n".join(f"line_{i:04d} = value_{i}" for i in range(1500))
        new_doc = "\n".join(
            f"line_{i:04d} = changed_{i}" if i % 25 == 0 else f"line_{i:04d} = value_{i}"
            for i in range(1500)
        )

        workloads: list[tuple[str, Callable[[], object]]] = [
            (
                "JSONL strict validate (20,000 attempts)",
                lambda: validate_jsonl_evidence(jsonl_path),
            ),
            (
                "JSONL end-to-end summarize (20,000 attempts)",
                lambda: summarize_jsonl(jsonl_path, (1, 2, 5, 10), seed=20261021, resamples=2000),
            ),
            ("SHA-256 evidence chain (20,000 lines)", lambda: compute_evidence_chain(jsonl_path)),
            (
                "Bootstrap CI batch (16 models x 100 tasks x 2,000)",
                lambda: bootstrap_mean_ci_batch(boot_series, seed=20261021, resamples=2000),
            ),
            ("Unbiased pass@k batch (50,000 large n/k)", lambda: pass_at_k_batch(triples)),
            ("Wilson score CI batch (100,000 intervals)", lambda: wilson_ci_batch(wilson_pairs)),
            (
                "Parallel manifest SHA-256 (128 x 64 KB files)",
                lambda: hash_manifest_files(manifest_files),
            ),
            (
                "Canonical Myers diff hash (1,500 lines, 60 edits)",
                lambda: unified_diff_hash(old_doc, new_doc),
            ),
        ]

        results = []
        print(f"{'Workload':52s} | {'Python (ms)':>11s} | {'Rust (ms)':>10s} | {'Speedup':>8s}")
        print("-" * 90)
        for label, fn in workloads:
            os.environ["AGENT_EVAL_PURE_PYTHON"] = "1"
            py_ms = _bench(fn)
            os.environ.pop("AGENT_EVAL_PURE_PYTHON", None)
            rs_ms = _bench(fn)
            speedup = py_ms / rs_ms if rs_ms > 0 else float("inf")
            results.append(
                {
                    "workload": label,
                    "python_ms": round(py_ms, 2),
                    "rust_ms": round(rs_ms, 2),
                    "speedup": round(speedup, 2),
                }
            )
            print(f"{label:52s} | {py_ms:11.2f} | {rs_ms:10.2f} | {speedup:7.1f}x")
        print("\nBENCH_JSON=" + json.dumps(results))


if __name__ == "__main__":
    main()
