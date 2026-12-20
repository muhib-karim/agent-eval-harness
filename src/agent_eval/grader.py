"""Withhold tests until generation ends, then grade in a fresh subprocess."""

from __future__ import annotations

import os
import re
import shutil
import sys
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from agent_eval.isolation import Sandbox
from agent_eval.patch import PatchError, apply_patch, snapshot_diff
from agent_eval.process import ProcessResult, run_process
from agent_eval.specs import TaskSpec, task_dir, task_file

Outcome = Literal["pass", "fail", "error", "timeout"]

# Import the installed pytest before putting the generated source directory on sys.path.
_PYTEST_BOOTSTRAP = (
    "import os,sys,pytest; sys.path.insert(0,os.getcwd()); "
    "raise SystemExit(pytest.main(sys.argv[1:]))"
)


PREFLIGHT_TIMEOUT_S = 60.0
# A container may first have to pull its image.
SANDBOX_PREFLIGHT_TIMEOUT_S = 600.0
_PREFLIGHT = ["-I", "-c", "import pytest"]
_TAP_LINE = re.compile(r"^# (tests|pass|fail|cancelled|skipped|todo) (\d+)\s*$")
# Interpreters already seen to import pytest; one process grades with one interpreter.
_checked: set[str] = set()
# Host or image names already seen to run npm, for TypeScript tasks.
_npm_checked: set[str] = set()


def reset_preflight_cache() -> None:
    """Forget which interpreters and images passed the preflights, so the next run checks
    again; for long-lived processes whose environment may have changed."""
    _checked.clear()
    _npm_checked.clear()


@dataclass(frozen=True)
class Grade:
    outcome: Outcome
    passed: int = 0
    total: int = 0
    log: str = ""
    # Repository tasks: the unified diff of the agent's changes that was graded.
    diff: str | None = None


def parse_junit(path: Path, returncode: int, log: str) -> Grade:
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError):
        return Grade("error", log=log + "\nMissing or invalid test result XML.")
    cases = list(root.iter("testcase"))
    errors = sum(case.find("error") is not None for case in cases)
    passed = sum(
        all(case.find(tag) is None for tag in ("error", "failure", "skipped")) for case in cases
    )
    if errors or returncode not in (0, 1) or not cases:
        outcome: Outcome = "error"
    elif returncode == 0 and passed == len(cases):
        outcome = "pass"
    else:
        outcome = "fail"
    return Grade(outcome, passed, len(cases), log)


def _environment() -> dict[str, str]:
    """What a grading process inherits: enough to start, and no pytest plugins."""
    env = {key: os.environ[key] for key in ("PATH", "SYSTEMROOT", "LANG") if key in os.environ}
    env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def _failure(result: ProcessResult, timeout_s: float) -> str:
    if result.timed_out:
        return f"timed out after {timeout_s:g} s"
    lines = [line.strip() for line in result.output.splitlines() if line.strip()]
    return f"exit {result.returncode}" + (f": {lines[-1][:200]}" if lines else "")


def parse_tap(output: str, returncode: int) -> Grade:
    """Map ``node --test`` TAP output (from ``npm test``) to a Grade.

    The last summary block wins. Skipped, cancelled and todo tests count toward the total
    but not as passed, so a suite with any of them is not a full pass."""
    counts: dict[str, int] = {}
    for line in output.splitlines():
        match = _TAP_LINE.match(line)
        if match is None:
            continue
        name, value = match[1], int(match[2])
        if name == "tests":
            counts = {}
        counts[name] = value
    total = counts.get("tests", 0)
    passed = counts.get("pass", 0)
    if "tests" not in counts or "pass" not in counts or total == 0 or passed > total:
        return Grade("error", passed, total, log=output + "\nMissing or invalid TAP summary.")
    if returncode not in (0, 1):
        return Grade("error", passed, total, log=output)
    if (
        returncode == 0
        and passed == total
        and counts.get("fail", 0) == 0
        and counts.get("cancelled", 0) == 0
    ):
        return Grade("pass", passed, total, log=output)
    return Grade("fail", passed, total, log=output)


