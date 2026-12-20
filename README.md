<p align="center"><img src="docs/assets/brand/banner.png" alt="agent-eval-harness: compare coding models and agent CLIs on the same tasks" width="100%"></p>

<!-- vet-brand-kit:start -->
<p align="center">
  <img src="docs/assets/brand/logo.svg" alt="Agent Eval Harness logo" width="60" height="60">
</p>

<p align="center">
  <a href="https://muhib-karim.github.io/agent-eval-harness/"><img src="docs/assets/brand/btn-site.svg" alt="Live Report Site"></a>
  <a href="#quickstart"><img src="docs/assets/brand/btn-quickstart.svg" alt="Quickstart"></a>
  <a href="#architecture"><img src="docs/assets/brand/btn-architecture.svg" alt="Architecture"></a>
  <a href="SECURITY.md"><img src="docs/assets/brand/btn-security.svg" alt="Security"></a>
</p>
<!-- vet-brand-kit:end -->


<p align="center"><b>Compare coding models and agent CLIs on the same tasks, graded by tests they never see.</b></p>

<p align="center">
  <a href="https://github.com/muhib-karim/agent-eval-harness/actions/workflows/ci.yml"><img src="https://github.com/muhib-karim/agent-eval-harness/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="https://github.com/muhib-karim/agent-eval-harness/actions/workflows/codeql.yml"><img src="https://github.com/muhib-karim/agent-eval-harness/actions/workflows/codeql.yml/badge.svg" alt="CodeQL"></a>
  <a href="https://github.com/muhib-karim/agent-eval-harness/actions/workflows/ci.yml"><img src="https://img.shields.io/badge/coverage%20gate-95%25-brightgreen.svg" alt="Coverage gate: CI fails under 95% branch coverage"></a>
  <a href="https://github.com/muhib-karim/agent-eval-harness/releases"><img src="https://img.shields.io/github/v/release/muhib-karim/agent-eval-harness" alt="Release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/muhib-karim/agent-eval-harness" alt="License: MIT"></a>
  <a href="https://github.com/muhib-karim/agent-eval-harness/actions/workflows/ci.yml"><img src="https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13%20%7C%203.14-blue.svg" alt="Python 3.11 | 3.12 | 3.13 | 3.14"></a>
  <a href="https://muhib-karim.github.io/agent-eval-harness/"><img src="https://img.shields.io/badge/results-measured%2021%20Oct%202026-brightgreen.svg" alt="Measured results, 21 Oct 2026"></a>
  <a href="https://github.com/muhib-karim/agent-eval-harness/releases"><img src="https://img.shields.io/github/downloads/muhib-karim/agent-eval-harness/total?style=for-the-badge&color=22C55E&label=Total%20Downloads" alt="Total Downloads"></a>
  <a href="https://github.com/muhib-karim/agent-eval-harness/stargazers"><img src="https://img.shields.io/github/stars/muhib-karim/agent-eval-harness?style=for-the-badge&color=FBBF24&label=Stars" alt="GitHub Stars"></a>
  <a href="https://github.com/muhib-karim/agent-eval-harness/network/members"><img src="https://img.shields.io/github/forks/muhib-karim/agent-eval-harness?style=for-the-badge&color=38BDF8&label=Forks" alt="GitHub Forks"></a>
  <a href="https://buymeacoffee.com/muhib.karim"><img src="https://img.shields.io/badge/Buy%20Me%20a%20Coffee-Support-FFDD00?style=for-the-badge&logo=buymeacoffee&logoColor=071222&labelColor=0B192E" alt="Buy Me a Coffee"></a>
</p>

# agent-eval-harness

A CLI and Python library for comparing coding models and coding-agent commands on the same
tasks. Each attempt writes a Python module. The harness then grades it against pytest files the
model never saw, keeps the evidence (raw output, generated source, test log, a JSONL record), and
reports pass@k with bootstrap confidence intervals.

