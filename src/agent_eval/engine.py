"""Async orchestration and durable, credential-redacted run artifacts."""

from __future__ import annotations

import asyncio
import json
import os
import platform
import shutil
import sys
import tempfile
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from agent_eval import __version__
from agent_eval.grader import Grade, check_npm, check_pytest, grade
from agent_eval.isolation import IsolationMode, select_isolation
from agent_eval.patch import PatchError, apply_patch, snapshot_files
from agent_eval.pricing import PricingTable, apply_pricing
from agent_eval.report import render_report
from agent_eval.results import Attempt, hash_manifest_files, summarize
from agent_eval.retry import resolve_policy
from agent_eval.runners import create_runner
from agent_eval.runners.base import Generation, Runner, RunnerError
from agent_eval.runners.http import HTTPRunner
from agent_eval.runners.local import CLIOptions, CLIRunner, MockOptions
from agent_eval.specs import (
    TaskSpec,
    discover_tasks,
    load_config,
    load_task,
    task_dir,
    task_file,
)


def atomic_write_text(path: Path, content: str) -> None:
    """Write ``content`` to ``path`` via sibling temp file + fsync + atomic replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp_path, path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


async def validate_task(path: Path, reference: Path | None = None) -> Grade:
    """Grade a reference solution: the task's own ``reference`` file or an external one.

    For repository tasks the reference is a patch, applied to a fresh copy of the snapshot."""
    task = load_task(path, require_reference=reference is None)
    source = task_file(path, task.reference) if reference is None else reference
    with tempfile.TemporaryDirectory(
        prefix="agent-eval-validate-", ignore_cleanup_errors=True
    ) as directory:
        workdir = Path(directory)
        if task.kind == "repo":
            shutil.copytree(task_dir(path, task.repo or ""), workdir, dirs_exist_ok=True)
            try:
                apply_patch(workdir, source.read_text(encoding="utf-8"))
            except PatchError as exc:
                return Grade("error", log=f"reference patch does not apply: {exc}")
        else:
            (workdir / task.module_entrypoint).write_bytes(source.read_bytes())
        return await grade(task, path, workdir)


def _resolve_options(runner: str, options: dict[str, Any], base: Path) -> dict[str, Any]:
    """Make the mock runner's ``reference_dir`` relative to the config, not the CWD."""
    reference_dir = options.get("reference_dir")
    if runner == "mock" and isinstance(reference_dir, str):
        return {**options, "reference_dir": str((base / reference_dir).resolve())}
    return options


def _override_text(max_retries: int | None) -> str:
    return "not set" if max_retries is None else str(max_retries)


def recover_attempts(path: Path) -> list[Attempt]:
    """Recorded attempts of an interrupted run. Drops only a half-written final line, and
    restores the newline of a final record that was cut off just before it."""
    data = path.read_bytes()
    lines = data.split(b"\n")
    attempts: list[Attempt] = []
    kept = len(data)
    for index, line in enumerate(lines):
        if not line.strip():
            continue
        try:
            attempts.append(Attempt.model_validate_json(line))
        except ValueError:
            if index == len(lines) - 1:
                # The process died mid-write; this attempt will run again. Truncating in
                # place never rewrites the records that are already safe on disk.
                kept = len(data) - len(line)
                os.truncate(path, kept)
                break
            raise ValueError(f"cannot resume: invalid attempt on line {index + 1}") from None
    identities = {(row.model, row.task_id, row.repeat) for row in attempts}
    if len(identities) != len(attempts) or len({row.attempt_id for row in attempts}) != len(
        attempts
    ):
        raise ValueError("cannot resume: duplicate attempts in results.jsonl")
    if kept and not data[:kept].endswith(b"\n"):
        # A complete record without its newline: the next append must start its own line.
        with path.open("ab") as stream:
            stream.write(b"\n")
    return attempts


def _recorded_mapping(value: Any, filename: str) -> dict[str, Any]:
    """A mapping read back from an interrupted run's directory, or a clear refusal."""
    if not isinstance(value, dict):
        raise ValueError(f"cannot resume: {filename} is damaged (expected a mapping)")
    return value


