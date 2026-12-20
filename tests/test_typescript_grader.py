"""TypeScript/Node repository tasks: TAP parsing, npm grading, preflight and spec checks."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any, cast

import pytest
import yaml

from agent_eval import grader
from agent_eval.cli import main
from agent_eval.engine import run_config, validate_task
from agent_eval.grader import check_npm, grade, parse_tap, reset_preflight_cache
from agent_eval.isolation import Sandbox
from agent_eval.patch import snapshot_diff
from agent_eval.process import ProcessResult
from agent_eval.specs import TaskSpec, load_task, task_dir

ROOT = Path(__file__).resolve().parent.parent
BUNDLED = ("ts_slugify", "ts_query_string", "ts_lru_cache")
PACKAGE = {
    "name": "agent-eval-ts-test",
    "private": True,
    "type": "module",
    "scripts": {"test": "node --test --test-reporter=tap"},
}
STARTER = "export function slugify(input: string): string {\n  return input;\n}\n"
FIXED = (
    "export function slugify(input: string): string {\n"
    '  return input.toLowerCase().replace(/[^a-z0-9]+/g, "-");\n'
    "}\n"
)
HIDDEN = """import test from "node:test";
import assert from "node:assert/strict";
import { slugify } from "../src/slugify.ts";

test("lowercases and hyphenates", () => {
  assert.equal(slugify("Hello World"), "hello-world");
});