async def check_npm(sandbox: Sandbox | None = None) -> None:
    """Raise ValueError unless npm can run, before any TypeScript task is generated."""
    key = "host" if sandbox is None else sandbox.options.image
    if key in _npm_checked:
        return
    timeout_s = PREFLIGHT_TIMEOUT_S
    if sandbox is None:
        try:
            result = await run_process(
                ["npm", "--version"],
                Path(tempfile.gettempdir()),
                timeout_s,
                _environment(),
            )
        except OSError as exc:
            raise ValueError(
                "cannot grade TypeScript tasks: npm is not available on this host "
                f"({type(exc).__name__}); install Node.js 24 or newer with npm"
            ) from None
        where = "on this host"
    else:
        with tempfile.TemporaryDirectory(
            prefix="agent-eval-npm-preflight-", ignore_cleanup_errors=True
        ) as directory:
            timeout_s = SANDBOX_PREFLIGHT_TIMEOUT_S
            result = await sandbox.run(
                ["npm", "--version"], Path(directory), timeout_s, _environment()
            )
        where = f"in the image {sandbox.options.image}"
    if result.timed_out or result.returncode != 0:
        raise ValueError(
            f"cannot grade TypeScript tasks: npm is not available {where} "
            f"({_failure(result, timeout_s)}); install Node.js 24 or newer with npm"
        )
    _npm_checked.add(key)


async def check_pytest(sandbox: Sandbox | None = None) -> None:
    """Raise ValueError unless the interpreter that will grade can import pytest.

    Called before any generation. Without it, a missing pytest shows up only as an ``error``
    on every attempt, after each generation has been paid for, and the run still exits 0.
    It starts the interpreter exactly as ``grade`` does: isolated mode, which ignores the
    user site, on the host, or the image's ``python`` in a container."""
    if sandbox is None:
        if sys.executable in _checked:
            return
        result = await run_process(
            [sys.executable, *_PREFLIGHT],
            Path(tempfile.gettempdir()),
            PREFLIGHT_TIMEOUT_S,
            _environment(),
        )
        if not result.timed_out and result.returncode == 0:
            _checked.add(sys.executable)
            return
        raise ValueError(
            f"cannot grade: {sys.executable} cannot import pytest "
            f"({_failure(result, PREFLIGHT_TIMEOUT_S)}); install the grade extra into that "
            "interpreter: pip install 'agent-eval-harness[grade]'"
        )
    with tempfile.TemporaryDirectory(
        prefix="agent-eval-preflight-", ignore_cleanup_errors=True
    ) as directory:
        result = await sandbox.run(
            ["python", *_PREFLIGHT], Path(directory), SANDBOX_PREFLIGHT_TIMEOUT_S, _environment()
        )
    if result.timed_out or result.returncode != 0:
        raise ValueError(
            f"cannot grade: python -I -c 'import pytest' failed in the image "
            f"{sandbox.options.image} ({_failure(result, SANDBOX_PREFLIGHT_TIMEOUT_S)}); "
            "use an image whose python has pytest, such as one built from this "
            "repository's Dockerfile"
        )


async def grade(
    task: TaskSpec, task_path: Path, workdir: Path, sandbox: Sandbox | None = None
) -> Grade:
    """With a ``sandbox``, pytest runs in a container on the image's ``python``.

    Repository tasks are graded from the agent's diff: the workdir is reset to the task's
    snapshot, the diff is applied, and only then are the hidden tests copied in."""
    if task.kind == "repo":
        return await _grade_repo(task, task_path, workdir, sandbox)
    entrypoint = workdir / task.module_entrypoint
    if entrypoint.is_symlink() or not entrypoint.is_file():
        return Grade("error", log="Entrypoint is missing or is a symlink.")
    return await _grade_python(task, task_path, workdir, sandbox)