**Latest measured run (21 October 2026):** six models × 16 tasks × three repeats, 288 graded
attempts through the harness's HTTP runners. pass@1 ranges from 66.7% to 100%; three models
solve every attempt ([results](#measured-results), [methodology](results/2026-10-21-measured/METHODOLOGY.md),
[live report](https://muhib-karim.github.io/agent-eval-harness/),
[raw attempts](results/2026-10-21-measured/)). The 17 October run is kept as
[history](#earlier-run-17-october-2026).


<!-- vet-poster:start -->
<p align="center">
  <img src="docs/assets/brand/poster.png" alt="Agent Eval Harness architecture overview" width="100%">
</p>
<!-- vet-poster:end -->

## Contents

[Showcase](#showcase) · [Why it exists](#why-it-exists) · [Quickstart](#quickstart) ·
[Usage](#usage) · [Isolation](#isolation) · [Retries](#retries) ·
[Task catalogue](#task-catalogue) ·
[Architecture](#architecture) · [Measured results](#measured-results) ·
[Design decisions](#design-decisions) · [Limitations](#limitations) · [Roadmap](#roadmap) ·
[Development](#development) · [Citation](#citation)

## Showcase

The HTML report for the 21 October 2026 run, rendered headless at 1280 px. It is one
self-contained file: a sortable leaderboard (keyboard-operable, a plain table without
JavaScript), per-model 95% bootstrap intervals, paired comparisons where intervals overlap, a
per-category heatmap with the number in every cell, and `unknown` wherever the provider did not
report usage. It has a dark mode and a 375 px layout. The live version is the
[project site](https://muhib-karim.github.io/agent-eval-harness/).

![HTML report of the 21 October 2026 measured run](docs/assets/report-2026-10-21.png)

## Why it exists

Comparing models by reading a few of their answers gives results you can't reproduce, and
people tend to believe the answer that looks most convincing. Evaluation scripts written in a
hurry add other problems: tests left in the agent's workspace, a single sample reported as
"pass@k", a ranking with no error bars, and missing token counts shown as zero. This project
handles those cases explicitly:

- **Withheld tests.** Pytest files are copied into the workdir only after the model or agent has
  finished, then removed.
- **Isolated grading.** Each attempt is graded in its own `python -I` pytest subprocess with
  conftest, plugins and config disabled; outcomes come from JUnit XML.
- **Statistics that admit uncertainty.** Unbiased pass@k over repeated attempts, macro-averaged
  over tasks; seeded task-level bootstrap 95% intervals; a paired bootstrap whenever two models'
  intervals overlap; per-category breakdowns.
- **Honest usage.** Token counts and cost stay `unknown` (null) unless the endpoint reports them.
- **Evidence for every attempt.** Raw output, generated source and test log, append-only
  `results.jsonl`, SHA-256 provenance in `metadata.json`, and `--resume` for interrupted runs.
- **Models and agents alike.** Raw-`httpx` adapters for Chat Completions and Messages APIs (no
  vendor SDKs), plus `cli` presets for Claude Code, Codex and opencode with an environment
  allow-list and optional private `HOME`.
- **Tasks that test something.** 16 bundled tasks in four categories, including bug-fix tasks.
  CI proves every task is solvable and that no hidden test passes on an empty or stub module.

## Quickstart

```sh
git clone https://github.com/muhib-karim/agent-eval-harness && cd agent-eval-harness
pipx install '.[grade]'          # or: python -m venv .venv && . .venv/bin/activate && pip install '.[grade]'
agent-eval run examples/mock-demo.yaml --out runs/demo
```

The demo needs no network access or credentials. It runs the 19 Python tasks × two mock "models"
× two repeats (76 attempts, about a minute). TypeScript/Node tasks live in `tasks-ts/` and have
their own offline demo, `agent-eval run examples/mock-demo-ts.yaml` (3 tasks × 2 models × 2
repeats), which needs Node.js 24 or newer with npm. `mock-reference` submits each task's reference solution
and `mock-wrong` submits a module that returns `None` for everything, so the run exercises the
harness, not a model. Open `runs/demo/report.html` in a browser; a Markdown rendering of the same
kind of run is in [docs/sample-report.md](docs/sample-report.md).

The `grade` extra installs pytest, which the grader needs; a run stops before it starts if the
grading interpreter cannot import it. To install a tagged release build instead of a checkout
(each release carries a wheel, an sdist and `SHA256SUMS.txt`, built by the
[release workflow](.github/workflows/release.yml)):

```sh
pip install "agent-eval-harness[grade] @ https://github.com/muhib-karim/agent-eval-harness/releases/download/v1.4.0/agent_eval_harness-1.4.0-py3-none-any.whl"
```

The wheel holds only the `agent_eval` package. The bundled tasks, the pricing file and the
example configs are in the repository, so the demo and `agent-eval list-tasks` need a checkout.
v1.4.0 includes `--isolation`, `--max-retries`, `--allow-local-fallback`, `--pricing` and
`compare-context`, the repository and TypeScript/Node task types, and the optional Rust
accelerator. Between releases `main` carries a development version such as `1.5.0.dev0`.

## Usage

```sh
agent-eval run CONFIG [--out DIR] [--resume] [--isolation local|docker] [--allow-local-fallback] [--force] [--max-retries N] [--pricing FILE]  # writes results.jsonl + report.html
agent-eval report RESULTS.jsonl --format html|md|json [--pricing FILE] [--k N ...] [--seed S] [--resamples R]
agent-eval compare-context FULL.jsonl TRIMMED.jsonl [--out FILE] [--seed S] [--resamples R]  # offline, JSON
agent-eval list-tasks                              # id, title and path of each bundled task (run in a checkout)
agent-eval validate-task tasks/semver/task.yaml --reference tests/fixtures/reference/semver.py
```

**Real endpoints.** Put model ids in a config such as
[`examples/real-models.yaml`](examples/real-models.yaml). The config names environment variables;
URLs and keys stay in the environment. Live runs may cost money.

```sh
export COMPATIBLE_BASE_URL=... MESSAGES_BASE_URL=...   # include the API version path, e.g. .../v1
read -rs COMPATIBLE_API_KEY && read -rs MESSAGES_API_KEY && export COMPATIBLE_API_KEY MESSAGES_API_KEY
agent-eval run examples/real-models.yaml --out runs/real-comparison
```

**Agent CLIs.** The `cli` runner has presets for `claude-code`, `codex` and `opencode`
([`examples/agent-clis.yaml`](examples/agent-clis.yaml)). Each agent runs headless in a fresh
workdir, receives only an allow-list of environment variables (base variables, the preset's
credential names and anything in `env_passthrough`), and can get an empty private `HOME` with
`isolate_home: true`. Any other agent works through an explicit `command`.

**Interrupted runs.** `agent-eval run CONFIG --out DIR --resume` continues a killed run: it
checks that the config and task files are unchanged, keeps every recorded attempt (errors
included), and runs only the missing ones.

Config fields, runner options, the task format, the JSONL schema and exit codes are documented
in [docs/reference.md](docs/reference.md).

## Isolation

`--isolation docker` (or `isolation: {mode: docker}` in the run config; the flag wins) runs each
attempt's untrusted code in its own throwaway container: the `cli` runner's agent command and the
hidden-test grading. HTTP and mock runners start no process during generation, so only their
grading is containerised. Every container gets:

| Setting | Default | Config key |
| --- | --- | --- |
| Network | `--network none` | `network` (`none`, or `bridge` to opt in) |
| Memory | `2g` (at least `6m`), swap disabled (`--memory-swap` equals `--memory`) | `memory` |
| CPUs | `2` | `cpus` |
| Processes | `--pids-limit 256` | `pids_limit` |
| Image | `python:3.12-slim` | `image` |
| Docker client | `docker` on `PATH` | `docker` |
| If docker is unavailable | stop the run | `fallback` (`fail`, or `local` to opt in; `--allow-local-fallback`) |

Fixed hardening: read-only root filesystem, the attempt workdir bind-mounted read-write at
`/work`, a 256 MB `/tmp` tmpfs (also `HOME` and `TMPDIR`), `--cap-drop ALL`,
`no-new-privileges`, your own uid:gid on POSIX, a unique container name and two labels:
`agent-eval.attempt=<name>` and `agent-eval.run=<run id>` (a fresh id per run). Host paths in
the command (`{workdir}`, `{prompt_file}`, the test paths) are rewritten to `/work`, with `/`
separators even on a Windows host. Environment variables are passed as `--env NAME`, so values
never appear in a process list.

**Container lifecycle.** Each command runs in two steps under the attempt's timeout: `docker
create` (all the settings above; a pull of a missing image counts against the timeout) must
finish before `docker start --attach` runs the command. Once `start` has run, the container is
known to exist, so whatever happens next (clean exit, failure, timeout, cancellation) it is
removed with `docker rm --force` before the attempt's workdir is released; this cleanup is not
cancellable. A failed removal is retried a few times within a short budget; if it still fails,
the attempt keeps its outcome, its output ends with
`[agent-eval: container <name> could not be removed]` and a warning goes to stderr.

A `create` interrupted mid-flight (timeout or Ctrl-C) may still produce a container once the
daemon finishes it. At the end of every run with docker isolation, also after an error or
Ctrl-C, the harness sweeps: it lists `docker ps -aq --filter label=agent-eval.run=<run id>` and
force-removes what it finds, with a warning on stderr giving the count found and any that could
not be removed. Residual risk: if the daemon is extremely slow and completes a `create` after
the sweep, that container is left over; it stays findable by its labels:

```sh
docker ps -a --filter label=agent-eval.run          # all runs; or label=agent-eval.run=<run id>
docker rm --force $(docker ps -aq --filter label=agent-eval.run)
```

```yaml
isolation:
  mode: docker
  image: agent-eval-harness   # docker build -t agent-eval-harness .
  network: none               # use bridge for agents that call an API
  memory: 1g
  cpus: 1.5
```

- **The image must have pytest** for grading, which runs the image's `python`. `python:3.12-slim`
  alone does not; the harness's own `Dockerfile` image does (its entrypoint is bypassed). The
  run checks this first: it starts one container that imports pytest, and if that fails it
  exits with code 2 before anything is generated or written. For `cli` runs the agent CLI must
  also be installed in the image; host paths to it do not exist there.
- Pull or build the image before the run. The check above waits up to 10 minutes for a pull; a
  pull during an attempt counts against that attempt's timeout.
- **If docker is unavailable, the run stops.** Before the run the harness asks the daemon for
  its version (10 s timeout). If `docker` is missing or the daemon is unreachable, the run exits
  with code 2 and writes nothing. Isolation is requested to contain untrusted code, so it is
  never silently replaced by running that code on the host. To accept the local runner instead,
  pass `--allow-local-fallback` (or set `isolation: {fallback: local}`): the run then prints one
  warning to stderr and records it on every attempt. With `network: bridge` the fallback also
  needs `--force`; a downgraded run is flagged in `summary.json` (`models[].isolation`),
  `report.html` and the Markdown report.
- Custom runners that start their own processes are not containerised.
- TypeScript/Node tasks need Node.js 24+ and npm in the image used for grading (the bundled
  Dockerfile image does not install Node); a run that includes them stops at the npm preflight
  with exit code 2 when npm is missing.
- **Resume** requires the same isolation mode as the interrupted run, after `--isolation`: a run
  started with `--isolation docker` must be resumed with it. Runs recorded before isolation
  existed count as `local`. The fallback permission is not recorded: give it again on
  `--resume` if docker is still unavailable.

**Schema change.** `results.jsonl` lines gain an optional `isolation` object, e.g.
`{"requested": "docker", "used": "local", "warning": "docker isolation unavailable (...)"}`, or
`{"requested": "local", "used": "local", "warning": null}` for a normal run. It is additive:
older files without it still load, resume and report, and `schema_version` stays `"1.0"`.

## Retries

The `openai` and `anthropic` runners retry a request that failed for a transient reason, with
jittered exponential backoff. Every retry is recorded on the attempt, so a run that needed
retries is visible as such rather than hidden.

- **Retried:** HTTP 408, 409, 425, 429, 500, 502, 503, 504 and 529, and dropped or refused
  connections (`ConnectError`, `ReadError`, `RemoteProtocolError`, `ConnectTimeout`,
  `ReadTimeout`, `PoolTimeout`).
- **Not retried:** other 4xx responses (400, 401, 403, 404, 422, ...), invalid responses, missing
  environment variables, replies without usable code, and the `timeout_s` deadline.
- **`timeout_s` is the whole attempt's budget, retries included.** Every request and every wait
  between them must fit in it: a request gets only the time that is left, and a wait that would
  reach the deadline is not taken. The attempt then ends as `timeout`, and the retries made so
  far are still recorded.
- **Not retried at all:** the `cli` and `mock` runners. An agent CLI may already have edited the
  workdir or run commands when it fails, so running it again would not be a clean repeat.

The wait before retry *n* (from 0) is uniform between 0 and
`min(max_delay_s, base_delay_s × multiplier^n)` ("full jitter"). A `Retry-After` header in
seconds replaces that wait, but is still capped at `max_delay_s`; the HTTP-date form is ignored.

| Setting | Default | Meaning |
| --- | --- | --- |
| `max_retries` | `3` | Retries per request after the first try (0 to 10; 0 turns retries off) |
| `base_delay_s` | `1.0` | Ceiling of the first wait |
| `multiplier` | `2.0` | Growth of the ceiling per retry |
| `max_delay_s` | `30.0` | Cap on any single wait, including `Retry-After` |
| `jitter` | `full` | `full`, or `none` for exact, deterministic waits |

```yaml
retry:              # top level: every HTTP model
  max_retries: 5
  max_delay_s: 60
models:
  - name: compatible-model
    runner: openai
    options:
      # ...
      retry: {max_retries: 1}   # per model: overrides only the fields it sets
```

`agent-eval run --max-retries N` overrides `max_retries` for every HTTP model. The precedence is
flag, then the model's `retry`, then the top-level `retry`, then the defaults. The flag is
recorded in `config.resolved.yaml` (`max_retries_override`), so `--resume` must repeat it.

**Schema change.** `results.jsonl` lines gain `retries` (count) and `retry_reasons` (one short
reason per retry, e.g. `["http_429", "http_503"]`; never a response body, URL, header or key).
They are filled for attempts that succeeded after retrying and for attempts that still failed
once retries ran out. Reports show the total retries per model. Older files without these fields
load with `0` and `[]`, still resume and report, and `schema_version` stays `"1.0"`.

## Cost estimates

Cost has two columns that are never mixed. **Cost (USD)** is the provider-reported figure
(`usage.cost_usd` for HTTP runners, `total_cost_usd` for the `claude-code` preset); it stays
`unknown` when the provider did not report one. **Estimated cost (USD, estimated)** is computed
from a versioned list-price file and the token counts the provider reported, and appears only
when a pricing file is passed:

```sh
agent-eval report runs/demo/results.jsonl --pricing pricing/2026-10.yaml
agent-eval run examples/real-models.yaml --out runs/priced --pricing pricing/2026-10.yaml
```

[`pricing/2026-10.yaml`](pricing/2026-10.yaml) is the October 2026 table (USD per million input
and output tokens, keyed by the model name recorded in `results.jsonl`, i.e. the config's
`models[].name`). The estimate is
`input_tokens × input_per_million / 1e6 + output_tokens × output_per_million / 1e6`, summed over
attempts that reported both token counts and whose model is in the file. A model without a
price, or an attempt with an unknown token count, is shown as `unknown`; the report also shows
how many attempts contributed (`estimated_cost_attempts`). The estimate is not a bill: list
prices change, and providers bill cached, batch and reasoning tokens differently.

**Summary schema.** `summary.json` gains a top-level `pricing` object (`version`, `currency`,
`source`, or `null` without a pricing file) and, per model, `estimated_cost_usd` and
`estimated_cost_attempts`. `results.jsonl` is unchanged: reported `cost_usd` and token counts
stay as recorded, and no estimate is written into it.

## Task catalogue

22 tasks: 16 single-module Python tasks (four per category), 3 Python repository tasks in
`repository` (`tasks/`) and 3 TypeScript/Node repository tasks in `typescript` (`tasks-ts/`),
357 hidden tests in total. Reference solutions are kept out of the task
directories, in `tests/fixtures/reference/`. Bug-fix tasks give the model a buggy module plus an
issue report and ask for the fixed module; their hidden tests catch the bug and guard against
regressions.

**Repository tasks** (`kind: repo`) ship a `repo/` snapshot directory instead of an entrypoint.
The agent edits the files in a workdir copied from the snapshot (a CLI agent directly, an HTTP
model returns a unified diff); the grader then computes the agent's diff against the pristine
snapshot, resets the workdir to the snapshot, applies the diff, copies the hidden pytest files
in, and runs them. Files a diff may not touch (`.git`, `__pycache__`, `node_modules`, the CLI
prompt file) are ignored or rejected, and the hidden tests are copied in only after the diff is
applied, so an agent cannot edit or pre-seed them. The graded diff is saved as
`attempts/<id>/agent.patch` instead of `solution.py`.

**TypeScript/Node tasks** (`kind: repo`, `language: typescript`) live in `tasks-ts/`. Their
snapshot has a `package.json` whose `test` script runs `node --test --test-reporter=tap`; the
grader resets the workdir to the snapshot, applies the agent's diff, restores the snapshot's
`package.json` (so the test command cannot be rewritten), copies the hidden `*.test.ts` files
into `tests/test_NNN.test.ts`, and runs `npm test --silent`. The TAP summary gives the pass
count: all tests must pass with exit code 0, skipped or cancelled tests make it a `fail`, and a
missing summary or an unexpected exit code is an `error`. Node.js 24 or newer is required (it
runs TypeScript directly); before generating, the run checks that `npm` is available and exits
with code 2 if it is not.

| Task | Category | What it asks for | Hidden tests |
| --- | --- | --- | ---: |
| `intervals` | algorithms | Merge closed integer intervals | 13 |
| `levenshtein` | algorithms | Edit distance in O(min(m, n)) memory with an early-exit bound | 17 |
| `roman` | algorithms | Canonical Roman numeral encode/decode round-trip | 33 |
| `topo_sort` | algorithms | Lexicographically smallest topological order, cycle detection, 10k-node chains | 12 |
| `arithmetic` | parsing | Tokenize and evaluate `+ - * / ( )` expressions without `eval` | 31 |
| `ini_parser` | parsing | Strict INI dialect with line-numbered errors | 16 |
| `json_path` | parsing | `a.b[0].c`-style lookup into parsed JSON, with a default | 26 |
| `semver` | parsing | Semantic Versioning 2.0.0 parsing and precedence | 27 |
| `ledger` | stateful | Thread-safe accounts with atomic, deadlock-free transfers | 16 |
| `lru_ttl` | stateful | LRU cache with fixed TTL and an injectable clock | 11 |
| `rate_limiter` | stateful | Per-key sliding-window rate limiter | 11 |
| `undo_buffer` | stateful | Text buffer with undo, redo and grouped (transactional) edits | 18 |
| `fix_binary_search` | bug-fix | `find_last` misses present targets; stay O(log n) | 12 |
| `fix_memoize` | bug-fix | `@memoize` ignores keyword arguments | 10 |
| `fix_running_stats` | bug-fix | Variance wrong after merging two streams | 13 |
| `fix_slugify` | bug-fix | `slugify` emits runs of separators | 13 |
| `repo_inventory` | repository | All-or-nothing stock reservations that respect existing holds | 13 |
| `repo_markdown_tables` | repository | Markdown table escaping, validation, widths and alignment | 13 |
| `repo_date_ranges` | repository | Sorted, validated merging of adjacent inclusive date ranges and totals | 17 |
| `ts_slugify` | typescript | `slugify` with ASCII rules, separator collapsing and trimming | 10 |
| `ts_query_string` | typescript | Query parsing with percent decoding, repeated keys and a null prototype | 12 |
| `ts_lru_cache` | typescript | `LRUCache` with capacity validation, recency tracking and eviction | 13 |

## Architecture

```mermaid
flowchart LR
    Config[run config<br/>+ task.yaml files] --> Engine
    Engine -->|one job per<br/>model × task × repeat| Runner
    subgraph Runner[runners]
        HTTP[openai / anthropic<br/>raw httpx]
        CLI[cli: claude-code, codex,<br/>opencode presets, env allow-list]
        Mock[mock: reference_dir / wrong]
    end
    Starter[bug-fix starter] -.copied first.-> Workdir
    Runner -->|writes entrypoint| Workdir[fresh temp workdir]
    Workdir --> Grader[grader: copy hidden tests,<br/>isolated pytest subprocess,<br/>JUnit XML]
    Grader --> Evidence[results.jsonl + per-attempt artifacts<br/>+ metadata.json hashes]
    Evidence -->|resume| Engine
    Evidence --> Summary[summarize: pass@1, pass@k,<br/>bootstrap CIs, categories,<br/>paired comparisons]
    Summary --> Reports[HTML / Markdown / JSON]
```

| Module | Responsibility |
| --- | --- |
| `specs.py` | Pydantic models for `task.yaml` (incl. `category`, `starter`) and run configs; glob discovery; path containment |
| `engine.py` | Builds jobs, runs them under a semaphore in an `asyncio.TaskGroup`, places starters, writes artifacts and hashes, redacts keys, resumes |
| `runners/` | `Runner` protocol and registry; HTTP adapters on raw `httpx`; CLI runner and agent presets; offline mock |
| `grader.py` | Copies tests in after generation, runs pytest in an isolated interpreter, maps JUnit XML to an outcome; for repository tasks applies the agent's diff to a clean snapshot first |
| `isolation.py` | `isolation:` options, the per-attempt `docker create`/`start` lifecycle, the end-of-run sweep, the docker probe and local fallback |
| `patch.py` | Pure-Python unified diffs for repository tasks: diff a workdir against its snapshot and apply a patch safely |
| `retry.py` | `retry:` options, jittered exponential backoff and the retry loop that records each reason |
| `process.py` | Subprocess runner with timeout, output cap and process-group kill |
| `results.py` | JSONL schema, loading, pass@k, per-model and per-category summaries, paired comparisons |
| `stats.py` | Seeded task-level percentile bootstrap and paired bootstrap of differences |
| `report.py` | Markdown, JSON, and the self-contained HTML report (Jinja2 template, inline SVG, no external assets) |
| `context_compare.py` | Offline paired comparison of two saved result files (`compare-context`); no model calls |

Runtime dependencies: pydantic, PyYAML, httpx, jinja2. pytest is the optional `grade` extra.

## Native Rust Accelerator (`eval_fast`)

An optional PyO3 + Rayon native extension lives in [`rust/eval_fast/`](rust/eval_fast/) and is
loaded transparently by [`src/agent_eval/_accel.py`](src/agent_eval/_accel.py) with a 100% parity
pure-Python fallback (force the pure-Python backend anytime with `AGENT_EVAL_PURE_PYTHON=1`).

- **Parallel JSONL validation & end-to-end summarization:** Rayon-parallel `serde_json` parsing,
  strict schema/uniqueness validation (`validate_jsonl_evidence`), and zero-FFI-amplification
  aggregation (`summarize_jsonl`, wired into `agent-eval report`).
- **Exact cancellation-free `pass@k` combinatorics:** Exact `c/n` for `k=1`, Kahan-compensated
  symmetric products for `min(c, k) <= 256`, and O(1) cancellation-free Stirling log-gamma for
  large `n/k`.
- **CPython MT19937-compatible bootstrap & Wilson score CIs:** Exact bit-parity seeded bootstrap
  resampling (parallelized across models via Rayon) plus Acklam-approximated Wilson intervals with
  exact boundary clamping at `0` and `n`.
- **Tamper-evident provenance & manifest hashing:** Zero-allocation streaming SHA-256 JSONL
  evidence chaining (`compute_evidence_chain`, `verify_evidence_chain`), Rayon-parallel 64 KB
  chunked manifest hashing (`hash_manifest_files`), and canonical Myers line-diff fingerprinting
  (`unified_diff_hash`).
- **Python hot-path & durability hardening:** O(1) task/category report lookups (eliminating
  O(M × T²) scans in Markdown and Jinja2 HTML rendering), cached Jinja2 template compilation,
  single-pass `summarize()` validation, hoisted mock option validation, pre-sorted secret redaction,
  and crash-safe atomic writes (`mkstemp` + `fsync` + `os.replace`) for `config.resolved.yaml`,
  `metadata.json`, `summary.json`, `report.html`, and CLI `--out` files.

Build and install the native wheel (requires Rust toolchain + `maturin`):

```sh
cd rust/eval_fast && maturin build --release && pip install target/wheels/eval_fast-*.whl
python benchmarks/bench_rust_accel.py
```

Measured on Linux x86_64 (8 vCPU, Python 3.13, `rustc 1.100.1`, `opt-level = 3`, `lto = "fat"`),
reproducible via [`benchmarks/bench_rust_accel.py`](benchmarks/bench_rust_accel.py):

| Workload | Pure Python (ms) | Rust `eval_fast` (ms) | Speedup |
| --- | ---: | ---: | ---: |
| Unbiased `pass@k` batch (50,000 large `n/k`) | 624.48 | 12.96 | **48.2x** |
| Bootstrap CI batch (16 models × 100 tasks × 2,000 resamples) | 292.57 | 6.47 | **45.2x** |
| Canonical Myers diff hash (1,500 lines, 60 edits) | 4.41 | 0.34 | **13.0x** |
| JSONL end-to-end summarize (20,000 attempts) | 577.36 | 61.67 | **9.4x** |
| JSONL strict validate (20,000 attempts) | 184.86 | 24.18 | **7.6x** |
| Parallel manifest SHA-256 (128 × 64 KB files) | 8.37 | 1.63 | **5.1x** |
| Wilson score CI batch (100,000 intervals) | 135.53 | 27.17 | **5.0x** |
| SHA-256 evidence chain (20,000 lines) | 25.81 | 9.81 | **2.6x** |

## Measured results

### 21 October 2026: six models, 16 tasks, three repeats

288 attempts, each a real API call through the harness's `anthropic` or `openai` runner, graded
against withheld tests in an isolated subprocess. Config:
[`examples/measured-2026-10-21.yaml`](examples/measured-2026-10-21.yaml). Every reply, extracted
module and pytest log is committed under [`results/2026-10-21-measured/`](results/2026-10-21-measured/),
and [METHODOLOGY.md](results/2026-10-21-measured/METHODOLOGY.md) records the settings, model
selection and every failure as it happened.

| Model (id, 21 Oct 2026) | pass@1 | 95% CI | pass@3 | Tasks solved 3/3 | Median wall time (s) | Output tokens (48 attempts) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| claude-sonnet-5-5 | 100.0% | 100.0–100.0% | 100.0% | 16 / 16 | 8.8 | 55,573 |
| claude-opus-5-5 | 100.0% | 100.0–100.0% | 100.0% | 16 / 16 | 11.9 | 62,037 |
| claude-fable-5-1 | 100.0% | 100.0–100.0% | 100.0% | 16 / 16 | 17.1 | 74,638 |
| gpt-6-sol | 97.9% | 93.8–100.0% | 100.0% | 15 / 16 | 10.1 | 38,837 |
| claude-sonnet-5 | 79.2% | 60.4–93.8% | 87.5% | 11 / 16 | 14.9 | 129,892 |
| claude-haiku-4-5 | 66.7% | 47.9–85.4% | 81.2% | 8 / 16 | 8.8 | 43,707 |

pass@k is the unbiased estimator over n = 3 attempts per task, macro-averaged over the 16 tasks.
The interval is a task-level percentile bootstrap (seed 20261021, 2000 resamples). Wall time
covers generation plus grading. Cost is unknown because no endpoint reported it.

| Category (4 tasks each) | sonnet-5-5 | opus-5-5 | fable-5-1 | gpt-6-sol | sonnet-5 | haiku-4-5 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| algorithms | 100.0% | 100.0% | 100.0% | 100.0% | 66.7% | 58.3% |
| bug-fix | 100.0% | 100.0% | 100.0% | 100.0% | 100.0% | 83.3% |
| parsing | 100.0% | 100.0% | 100.0% | 91.7% | 66.7% | 41.7% |
| stateful | 100.0% | 100.0% | 100.0% | 100.0% | 83.3% | 83.3% |

What the run shows:

- **The top four cannot be separated on this suite.** Their intervals overlap, and every paired
  interval among them includes zero. gpt-6-sol's single miss (one `json_path` attempt accepting
  `$.[0]`) is within noise. A harder suite is needed to rank them.
- **The lower two differ reliably, even though their intervals overlap.** Paired over the same
  tasks, gpt-6-sol leads claude-sonnet-5 by +18.8 points (95% CI +4.2 to +37.5) and
  claude-sonnet-5 leads claude-haiku-4-5 by +12.5 points (+4.2 to +22.9). The marginal intervals
  alone would not show this.
- **claude-sonnet-5 ran out of output budget.** Six of its attempts used the full 8,192-token
  `max_tokens`: four returned no text at all and two were graded on truncated code. It produced
  129,892 output tokens, about 1.7 times the next-highest model (claude-fable-5-1, 74,638). The
  budget was the same for every Messages-API model and the same as in the 17 October run, and it
  was not raised after the fact.
- **The full-width digit still separates models on `arithmetic`.** claude-sonnet-5 and
  claude-haiku-4-5 failed all six attempts on the same single test (30/31): `"\uff12"` must be
  rejected, but `str.isdigit()` and `float()` accept it. The 17 October run found the same failure.
- **Four claude-haiku-4-5 errors are reply-format errors.** The prompt asks for one code block.
  Those replies added a second block (a quoted line or a filename) or doubled a fence, so the
  joined module failed at import. They count as errors, as the extraction rule is documented; a
  stricter rule is on the roadmap rather than applied after the fact.
- **Bug-fix was the easiest category here** (97.2% averaged over the six models). The only
  stateful misses were on `undo_buffer` (claude-sonnet-5 and claude-haiku-4-5, 1/3 each); the
  threaded `ledger` was solved on every attempt by every model.

Reproduce once `ANTHROPIC_BASE_URL`/`ANTHROPIC_API_KEY` and `OPENAI_BASE_URL`/`OPENAI_API_KEY` are
set (base URLs with the API version path):

```sh
pip install '.[grade]' && agent-eval run examples/measured-2026-10-21.yaml --out runs/measured
```

Limits: sixteen small single-module Python tasks, three repeats, one day, default temperatures
and a fixed output budget. Read it as a regression baseline for these tasks and settings, not as
a general ranking of the models.

### Earlier run (17 October 2026)

The first measured run used six models on the original six tasks, three repeats each (108
attempts). It was made with the tree that was released as 1.2.0 ten minutes later, so its
`metadata.json` records `harness_version` 1.1.0: the version number was bumped only in the
release commit. Its evidence and regenerated report are in
[`results/2026-10-17-measured/`](results/2026-10-17-measured/) and on the
[history page](https://muhib-karim.github.io/agent-eval-harness/history/2026-10-17/).

| Model (id, 17 Oct 2026) | pass@1 | 95% CI | pass@3 |
| --- | ---: | ---: | ---: |
| gpt-6-sol | 100.0% | 100.0–100.0% | 100.0% |
| claude-opus-5-5 | 100.0% | 100.0–100.0% | 100.0% |
| claude-sonnet-5 | 72.2% | 38.9–100.0% | 83.3% |
| deepseek-chat | 61.1% | 27.8–94.4% | 66.7% |
| grok-4.3 | 50.0% | 16.7–83.3% | 50.0% |
| claude-haiku-4-5 | 44.4% | 11.1–77.8% | 66.7% |

The two runs are not directly comparable: the task sets differ (6 vs 16 tasks), and deepseek-chat
and grok-4.3 were not available for the second run. The intervals here were computed later from
the unchanged 17 October results with the 1.3.0 bootstrap.

## Design decisions

- **Tests are withheld until generation finishes.** They are copied into a temporary subdirectory
  of the workdir only after the runner returns, so an agent can't read or edit them in its
  workspace. It is not access control: a CLI agent can still read the host unless you isolate it.
- **Pass@k uses the unbiased estimator over n attempts per task**, reported only for k ≤ n on
  every task, and scores are macro-averaged so a task with more attempts doesn't count for more.
- **Intervals resample tasks, not attempts.** Repeats of one task are correlated, so the bootstrap
  draws whole tasks with replacement (seed 20261021, 2000 resamples). Two models are compared with
  a paired bootstrap over shared tasks, which removes the between-task variance that two
  marginal intervals double count.
- **Each grading run is its own subprocess** (`python -I`, `--noconftest`, plugin autoload off,
  config file `/dev/null`). A generated `conftest.py` or `pytest.ini` has no effect, and the
  process group is killed on exit, timeout or cancellation.
- **No vendor SDKs.** Both HTTP protocols share one `httpx` class; the request payload is visible
  in the code and protocol tests use `httpx.MockTransport` with no network.
- **Unknown usage stays unknown.** Missing token counts are `null`, not 0; cost comes only from a
  reported figure, never from a pricing table; reports show how many attempts reported each one.
- **Agents get least privilege by default.** CLI agents see an environment allow-list, and
  forwarded credential values are redacted from saved artifacts.
- **Every run gets its own directory with provenance**: SHA-256 hashes of the config, task specs,
  tests, starters and references; JSONL flushed after each attempt. Resume refuses to continue
  if the resolved config or any hashed task file changed, and records its own config hash and
  harness and Python versions next to the original ones. Between releases `main` carries a
  development version (such as `1.5.0.dev0`), so a run's `harness_version` tells a release from `main`.

## Limitations

- **No sandbox by default.** Without `--isolation docker` (or with `--allow-local-fallback` when
  docker is unavailable), generated code runs as your user with full filesystem and network
  access. Run untrusted generations only in a container: per attempt with
  [`--isolation docker`](#isolation), or the whole harness as in [SECURITY.md](SECURITY.md). A
  container shares the host kernel; it is not a VM.
- Single-module tasks are Python only; repository tasks exist for Python and TypeScript/Node
  (Node.js 24+ for TypeScript), and no third-party dependencies are installed.
- The tasks are small and public. Models may have memorized similar problems, and the tests
  check only the stated contract, not code quality.
- Only HTTP runners retry transient provider errors ([Retries](#retries)); a failure that
  persists after the retries is recorded as an `error` attempt.
- The agent-CLI presets follow each tool's documented headless mode and are tested with a fake CLI
  in CI, not against the real tools; flags can change between CLI releases.
- Module tasks archive only the entrypoint from a CLI agent's workdir; repository tasks archive
  the diff against the snapshot (`agent.patch`). Captured output is capped at 1 MB per process.
  Process-group cleanup is POSIX-only.
- CI runs on Linux only. The Windows code paths and macOS are not exercised by any test run.

## Applied engineering notes

[Context engineering: offline comparison and experiment design](docs/context-engineering.md)
records the design reasoning, current implementation, offline checks and experiments not yet run.
No new live benchmark result is claimed.

## Roadmap

- Measured runs of the agent-CLI presets against the real tools.

## Development

```sh
python -m pip install -e '.[dev]'
ruff check . && ruff format --check .   # lint + formatting
mypy --strict                           # type-check src/ and tests/
pytest                                  # branch coverage gate 95%, warnings are errors
python -m build                         # sdist + wheel
agent-eval run examples/mock-demo.yaml  # end-to-end offline demo
agent-eval run examples/mock-demo-ts.yaml  # TypeScript/Node demo (Node.js 24+)
```

The Makefile wraps the same steps: `make install`, `make lint typecheck test`, `make demo`.

[CI](.github/workflows/ci.yml) runs lint, format, strict mypy and the tests with the coverage
gate on Python 3.11 to 3.14, builds the sdist and wheel, audits the installed dependencies with
pip-audit, runs the offline demos from a non-editable install, builds the Docker image and runs
the Python demo inside it with `--network none`, and scans the history with a checksum-verified
gitleaks. The Python check matrix and the offline demo set up Node.js 24 for the TypeScript
tasks and their `npm test` graders; the offline demo also runs `examples/mock-demo-ts.yaml`.
Both demo jobs check the pass rates, because `run` exits 0 even when every attempt fails. CI also runs weekly, so a new advisory surfaces without a push. Every action is pinned to
a commit SHA. [CodeQL](.github/workflows/codeql.yml)
runs on pushes, pull requests and weekly; recorded model outputs under `results/` are evaluation
data and are excluded from scanning ([why](CONTRIBUTING.md#code-scanning)). Dependabot keeps pip
and Actions dependencies and the Docker base image current.
[`pages.yml`](.github/workflows/pages.yml) publishes the project site from `main`.

See [CONTRIBUTING.md](CONTRIBUTING.md), [SECURITY.md](SECURITY.md) and
[CHANGELOG.md](CHANGELOG.md).

```text
src/agent_eval/        package: _accel, cli, engine, grader, isolation, patch, pricing, retry,
                       process, results, stats, report, context_compare, specs
rust/eval_fast/        optional PyO3 + Rayon native Rust accelerator crate
benchmarks/            reproducible pure-Python vs Rust benchmark harness
  runners/             Runner protocol + registry, HTTP adapters, CLI runner + presets, mock
  templates/           self-contained HTML report template
tasks/<id>/            task.yaml, hidden_tests.py (+ starter.py for bug-fix tasks); repo/ snapshot for repository tasks
tasks-ts/<id>/         TypeScript/Node repository tasks: task.yaml, repo/ snapshot, hidden.test.ts
pricing/               2026-10.yaml, versioned list prices for estimated cost
tests/                 pytest suite (no network); fixtures/reference/ holds task solutions and reference patches
examples/              mock demo, real-model, agent-CLI and measured-run configs
results/               committed evidence for each measured run
docs/                  reference.md, context-engineering.md, sample report, banner and screenshots
.github/               CI, CodeQL, Pages and release workflows; Dependabot
```

## Tech stack

- **Languages:** Python, TypeScript/Node (task graders), Rust (optional PyO3 + Rayon accelerator)
- **Frameworks and tools:** Pydantic, httpx, pytest, Node.js 24+ / npm, Ruff, mypy, Docker
- **CI:** GitHub Actions

## Contributing

Issues and pull requests are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md) for the workflow. Before opening a pull request, run `pytest`. Please keep each pull request focused and say how you tested it.

## Citation

If you use this harness or its results, please cite it using [`CITATION.cff`](CITATION.cff)
(GitHub's "Cite this repository" button renders it as APA or BibTeX).

## Links

- Project site (latest measured report): https://muhib-karim.github.io/agent-eval-harness/
- Earlier run (17 October 2026): https://muhib-karim.github.io/agent-eval-harness/history/2026-10-17/
- Offline demo report: https://muhib-karim.github.io/agent-eval-harness/demo/
- Reference documentation: [docs/reference.md](docs/reference.md)
- Changelog: [CHANGELOG.md](CHANGELOG.md)


## Support

<p align="center">
  If <strong>agent-eval-harness</strong> saves you time, consider supporting ongoing development:
</p>
<p align="center">
  <a href="https://buymeacoffee.com/muhib.karim" target="_blank" rel="noopener noreferrer">
    <img src="https://cdn.buymeacoffee.com/buttons/v2/default-yellow.png" alt="Buy Me a Coffee" height="48">
  </a>
</p>
## License

MIT. See [LICENSE](LICENSE).