async def run_config(
    config_path: Path,
    out: Path,
    *,
    resume: bool = False,
    isolation: IsolationMode | None = None,
    max_retries: int | None = None,
    allow_local_fallback: bool = False,
    force: bool = False,
    pricing: PricingTable | None = None,
) -> list[Attempt]:
    """Run every model x task x repeat. With ``resume``, fill in only the attempts that an
    interrupted run in ``out`` never recorded; recorded attempts, errors included, are kept.
    ``isolation`` overrides the config's ``isolation.mode`` and ``max_retries`` every HTTP
    model's ``retry.max_retries``. ``allow_local_fallback`` sets ``isolation.fallback`` to
    ``local``: without it, docker isolation that is unavailable stops the run.
    ``force`` lets that fallback run when ``isolation.network`` is ``bridge``.
    ``pricing`` adds list-price estimates to the summary and report; reported cost is
    never changed."""
    config_path = config_path.resolve()
    config = load_config(config_path)
    tasks = discover_tasks(config.tasks, config_path.parent)
    # Validate every runner before creating a run directory or starting any generation.
    jobs: list[tuple[str, str, Path, TaskSpec, int, Runner]] = []
    retry = resolve_policy(config.retry, max_retries=max_retries)
    for model in config.models:
        options = _resolve_options(model.runner, model.options, config_path.parent)
        for task_path, task in tasks:
            for repeat in range(1, config.repeats + 1):
                runner = create_runner(model.runner, options, task_path=task_path)
                # CLI agents may already have changed the workdir, so only HTTP calls are retried.
                if isinstance(runner, HTTPRunner):
                    runner.retry_policy = resolve_policy(
                        retry, runner.options.retry, max_retries=max_retries
                    )
                jobs.append((model.name, model.runner, task_path, task, repeat, runner))
    isolation_options = config.isolation
    if isolation is not None:
        isolation_options = isolation_options.model_copy(update={"mode": isolation})
    if allow_local_fallback:
        isolation_options = isolation_options.model_copy(update={"fallback": "local"})
    # Labels this run's containers, so the sweep at the end finds any that were left over.
    sandbox, isolation_record = await select_isolation(
        isolation_options, uuid.uuid4().hex, force=force
    )
    if isolation_record.warning:
        print(f"agent-eval: warning: {isolation_record.warning}", file=sys.stderr)
    # Before anything is generated or written: can the grading interpreter import pytest?
    try:
        await check_pytest(sandbox)
        if any(task.language == "typescript" for _, task in tasks):
            await check_npm(sandbox)
    except BaseException:
        # Also after Ctrl-C during an image pull: a preflight container created meanwhile.
        if sandbox is not None:
            await sandbox.sweep()
        raise
    for job in jobs:
        if isinstance(job[5], CLIRunner):
            job[5].sandbox = sandbox
    secrets = [
        os.environ[value]
        for model in config.models
        for name, value in model.options.items()
        if name == "api_key_env" and isinstance(value, str) and os.environ.get(value)
    ]
    # Credentials forwarded to agent CLIs; short values are skipped to avoid redacting noise.
    for model in config.models:
        if model.runner == "cli":
            for name in CLIOptions.model_validate(model.options).passthrough_names():
                if len(os.environ.get(name, "")) >= 8:
                    secrets.append(os.environ[name])

    ordered_secrets = tuple(sorted(set(secrets), key=len, reverse=True))

    def redact(value: str) -> str:
        for secret in ordered_secrets:
            value = value.replace(secret, "[REDACTED]")
        return value

    out = out.resolve()
    resolved = config.model_dump(mode="json")
    resolved["tasks"] = [str(path) for path, _ in tasks]
    # The effective mode, after --isolation. A local run of a config without an isolation
    # block records none, like runs from before isolation existed, which stay resumable.
    # ``fallback`` is left out: it is permission for one invocation, not part of what the
    # run is, and each attempt records where it ran. A resume may add or drop it, and runs
    # from before the setting existed still match.
    resolved["isolation"] = isolation_options.model_dump(mode="json", exclude={"fallback"})
    if "isolation" not in config.model_fields_set and isolation_options.mode == "local":
        del resolved["isolation"]
    if "retry" not in config.model_fields_set:
        del resolved["retry"]
    # --max-retries, which a resume must repeat. Absent, as in runs from before it was
    # recorded, means the run had no override.
    if max_retries is not None:
        resolved["max_retries_override"] = max_retries
    config_text = redact(yaml.safe_dump(resolved, sort_keys=False))
    mock_models = [
        MockOptions.model_validate(
            _resolve_options(model.runner, model.options, config_path.parent)
        )
        for model in config.models
        if model.runner == "mock"
    ]
    task_sources: dict[str, list[Path]] = {}
    all_source_paths: list[Path] = []
    seen_source_paths: set[Path] = set()
    for path, task in tasks:
        sources = [path, *(task_file(path, name) for name in task.hidden_tests)]
        if task.kind == "repo":
            sources.extend(snapshot_files(task_dir(path, task.repo or "")))
        elif task.starter is not None:
            sources.append(task_file(path, task.starter))
        if (path.parent / task.reference).is_file():
            sources.append(task_file(path, task.reference))
        for mock in mock_models:
            if mock.variant == "reference":
                suffix = ".patch" if task.kind == "repo" else ".py"
                reference = mock.reference_file(task.id, suffix=suffix)
                if task.id in mock.fixtures:
                    sources.append(task_file(path, mock.fixtures[task.id]))
                elif reference and reference.is_file():
                    sources.append(reference)
        task_sources[task.id] = sources
        for src_path in sources:
            if src_path not in seen_source_paths:
                seen_source_paths.add(src_path)
                all_source_paths.append(src_path)
    all_source_paths.append(config_path)
    digest_map = hash_manifest_files(all_source_paths)
    hashes: dict[str, dict[str, str]] = {
        task_id: {str(p): digest_map[str(p)] for p in sources}
        for task_id, sources in task_sources.items()
    }
    metadata = {
        "schema_version": "1.0",
        "harness_version": __version__,
        "python_version": platform.python_version(),
        "platform": platform.platform(),
        "started_at": datetime.now(UTC).isoformat(),
        "task_hashes": hashes,
        "config_sha256": digest_map[str(config_path)],
    }
    done: list[Attempt] = []
    if resume and out.exists():
        if not (out / "results.jsonl").is_file():
            raise ValueError(f"cannot resume: no results.jsonl in {out}")
        previous_text = (out / "config.resolved.yaml").read_text(encoding="utf-8")
        previous_config = _recorded_mapping(yaml.safe_load(previous_text), "config.resolved.yaml")
        # Runs recorded without an isolation entry ran locally.
        recorded_isolation = _recorded_mapping(
            previous_config.get("isolation") or {}, "config.resolved.yaml"
        )
        previous_mode = recorded_isolation.get("mode", "local")
        if previous_mode != isolation_options.mode:
            raise ValueError(
                "cannot resume: the config differs from the interrupted run "
                f"(isolation {previous_mode}, now {isolation_options.mode})"
            )
        previous_override = previous_config.get("max_retries_override")
        if previous_override != max_retries:
            raise ValueError(
                "cannot resume: the config differs from the interrupted run "
                f"(--max-retries {_override_text(previous_override)}, "
                f"now {_override_text(max_retries)})"
            )
        # Compare what the config means, not how it was written. ``yaml.safe_dump`` keeps
        # the insertion order of ``options``, a free-form mapping, so two identical configs
        # whose keys were written in a different order serialize differently. Parsed
        # mappings compare by value: comments, blank lines and key order are not a change.
        if previous_config != yaml.safe_load(config_text):
            raise ValueError("cannot resume: the config differs from the interrupted run")
        previous = _recorded_mapping(
            json.loads((out / "metadata.json").read_text(encoding="utf-8")), "metadata.json"
        )
        if previous.get("task_hashes") != json.loads(redact(json.dumps(hashes))):
            raise ValueError("cannot resume: task files changed since the interrupted run")
        done = recover_attempts(out / "results.jsonl")
        previous.setdefault("resumed_at", []).append(metadata["started_at"])
        # The top-level fields describe the first invocation. A resume may use an edited but
        # equivalent config file, or another harness or Python, so each one records its own.
        previous.setdefault("resumes", []).append(
            {
                "at": metadata["started_at"],
                **{
                    name: metadata[name]
                    for name in ("config_sha256", "harness_version", "python_version", "platform")
                },
            }
        )
        metadata = previous
    else:
        out.mkdir(parents=True, exist_ok=False)
        atomic_write_text(out / "config.resolved.yaml", config_text)
    atomic_write_text(out / "metadata.json", redact(json.dumps(metadata, indent=2)) + "\n")
    recorded = {(row.model, row.task_id, row.repeat) for row in done}
    semaphore = asyncio.Semaphore(config.concurrency)
    attempts: list[Attempt] = list(done)
    with (out / "results.jsonl").open("a" if done else "w", encoding="utf-8") as stream:

        async def execute(index: int, job: tuple[str, str, Path, TaskSpec, int, Runner]) -> None:
            async with semaphore:
                model_name, runner_name, task_path, task, repeat, runner = job
                attempt_id = f"attempt-{index:06d}"
                artifact_dir = out / "attempts" / attempt_id
                # Leftovers of an attempt that was interrupted before it was recorded.
                shutil.rmtree(artifact_dir, ignore_errors=True)
                artifact_dir.mkdir(parents=True)
                start = time.perf_counter()
                grading_time = 0.0
                generated = Generation("")
                graded = Grade("error")
                error: str | None = None
                # A process that outlived the attempt can still be writing here, which makes
                # the removal fail. That must not lose this attempt or abort the others.
                with tempfile.TemporaryDirectory(
                    prefix="agent-eval-", ignore_cleanup_errors=True
                ) as directory:
                    workdir = Path(directory)
                    try:
                        if task.kind == "repo":
                            shutil.copytree(
                                task_dir(task_path, task.repo or ""), workdir, dirs_exist_ok=True
                            )
                        elif task.starter is not None:
                            shutil.copyfile(
                                task_file(task_path, task.starter),
                                workdir / task.module_entrypoint,
                            )
                        generated = await runner.generate(task, workdir)
                        generation_end = time.perf_counter()
                        graded = await grade(task, task_path, workdir, sandbox)
                        grading_time = time.perf_counter() - generation_end
                    except RunnerError as exc:
                        generation_end = time.perf_counter()
                        generated = exc.generation
                        graded = Grade("timeout" if exc.timed_out else "error")
                        error = str(exc)
                    except Exception as exc:
                        generation_end = time.perf_counter()
                        error = f"attempt failed: {type(exc).__name__}"
                    if task.kind == "repo":
                        (artifact_dir / "agent.patch").write_text(
                            redact(graded.diff or ""), encoding="utf-8"
                        )
                    else:
                        entrypoint = workdir / task.module_entrypoint
                        if entrypoint.is_file() and not entrypoint.is_symlink():
                            (artifact_dir / "solution.py").write_text(
                                redact(entrypoint.read_text(encoding="utf-8", errors="replace")),
                                encoding="utf-8",
                            )
                if workdir.exists():
                    print(
                        f"agent-eval: warning: could not remove workdir {workdir}",
                        file=sys.stderr,
                    )
                (artifact_dir / "model-output.txt").write_text(
                    redact(generated.raw_output), encoding="utf-8"
                )
                (artifact_dir / "test.log").write_text(redact(graded.log), encoding="utf-8")
                attempt = Attempt(
                    attempt_id=attempt_id,
                    model=redact(model_name),
                    runner=runner_name,
                    task_id=task.id,
                    repeat=repeat,
                    outcome=graded.outcome,
                    tests_passed=graded.passed,
                    tests_total=graded.total,
                    wall_time_s=time.perf_counter() - start,
                    generation_time_s=generation_end - start,
                    grading_time_s=grading_time,
                    input_tokens=generated.input_tokens,
                    output_tokens=generated.output_tokens,
                    cost_usd=generated.cost_usd,
                    error=redact(error) if error else None,
                    artifacts=str(artifact_dir.relative_to(out)),
                    category=task.category,
                    isolation=isolation_record,
                    retries=len(generated.retry_reasons),
                    retry_reasons=list(generated.retry_reasons),
                )
                stream.write(attempt.model_dump_json() + "\n")
                stream.flush()
                attempts.append(attempt)

        # Structured concurrency ensures cleanup completes before the result stream closes.
        try:
            async with asyncio.TaskGroup() as group:
                for index, job in enumerate(jobs, 1):
                    if (redact(job[0]), job[3].id, job[4]) not in recorded:
                        group.create_task(execute(index, job))
        finally:
            # Also after an error or Ctrl-C: a container whose create was interrupted.
            if sandbox is not None:
                await sandbox.sweep()
    attempts.sort(key=lambda row: row.attempt_id)
    summary = summarize(attempts)
    if pricing is not None:
        summary = apply_pricing(summary, pricing, attempts)
    atomic_write_text(out / "summary.json", render_report(summary, "json"))
    atomic_write_text(out / "report.html", render_report(summary, "html"))
    return attempts