async def _grade_repo(
    task: TaskSpec, task_path: Path, workdir: Path, sandbox: Sandbox | None
) -> Grade:
    snapshot = task_dir(task_path, task.repo or "")
    try:
        diff = snapshot_diff(snapshot, workdir)
    except OSError as exc:
        return Grade("error", log=f"Cannot diff the repository: {type(exc).__name__}")
    # Grade the snapshot plus the agent's diff, in the same workdir so a container mounts it.
    for child in list(workdir.iterdir()):
        if child.is_dir() and not child.is_symlink():
            shutil.rmtree(child)
        else:
            child.unlink()
    shutil.copytree(snapshot, workdir, dirs_exist_ok=True)
    try:
        apply_patch(workdir, diff)
    except (PatchError, OSError) as exc:
        return Grade("error", log=f"Agent patch does not apply: {exc}", diff=diff)
    if task.language == "typescript":
        return await _grade_typescript(task, task_path, workdir, sandbox, diff=diff)
    return await _grade_python(task, task_path, workdir, sandbox, diff=diff)


async def _grade_typescript(
    task: TaskSpec, task_path: Path, workdir: Path, sandbox: Sandbox | None, diff: str | None
) -> Grade:
    snapshot = task_dir(task_path, task.repo or "")
    package = snapshot / "package.json"
    if not package.is_file():
        return Grade("error", log="TypeScript task snapshot has no package.json.", diff=diff)
    # The test command is the snapshot's: an agent's diff may not rewrite package.json.
    shutil.copyfile(package, workdir / "package.json")
    tests_dir = workdir / "tests"
    tests_dir.mkdir(parents=True, exist_ok=True)
    for index, filename in enumerate(task.hidden_tests):
        shutil.copyfile(task_file(task_path, filename), tests_dir / f"test_{index:03d}.test.ts")
    with tempfile.TemporaryDirectory(prefix="agent-eval-npm-", ignore_cleanup_errors=True) as cache:
        env = _environment()
        env["npm_config_cache"] = str(Path(cache) / "npm-cache")
        env["npm_config_update_notifier"] = "false"
        env["npm_config_audit"] = "false"
        env["npm_config_fund"] = "false"
        env["NO_UPDATE_NOTIFIER"] = "1"
        command = ["npm", "test", "--silent"]
        try:
            if sandbox is None:
                result = await run_process(command, workdir, task.timeout_s, env)
            else:
                result = await sandbox.run(command, workdir, task.timeout_s, env)
        except OSError as exc:
            return Grade("error", log=f"Cannot start npm: {type(exc).__name__}", diff=diff)
    if result.timed_out:
        return Grade("timeout", log=result.output, diff=diff)
    parsed = parse_tap(result.output, result.returncode)
    return Grade(parsed.outcome, parsed.passed, parsed.total, parsed.log, diff)


async def _grade_python(
    task: TaskSpec, task_path: Path, workdir: Path, sandbox: Sandbox | None, diff: str | None = None
) -> Grade:
    # Whatever is left of it goes with the workdir; a failed removal must not change the grade.
    with tempfile.TemporaryDirectory(
        prefix="_hidden_", dir=workdir, ignore_cleanup_errors=True
    ) as hidden:
        test_dir = Path(hidden)
        for index, filename in enumerate(task.hidden_tests):
            shutil.copyfile(task_file(task_path, filename), test_dir / f"test_{index:03d}.py")
        junit_path = test_dir / "results.xml"
        # Disable generated config and plugins; this is not a security boundary.
        command = [
            sys.executable,
            "-I",
            "-c",
            _PYTEST_BOOTSTRAP,
            "-q",
            "-p",
            "no:cacheprovider",
            "--noconftest",
            "--import-mode=importlib",
            "-c",
            # The container is Linux whatever the host is; os.devnull is "nul" on Windows.
            os.devnull if sandbox is None else "/dev/null",
            "--rootdir",
            str(workdir),
            "--tb=short",
            f"--junitxml={junit_path}",
            str(test_dir),
        ]
        env = _environment()
        if sandbox is None:
            result = await run_process(command, workdir, task.timeout_s, env)
        else:
            command[0] = "python"
            result = await sandbox.run(command, workdir, task.timeout_s, env)
        if result.timed_out:
            return Grade("timeout", log=result.output, diff=diff)
        parsed = parse_junit(junit_path, result.returncode, result.output)
        return Grade(parsed.outcome, parsed.passed, parsed.total, parsed.log, diff)