test("collapses runs", () => {
  assert.equal(slugify("a  b"), "a-b");
});
"""


def make_ts_task(tmp_path: Path, *, timeout_s: float = 60) -> Path:
    directory = tmp_path / "ts_task"
    repo = directory / "repo"
    (repo / "src").mkdir(parents=True)
    (repo / "tests").mkdir()
    (repo / "package.json").write_text(json.dumps(PACKAGE, indent=2) + "\n", encoding="utf-8")
    (repo / "src" / "slugify.ts").write_text(STARTER, encoding="utf-8")
    (directory / "hidden.test.ts").write_text(HIDDEN, encoding="utf-8")
    (directory / "task.yaml").write_text(
        yaml.safe_dump(
            {
                "id": "ts_slug",
                "title": "Implement slugify",
                "prompt": "Implement slugify in src/slugify.ts.",
                "kind": "repo",
                "language": "typescript",
                "repo": "repo",
                "hidden_tests": ["hidden.test.ts"],
                "category": "typescript",
                "timeout_s": timeout_s,
            }
        ),
        encoding="utf-8",
    )
    return directory / "task.yaml"


def copy_repo(task_path: Path, destination: Path) -> None:
    task = load_task(task_path)
    repo = task_dir(task_path, task.repo or "")
    destination.mkdir(parents=True, exist_ok=True)
    for path in repo.rglob("*"):
        rel = path.relative_to(repo)
        target = destination / rel
        if path.is_dir():
            target.mkdir(parents=True, exist_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(path.read_bytes())


@pytest.mark.parametrize(
    "output,returncode,outcome,passed,total",
    [
        ("TAP version 13\n# tests 2\n# pass 2\n# fail 0\n# cancelled 0\n", 0, "pass", 2, 2),
        ("# tests 2\n# pass 1\n# fail 1\n", 1, "fail", 1, 2),
        ("# tests 2\n# pass 1\n# fail 0\n# skipped 1\n", 0, "fail", 1, 2),
        ("# tests 2\n# pass 1\n# fail 0\n# cancelled 1\n", 0, "fail", 1, 2),
        ("# tests 2\n# pass 2\n# fail 0\n", 2, "error", 2, 2),
        ("# tests 0\n# pass 0\n", 0, "error", 0, 0),
        ("# tests 2\n# pass 3\n", 0, "error", 3, 2),
        ("no summary here", 0, "error", 0, 0),
        ("# tests 1\n# pass 0\n# fail 1\n# tests 2\n# pass 2\n", 0, "pass", 2, 2),
    ],
)
def test_parse_tap(output: str, returncode: int, outcome: str, passed: int, total: int) -> None:
    result = parse_tap(output, returncode)
    assert (result.outcome, result.passed, result.total) == (outcome, passed, total)


def test_grade_typescript_passes_with_fix_and_fails_unmodified(tmp_path: Path) -> None:
    task_path = make_ts_task(tmp_path)
    task = load_task(task_path)
    workdir = tmp_path / "work"
    copy_repo(task_path, workdir)
    result = asyncio.run(grade(task, task_path, workdir))
    assert result.outcome == "fail", result.log
    assert (result.passed, result.total) == (0, 2)
    assert result.diff == ""
    (workdir / "src" / "slugify.ts").write_text(FIXED, encoding="utf-8")
    result = asyncio.run(grade(task, task_path, workdir))
    assert result.outcome == "pass", result.log
    assert (result.passed, result.total) == (2, 2)
    assert result.diff is not None and "+  return input.toLowerCase()" in result.diff


def test_grade_typescript_restores_package_json_and_hidden_tests(tmp_path: Path) -> None:
    task_path = make_ts_task(tmp_path)
    task = load_task(task_path)
    workdir = tmp_path / "work"
    copy_repo(task_path, workdir)
    # A failing implementation plus a package.json that claims everything passed.
    (workdir / "src" / "slugify.ts").write_text(
        "export function slugify(input: string): string {\n  return 'wrong';\n}\n",
        encoding="utf-8",
    )
    (workdir / "package.json").write_text(
        json.dumps(
            {
                "name": "tampered",
                "private": True,
                "type": "module",
                "scripts": {"test": "echo '# tests 1'; echo '# pass 1'"},
            }
        ),
        encoding="utf-8",
    )
    (workdir / "tests" / "test_000.test.ts").write_text(
        'import test from "node:test";\ntest("fake", () => {});\n', encoding="utf-8"
    )
    result = asyncio.run(grade(task, task_path, workdir))
    assert result.outcome == "fail", result.log
    assert (result.passed, result.total) == (0, 2)


def test_grade_typescript_ignores_agent_added_failing_test(tmp_path: Path) -> None:
    task_path = make_ts_task(tmp_path)
    task = load_task(task_path)
    workdir = tmp_path / "work"
    copy_repo(task_path, workdir)
    (workdir / "src" / "slugify.ts").write_text(FIXED, encoding="utf-8")
    (workdir / "tests" / "test_000.test.ts").write_text(
        'import test from "node:test";\nimport assert from "node:assert/strict";\n'
        'test("fake", () => { assert.equal(1, 2); });\n',
        encoding="utf-8",
    )
    result = asyncio.run(grade(task, task_path, workdir))
    assert result.outcome == "pass", result.log
    assert (result.passed, result.total) == (2, 2)


def test_grade_typescript_without_package_json_in_snapshot(tmp_path: Path) -> None:
    task_path = make_ts_task(tmp_path)
    data = yaml.safe_load(task_path.read_text(encoding="utf-8"))
    task = TaskSpec.model_validate(data)  # bypass load_task's package.json check
    workdir = tmp_path / "work"
    copy_repo(task_path, workdir)
    (task_dir(task_path, "repo") / "package.json").unlink()
    result = asyncio.run(grade(task, task_path, workdir))
    assert result.outcome == "error" and "no package.json" in result.log


def test_grade_typescript_missing_npm_and_timeout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    task_path = make_ts_task(tmp_path)
    task = load_task(task_path)
    workdir = tmp_path / "work"
    copy_repo(task_path, workdir)

    async def missing(*args: Any, **kwargs: Any) -> ProcessResult:
        raise FileNotFoundError("npm")

    monkeypatch.setattr(grader, "run_process", missing)
    result = asyncio.run(grade(task, task_path, workdir))
    assert result.outcome == "error" and "Cannot start npm" in result.log

    async def slow(*args: Any, **kwargs: Any) -> ProcessResult:
        return ProcessResult(0, "partial output", True)

    monkeypatch.setattr(grader, "run_process", slow)
    result = asyncio.run(grade(task, task_path, workdir))
    assert result.outcome == "timeout" and result.log == "partial output"


class FakeSandbox:
    def __init__(self, result: ProcessResult) -> None:
        self.options = type("Options", (), {"image": "fake-node-image"})()
        self.result = result
        self.commands: list[list[str]] = []

    async def run(
        self,
        command: list[str],
        workdir: Path,
        timeout_s: float,
        env: dict[str, str] | None = None,
    ) -> ProcessResult:
        self.commands.append(command)
        return self.result


def test_grade_typescript_in_sandbox_uses_npm(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    task_path = make_ts_task(tmp_path)
    task = load_task(task_path)
    workdir = tmp_path / "work"
    copy_repo(task_path, workdir)
    (workdir / "src" / "slugify.ts").write_text(FIXED, encoding="utf-8")
    fake = FakeSandbox(ProcessResult(0, "# tests 2\n# pass 2\n# fail 0\n", False))
    result = asyncio.run(grade(task, task_path, workdir, cast(Sandbox, fake)))
    assert result.outcome == "pass", result.log
    assert fake.commands == [["npm", "test", "--silent"]]


def test_check_npm_success_is_cached_and_resettable(monkeypatch: pytest.MonkeyPatch) -> None:
    reset_preflight_cache()
    calls: list[list[str]] = []

    async def counting(command: list[str], *args: Any, **kwargs: Any) -> ProcessResult:
        calls.append(command)
        return ProcessResult(0, "11.0.0\n", False)

    monkeypatch.setattr(grader, "run_process", counting)
    asyncio.run(check_npm())
    asyncio.run(check_npm())
    assert calls == [["npm", "--version"]]

    async def unexpected(*args: Any, **kwargs: Any) -> ProcessResult:
        raise AssertionError("npm was checked again")

    monkeypatch.setattr(grader, "run_process", unexpected)
    asyncio.run(check_npm())  # cached: no call
    reset_preflight_cache()
    with pytest.raises(AssertionError):
        asyncio.run(check_npm())


def test_check_npm_reports_missing_and_failing_npm(monkeypatch: pytest.MonkeyPatch) -> None:
    reset_preflight_cache()

    async def missing(*args: Any, **kwargs: Any) -> ProcessResult:
        raise FileNotFoundError("npm")

    monkeypatch.setattr(grader, "run_process", missing)
    with pytest.raises(ValueError, match="npm is not available on this host"):
        asyncio.run(check_npm())

    async def failing(*args: Any, **kwargs: Any) -> ProcessResult:
        return ProcessResult(1, "npm: command failed", False)

    monkeypatch.setattr(grader, "run_process", failing)
    with pytest.raises(ValueError, match=r"npm is not available on this host \(exit 1"):
        asyncio.run(check_npm())
    reset_preflight_cache()


def test_check_npm_in_sandbox(monkeypatch: pytest.MonkeyPatch) -> None:
    reset_preflight_cache()
    ok = FakeSandbox(ProcessResult(0, "11.0.0\n", False))
    asyncio.run(check_npm(cast(Sandbox, ok)))
    asyncio.run(check_npm(cast(Sandbox, ok)))
    assert ok.commands == [["npm", "--version"]]
    reset_preflight_cache()
    bad = FakeSandbox(ProcessResult(127, "npm: not found", False))
    with pytest.raises(ValueError, match="in the image fake-node-image"):
        asyncio.run(check_npm(cast(Sandbox, bad)))
    reset_preflight_cache()


def test_run_preflights_npm_before_generating(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    task_path = make_ts_task(tmp_path)
    config = tmp_path / "config.yaml"
    config.write_text(
        yaml.safe_dump({"models": [{"name": "m", "runner": "mock"}], "tasks": [str(task_path)]}),
        encoding="utf-8",
    )

    async def no_pytest(sandbox: Any = None) -> None:
        return None

    async def no_npm(sandbox: Any = None) -> None:
        raise ValueError("cannot grade TypeScript tasks: npm is not available on this host")

    monkeypatch.setattr("agent_eval.engine.check_pytest", no_pytest)
    monkeypatch.setattr("agent_eval.engine.check_npm", no_npm)
    out = tmp_path / "out"
    assert main(["run", str(config), "--out", str(out)]) == 2
    assert "npm is not available" in capsys.readouterr().err
    assert not out.exists()


def test_mock_runner_ts_demo_config_runs(tmp_path: Path) -> None:
    task_path = make_ts_task(tmp_path)
    reference = tmp_path / "ts_slug.patch"
    fixed = tmp_path / "fixed"
    copy_repo(task_path, fixed)
    (fixed / "src" / "slugify.ts").write_text(FIXED, encoding="utf-8")
    reference.write_text(snapshot_diff(task_dir(task_path, "repo"), fixed), encoding="utf-8")
    config = tmp_path / "config.yaml"
    config.write_text(
        yaml.safe_dump(
            {
                "models": [
                    {"name": "ref", "runner": "mock", "options": {"reference_dir": str(tmp_path)}},
                    {"name": "wrong", "runner": "mock", "options": {"variant": "wrong"}},
                ],
                "tasks": [str(task_path)],
                "repeats": 1,
                "concurrency": 2,
            }
        ),
        encoding="utf-8",
    )
    rows = asyncio.run(run_config(config, tmp_path / "out"))
    assert {row.model: row.outcome for row in rows} == {"ref": "pass", "wrong": "fail"}
    assert all((tmp_path / "out" / row.artifacts / "agent.patch").is_file() for row in rows)


def test_bundled_typescript_tasks_validate() -> None:
    found = 0
    for task_id in BUNDLED:
        task_path = ROOT / "tasks-ts" / task_id / "task.yaml"
        task = load_task(task_path)
        assert task.kind == "repo" and task.language == "typescript"
        assert task.category == "typescript"
        package = json.loads((task_path.parent / "repo" / "package.json").read_text("utf-8"))
        assert "node --test" in package["scripts"]["test"]
        result = asyncio.run(
            validate_task(task_path, ROOT / "tests" / "fixtures" / "reference" / f"{task_id}.patch")
        )
        assert result.outcome == "pass", result.log
        assert result.total >= 8
        found += 1
    assert found == 3


@pytest.mark.parametrize(
    "update,match",
    [
        (
            {"kind": "module", "entrypoint": "solution.py", "language": "typescript"},
            "module tasks are Python",
        ),
        ({"hidden_tests": ["hidden.py"]}, "hidden tests must be"),
        ({"repo": "missing"}, "missing task directory"),
    ],
)
def test_typescript_task_spec_validation(
    tmp_path: Path, update: dict[str, Any], match: str
) -> None:
    task_path = make_ts_task(tmp_path)
    data = yaml.safe_load(task_path.read_text(encoding="utf-8"))
    if update.get("kind") == "module":
        data.pop("repo")
    data.update(update)
    task_path.write_text(yaml.safe_dump(data), encoding="utf-8")
    with pytest.raises(ValueError, match=match):
        load_task(task_path)


def test_typescript_repo_needs_package_json(tmp_path: Path) -> None:
    task_path = make_ts_task(tmp_path)
    (task_dir(task_path, "repo") / "package.json").unlink()
    with pytest.raises(ValueError, match="need package.json"):
        load_task(task_path)


def test_repo_reference_default_is_a_patch() -> None:
    task = load_task(ROOT / "tasks-ts" / "ts_slugify" / "task.yaml")
    assert task.reference == "reference.patch"
