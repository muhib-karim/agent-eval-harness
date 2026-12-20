# agent-eval-harness 1.4.0

Released 2026-12-21. Full list of changes: [CHANGELOG.md](CHANGELOG.md#140---2026-12-21).

1.4.0 delivers the roadmap: container-per-attempt isolation, retry with backoff, versioned cost
estimates, patch-graded repository tasks and the first TypeScript/Node tasks. The suite grows
from 16 single-module Python tasks to 22 tasks in six categories, with 357 hidden tests.

## Highlights

- **Container-per-attempt isolation.** `agent-eval run --isolation docker` (or an `isolation:`
  block) runs the `cli` agent command and the hidden-test grading in a fresh container: no
  network by default, memory/CPU/PID limits, a read-only root filesystem, a writable workdir at
  `/work`, a `/tmp` tmpfs, dropped capabilities and `no-new-privileges`. Each command is
  `docker create` then `docker start --attach`, always removed afterwards; a per-run label
  sweep finds leftovers. If docker is unavailable the run stops with exit code 2;
  `--allow-local-fallback` opts into the local runner with a warning recorded on every attempt
  and flagged in the reports.
- **Retry with backoff.** The `openai` and `anthropic` runners retry transient provider errors
  (HTTP 408, 409, 425, 429, 500, 502, 503, 504, 529 and dropped connections) with full-jitter
  exponential backoff, a configurable cap and `Retry-After` support. Every retry is recorded on
  the attempt as `retries` and `retry_reasons`; `timeout_s` bounds the whole generation.
- **Cost estimates, kept separate.** `--pricing pricing/2026-10.yaml` adds an
  **Estimated cost (USD, estimated)** column computed from versioned list prices and
  provider-reported token counts. It is never mixed with the provider-reported **Cost (USD)**
  column; models without a price or attempts with unknown tokens show `unknown`.
- **Patch-graded repository tasks.** `kind: repo` tasks ship a `repo/` snapshot and hidden
  tests. The agent edits the snapshot (CLI agents in place, HTTP models return a unified diff);
  the grader computes the agent's diff, applies it to a clean copy of the snapshot, copies the
  hidden tests in and runs them. Diffs are handled in pure Python (no git needed); ignored
  paths, `..`, absolute paths, symlinks and renames are rejected. Three example tasks:
  `repo_inventory`, `repo_markdown_tables`, `repo_date_ranges`.
- **First TypeScript/Node tasks.** `tasks-ts/` holds three repository tasks graded with
  `npm test` (Node's test runner with the TAP reporter): `ts_slugify`, `ts_query_string`,
  `ts_lru_cache`. The snapshot's `package.json` is restored before grading; hidden `*.test.ts`
  files are copied in after the diff. An npm preflight stops the run before generation when
  npm is missing. Node.js 24+ is required.
- **Optional native Rust accelerator** (`rust/eval_fast/`, PyO3 + Rayon) with a parity-tested
  pure-Python fallback: faster evidence validation, summarization, pass@k, bootstrap intervals,
  hashing and diff fingerprints.

## Tasks

| Category | Tasks | Hidden tests |
| --- | ---: | ---: |
| algorithms | 4 | 75 |
| parsing | 4 | 100 |
| stateful | 4 | 56 |
| bug-fix | 4 | 48 |
| repository (Python) | 3 | 43 |
| typescript | 3 | 35 |
| **Total** | **22** | **357** |

The 16 original tasks, their prompts, hidden tests and reference solutions are unchanged, so
the committed measured runs under `results/` remain verifiable.

## Upgrade notes

- **Results JSONL:** attempts gain optional `isolation` (`requested`, `used`, `warning`),
  `retries` and `retry_reasons`. Additive; older files load, resume and report, and
  `schema_version` stays `"1.0"`.
- **Summary JSON:** `summary.json` / `report --format json` gain `pricing`, per-model
  `estimated_cost_usd` and `estimated_cost_attempts`, and per-model `retries` and `isolation`.
- **New task kinds:** `task.yaml` gains `kind: module|repo`, `language: python|typescript`
  and `repo:`; module tasks are unchanged. Repository tasks have no `entrypoint`; their
  reference is a patch (`<task_id>.patch`).
- **New artifacts:** repository attempts save `attempts/<id>/agent.patch` instead of
  `solution.py`.
- **TypeScript tasks need Node.js 24+ and npm** (for `npm test`); the bundled Docker image
  does not install Node, so runs including them stop at the npm preflight under docker
  isolation unless the image provides npm.
- **CLI flags:** `--pricing FILE` (run and report), `--isolation`, `--max-retries`,
  `--allow-local-fallback`, `--force`, `compare-context`.

## Install

```sh
pip install "agent-eval-harness[grade] @ https://github.com/muhib-karim/agent-eval-harness/releases/download/v1.4.0/agent_eval_harness-1.4.0-py3-none-any.whl"
```

The `grade` extra installs pytest, which grading needs. Check the wheel against
`SHA256SUMS.txt` on the release page. To run the offline demos, use a checkout:

```sh
git clone https://github.com/muhib-karim/agent-eval-harness && cd agent-eval-harness
pip install '.[grade]' && agent-eval run examples/mock-demo.yaml --out runs/demo
agent-eval run examples/mock-demo-ts.yaml --out runs/demo-ts   # Node.js 24+
```
