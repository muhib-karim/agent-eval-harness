"""Patch-graded repository tasks: diff math, grading, runners and the fake-CLI integration."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml

from agent_eval.engine import run_config, validate_task
from agent_eval.grader import grade
from agent_eval.patch import PatchError, apply_patch, parse_patch, snapshot_diff
from agent_eval.results import load_attempts
from agent_eval.runners.base import RunnerError, extract_diff, generation_prompt
from agent_eval.runners.http import HTTPRunner
from agent_eval.specs import load_task, task_dir

BUGGY = "def add(a, b):\n    return a - b\n"
FIXED = "def add(a, b):\n    return a + b\n"


def make_repo_task(tmp_path: Path, *, timeout_s: float = 60) -> Path:
    directory = tmp_path / "repo_task"
    repo = directory / "repo"
    (repo / "lib").mkdir(parents=True)
    (repo / "lib" / "__init__.py").write_text("", encoding="utf-8")
    (repo / "lib" / "calc.py").write_text(BUGGY, encoding="utf-8")
    (repo / "README.md").write_text("# Calc\n", encoding="utf-8")
    (repo / "tests").mkdir()
    (repo / "tests" / "test_calc.py").write_text(
        "from lib.calc import add\n\n\ndef test_add():\n    assert add(1, 2) == 3\n",
        encoding="utf-8",
    )
    hidden = ["import pytest", "from lib.calc import add", ""]
    for index in range(8):
        hidden.append(f"def test_add_{index}():\n    assert add({index}, 1) == {index + 1}\n")
    hidden.append("def test_negative():\n    assert add(-1, -1) == -2\n")
    (directory / "hidden_tests.py").write_text("\n".join(hidden), encoding="utf-8")
    (directory / "task.yaml").write_text(
        yaml.safe_dump(
            {
                "id": "calc_repo",
                "title": "Fix add",
                "prompt": "lib/calc.py add() subtracts; make it add.",
                "kind": "repo",
                "repo": "repo",
                "hidden_tests": ["hidden_tests.py"],
                "category": "repository",
                "timeout_s": timeout_s,
            }
        ),
        encoding="utf-8",
    )
    return directory / "task.yaml"


def copy_snapshot(task_path: Path, destination: Path) -> None:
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


def fix_calc(workdir: Path) -> None:
    (workdir / "lib" / "calc.py").write_text(FIXED, encoding="utf-8")


def tree(root: Path) -> dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def test_snapshot_diff_round_trip(tmp_path: Path) -> None:
    snapshot = tmp_path / "snapshot"
    (snapshot / "pkg").mkdir(parents=True)
    (snapshot / "pkg" / "a.py").write_text("one\ntwo\nthree\n", encoding="utf-8")
    (snapshot / "pkg" / "b.py").write_text("keep\n", encoding="utf-8")
    (snapshot / "remove.txt").write_text("bye\n", encoding="utf-8")
    (snapshot / "nonewline.txt").write_text("old", encoding="utf-8")
    workdir = tmp_path / "work"
    (workdir / "pkg").mkdir(parents=True)
    (workdir / "pkg" / "a.py").write_text("one\nTWO\nthree\nfour\n", encoding="utf-8")
    (workdir / "pkg" / "b.py").write_text("keep\n", encoding="utf-8")
    (workdir / "pkg" / "new.py").write_text("new\n", encoding="utf-8")
    (workdir / "empty.txt").write_text("", encoding="utf-8")
    (workdir / "nonewline.txt").write_text("new", encoding="utf-8")

    diff = snapshot_diff(snapshot, workdir)
    assert "diff --git a/pkg/a.py b/pkg/a.py" in diff
    assert "--- a/remove.txt" in diff and "+++ /dev/null" in diff
    assert "--- /dev/null" in diff and "+++ b/pkg/new.py" in diff
    assert "\\ No newline at end of file" in diff
    applied = tmp_path / "applied"
    copy_snapshot_tree(snapshot, applied)
    apply_patch(applied, diff)
    assert tree(applied) == tree(workdir)


def copy_snapshot_tree(source: Path, destination: Path) -> None:
    import shutil

    shutil.copytree(source, destination, dirs_exist_ok=True)


def test_snapshot_diff_ignores_metadata_and_prompt_file(tmp_path: Path) -> None:
    snapshot = tmp_path / "snapshot"
    snapshot.mkdir()
    (snapshot / "x.py").write_text("x = 1\n", encoding="utf-8")
    workdir = tmp_path / "work"
    copy_snapshot_tree(snapshot, workdir)
    (workdir / ".git").mkdir()
    (workdir / ".git" / "config").write_text("secret\n", encoding="utf-8")
    (workdir / "__pycache__").mkdir()
    (workdir / "__pycache__" / "x.pyc").write_bytes(b"\0binary")
    (workdir / "node_modules").mkdir()
    (workdir / "node_modules" / "x.js").write_text("x\n", encoding="utf-8")
    (workdir / "_agent_prompt.txt").write_text("prompt\n", encoding="utf-8")
    (workdir / "binary.bin").write_bytes(b"\0\1\2")
    assert snapshot_diff(snapshot, workdir) == ""


def test_snapshot_diff_skips_binary_files_on_both_sides(tmp_path: Path) -> None:
    snapshot = tmp_path / "snapshot"
    snapshot.mkdir()
    (snapshot / "data.bin").write_bytes(b"\0\1")
    (snapshot / "latin.txt").write_bytes(b"\xff\xfe")
    (snapshot / "gone.bin").write_bytes(b"\0\3")
    workdir = tmp_path / "work"
    copy_snapshot_tree(snapshot, workdir)
    (workdir / "data.bin").write_bytes(b"\0\2")
    (workdir / "latin.txt").write_bytes(b"\xff\xfd")
    assert snapshot_diff(snapshot, workdir) == ""
    from agent_eval.patch import snapshot_files, snapshot_text

    assert snapshot_files(tmp_path / "absent") == []
    assert snapshot_text(snapshot) == ""


@pytest.mark.parametrize(
    "diff",
    [
        "--- a/../evil\n+++ b/../evil\n@@ -0,0 +1 @@\n+x\n",
        "--- /etc/passwd\n+++ /etc/passwd\n@@ -1 +1 @@\n-a\n+b\n",
        "--- a/node_modules/x.js\n+++ b/node_modules/x.js\n@@ -0,0 +1 @@\n+x\n",
        "--- a/_agent_prompt.txt\n+++ b/_agent_prompt.txt\n@@ -0,0 +1 @@\n+x\n",
        '--- "a/x y.py"\n+++ "b/x y.py"\n@@ -0,0 +1 @@\n+x\n',
        "--- a/.git/config\n+++ b/.git/config\n@@ -0,0 +1 @@\n+x\n",
        "--- a/x\\y\n+++ b/x\\y\n@@ -0,0 +1 @@\n+x\n",
        "--- a/x\n+++ b/x\n@@ -0,0 +1 @@\n+x\nrename from x\n",
    ],
)
def test_patch_rejects_unsafe_and_unsupported_paths(tmp_path: Path, diff: str) -> None:
    (tmp_path / "x").write_text("x\n", encoding="utf-8")
    with pytest.raises(PatchError):
        apply_patch(tmp_path, diff)


@pytest.mark.parametrize(
    "diff",
    [
        "not a diff\n",
        "--- a/x\n",
        "--- a/x\n+++ b/x\n@@ nonsense\n",
        "--- a/x\n+++ b/x\n@@ -1 +1 @@\n",
        "--- a/x\n+++ b/x\n@@ -1 +1 @@\n?bad\n",
        "--- a/x\n+++ b/x\n@@ -1,2 +1 @@\n-x\n",
        "--- a/x\n+++ b/x\n@@ -1 +2 @@\n-x\n-y\n+b\n",
        "--- a/x\n+++ b/x\n@@ -1 +1,2 @@\n+x\n+y\n+z\n",
        "--- /dev/null\n+++ /dev/null\n@@ -0,0 +1 @@\n+x\n",
        "diff --git a/x b/x\nrename from x\nrename to y\n",
        "diff --git a/x b/x\nBinary files a/x and b/x differ\n",
        "--- a/x\n+++ b/x\n@@ -1 +1 @@\n-a\n+b\nextra\n",
    ],
)
def test_malformed_patches_are_rejected(diff: str) -> None:
    with pytest.raises(PatchError):
        parse_patch(diff)


def test_patch_rejects_bad_context_missing_file_and_rename(tmp_path: Path) -> None:
    (tmp_path / "x.py").write_text("a\nb\nc\n", encoding="utf-8")
    wrong_context = "--- a/x.py\n+++ b/x.py\n@@ -1,3 +1,3 @@\n a\n-X\n+Y\n c\n"
    with pytest.raises(PatchError, match="hunk does not apply"):
        apply_patch(tmp_path, wrong_context)
    missing = "--- a/absent.py\n+++ b/absent.py\n@@ -1 +1 @@\n-a\n+b\n"
    with pytest.raises(PatchError, match="missing file"):
        apply_patch(tmp_path, missing)
    rename = "--- a/x.py\n+++ b/y.py\n@@ -1,3 +1,3 @@\n a\n-b\n+c\n d\n"
    with pytest.raises(PatchError, match="renames"):
        apply_patch(tmp_path, rename)
    (tmp_path / "bin.dat").write_bytes(b"\0a")
    binary = "--- a/bin.dat\n+++ b/bin.dat\n@@ -1 +1 @@\n-a\n+b\n"
    with pytest.raises(PatchError, match="binary"):
        apply_patch(tmp_path, binary)
    (tmp_path / "link.py").symlink_to(tmp_path / "x.py")
    linked = "--- a/link.py\n+++ b/link.py\n@@ -1,3 +1,3 @@\n a\n-b\n+c\n d\n"
    with pytest.raises(PatchError, match="unsafe path"):
        apply_patch(tmp_path, linked)
    past_end = "--- a/x.py\n+++ b/x.py\n@@ -9 +9 @@\n-a\n+b\n"
    with pytest.raises(PatchError, match="hunk does not apply"):
        apply_patch(tmp_path, past_end)
    backwards = "--- a/x.py\n+++ b/x.py\n@@ -3 +3 @@\n-c\n+C\n@@ -1 +1 @@\n-a\n+A\n"
    with pytest.raises(PatchError, match="hunk does not apply"):
        apply_patch(tmp_path, backwards)


def test_git_style_headers_and_no_newline_marker(tmp_path: Path) -> None:
    (tmp_path / "x.txt").write_text("old", encoding="utf-8")
    diff = (
        "diff --git a/x.txt b/x.txt\n"
        "index 1111111..2222222 100644\n"
        "--- a/x.txt\n"
        "+++ b/x.txt\n"
        "@@ -1 +1 @@\n"
        "-old\n"
        "\\ No newline at end of file\n"
        "+new\n"
        "\\ No newline at end of file\n"
    )
    apply_patch(tmp_path, diff)
    assert (tmp_path / "x.txt").read_text(encoding="utf-8") == "new"


def test_unprefixed_unified_diff_applies(tmp_path: Path) -> None:
    (tmp_path / "x.txt").write_text("old\n", encoding="utf-8")
    apply_patch(tmp_path, "--- x.txt\n+++ x.txt\n@@ -1 +1 @@\n-old\n+new\n")
    assert (tmp_path / "x.txt").read_text(encoding="utf-8") == "new\n"


def test_empty_diff_changes_nothing(tmp_path: Path) -> None:
    (tmp_path / "x.txt").write_text("x\n", encoding="utf-8")
    apply_patch(tmp_path, "")
    apply_patch(tmp_path, "\n")
    assert (tmp_path / "x.txt").read_text(encoding="utf-8") == "x\n"


def test_delete_removes_empty_parent_directories(tmp_path: Path) -> None:
    (tmp_path / "deep" / "dir").mkdir(parents=True)
    (tmp_path / "deep" / "dir" / "x.txt").write_text("x\n", encoding="utf-8")
    diff = "--- a/deep/dir/x.txt\n+++ /dev/null\n@@ -1 +0,0 @@\n-x\n"
    apply_patch(tmp_path, diff)
    assert not (tmp_path / "deep").exists()


def test_extract_diff_accepts_labelled_and_unlabelled_blocks() -> None:
    body = "--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-a\n+b\n"
    assert extract_diff(f"```diff\n{body}```") == body
    assert extract_diff(f"```patch\n{body}```") == body
    assert extract_diff(f"```\n{body}```") == body
    git_body = "diff --git a/x.py b/x.py\n--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-a\n+b\n"
    assert extract_diff(f"```\n{git_body}```") == git_body


@pytest.mark.parametrize(
    "reply",
    [
        "just prose",
        "```python\nprint(1)\n```",
        "```diff\nnot a diff\n```",
        "```\nnot a diff\n```",
        "```diff\n--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-a\n+b\n",
    ],
)
def test_extract_diff_rejects_non_diffs(reply: str) -> None:
    with pytest.raises(RunnerError):
        extract_diff(reply)


def test_repo_prompt_lists_snapshot(tmp_path: Path) -> None:
    task_path = make_repo_task(tmp_path)
    task = load_task(task_path)
    workdir = tmp_path / "work"
    copy_snapshot(task_path, workdir)
    prompt = generation_prompt(task, None, workdir=workdir)
    assert "single diff code block" in prompt
    assert "lib/calc.py add() subtracts" in prompt
    assert "--- lib/calc.py ---" in prompt and BUGGY in prompt
    assert generation_prompt(task).startswith("Work in the repository below")


def test_grade_repo_applies_diff_and_runs_hidden_tests(tmp_path: Path) -> None:
    task_path = make_repo_task(tmp_path)
    task = load_task(task_path)
    workdir = tmp_path / "work"
    copy_snapshot(task_path, workdir)
    fix_calc(workdir)
    result = asyncio.run(grade(task, task_path, workdir))
    assert result.outcome == "pass", result.log
    assert (result.passed, result.total) == (9, 9)
    assert result.diff is not None
    assert "-    return a - b" in result.diff and "+    return a + b" in result.diff
    # The workdir now holds the snapshot plus the agent's diff, not the agent's other files.
    assert (workdir / "lib" / "calc.py").read_text(encoding="utf-8") == FIXED


def test_grade_repo_unmodified_snapshot_fails(tmp_path: Path) -> None:
    task_path = make_repo_task(tmp_path)
    task = load_task(task_path)
    workdir = tmp_path / "work"
    copy_snapshot(task_path, workdir)
    result = asyncio.run(grade(task, task_path, workdir))
    assert result.outcome == "fail", result.log
    assert (result.passed, result.total) == (0, 9)
    assert result.diff == ""


def test_grade_repo_ignores_agent_test_tampering(tmp_path: Path) -> None:
    task_path = make_repo_task(tmp_path)
    task = load_task(task_path)
    workdir = tmp_path / "work"
    copy_snapshot(task_path, workdir)
    fix_calc(workdir)
    (workdir / "conftest.py").write_text("raise RuntimeError('must not load')\n", encoding="utf-8")
    (workdir / "pytest.ini").write_text("[pytest]\naddopts = --no-such-option\n", encoding="utf-8")
    (workdir / "tests" / "test_000.py").write_text("def test_fake():\n    assert True\n")
    (workdir / "tests" / "test_calc.py").unlink()
    result = asyncio.run(grade(task, task_path, workdir))
    assert result.outcome == "pass", result.log
    assert (result.passed, result.total) == (9, 9)
    assert result.diff is not None and "tests/test_calc.py" in result.diff


def test_grade_repo_diff_and_apply_errors_are_graded_as_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    task_path = make_repo_task(tmp_path)
    task = load_task(task_path)
    workdir = tmp_path / "work"
    copy_snapshot(task_path, workdir)

    def broken_diff(*args: Any, **kwargs: Any) -> str:
        raise OSError("disk gone")

    monkeypatch.setattr("agent_eval.grader.snapshot_diff", broken_diff)
    result = asyncio.run(grade(task, task_path, workdir))
    assert result.outcome == "error" and "Cannot diff" in result.log

    def bad_apply(*args: Any, **kwargs: Any) -> None:
        raise PatchError("nope")

    monkeypatch.undo()
    monkeypatch.setattr("agent_eval.grader.apply_patch", bad_apply)
    result = asyncio.run(grade(task, task_path, workdir))
    assert result.outcome == "error" and "does not apply" in result.log


def test_grade_repo_ignores_agent_symlinks(tmp_path: Path) -> None:
    task_path = make_repo_task(tmp_path)
    task = load_task(task_path)
    workdir = tmp_path / "work"
    copy_snapshot(task_path, workdir)
    # A symlink the agent added is not part of the diff and is not graded.
    (workdir / "escape").symlink_to("/etc/hostname")
    result = asyncio.run(grade(task, task_path, workdir))
    assert result.outcome == "fail"
    assert result.diff == ""


def test_validate_task_with_reference_patch(tmp_path: Path) -> None:
    task_path = make_repo_task(tmp_path)
    patch_file = tmp_path / "reference.patch"
    snapshot = tmp_path / "fixed"
    copy_snapshot(task_path, snapshot)
    fix_calc(snapshot)
    patch_file.write_text(snapshot_diff(task_dir(task_path, "repo"), snapshot), encoding="utf-8")
    result = asyncio.run(validate_task(task_path, patch_file))
    assert result.outcome == "pass", result.log
    bad = tmp_path / "bad.patch"
    bad.write_text("--- a/lib/calc.py\n+++ b/lib/calc.py\n@@ -1,2 +1,2 @@\n-x\n+y\n")
    result = asyncio.run(validate_task(task_path, bad))
    assert result.outcome == "error" and "does not apply" in result.log


def test_mock_runner_applies_reference_patch_and_wrong_changes_nothing(tmp_path: Path) -> None:
    task_path = make_repo_task(tmp_path)
    references = tmp_path / "refs"
    references.mkdir()
    snapshot = tmp_path / "fixed"
    copy_snapshot(task_path, snapshot)
    fix_calc(snapshot)
    (references / "calc_repo.patch").write_text(
        snapshot_diff(task_dir(task_path, "repo"), snapshot), encoding="utf-8"
    )
    config = tmp_path / "config.yaml"
    config.write_text(
        yaml.safe_dump(
            {
                "models": [
                    {
                        "name": "ref",
                        "runner": "mock",
                        "options": {"reference_dir": str(references)},
                    },
                    {"name": "wrong", "runner": "mock", "options": {"variant": "wrong"}},
                ],
                "tasks": [str(task_path)],
                "repeats": 1,
                "concurrency": 2,
            }
        ),
        encoding="utf-8",
    )
    out = tmp_path / "out"
    rows = asyncio.run(run_config(config, out))
    outcomes = {row.model: row.outcome for row in rows}
    assert outcomes == {"ref": "pass", "wrong": "fail"}
    for row in rows:
        artifact = out / row.artifacts
        assert (artifact / "agent.patch").is_file()
        assert not (artifact / "solution.py").exists()
    metadata = json.loads((out / "metadata.json").read_text(encoding="utf-8"))
    hashed = {path for files in metadata["task_hashes"].values() for path in files}
    assert any(path.endswith("repo/lib/calc.py") for path in hashed)
    assert str(references / "calc_repo.patch") in hashed
    # Changing a snapshot file invalidates a resume of the same run.
    (task_dir(task_path, "repo") / "README.md").write_text("# Changed\n", encoding="utf-8")
    with pytest.raises(ValueError, match="task files changed"):
        asyncio.run(run_config(config, out, resume=True))


def test_fake_agent_cli_integration(tmp_path: Path) -> None:
    task_path = make_repo_task(tmp_path)
    agent = tmp_path / "fake_agent.py"
    agent.write_text(
        "import pathlib\n"
        "root = pathlib.Path.cwd()\n"
        "(root / 'lib' / 'calc.py').write_text('def add(a, b):\\n    return a + b\\n')\n"
        "(root / 'notes.txt').write_text('added by agent\\n')\n"
        "print('edited calc.py')\n",
        encoding="utf-8",
    )
    config = tmp_path / "cli.yaml"
    config.write_text(
        yaml.safe_dump(
            {
                "models": [
                    {
                        "name": "fake-agent",
                        "runner": "cli",
                        "options": {
                            "command": [sys.executable, str(agent)],
                            "timeout_s": 30,
                        },
                    }
                ],
                "tasks": [str(task_path)],
                "repeats": 1,
            }
        ),
        encoding="utf-8",
    )
    out = tmp_path / "cli-out"
    rows = asyncio.run(run_config(config, out))
    assert [row.outcome for row in rows] == ["pass"]
    artifact = out / rows[0].artifacts
    patch = (artifact / "agent.patch").read_text(encoding="utf-8")
    assert "+    return a + b" in patch
    assert "notes.txt" in patch
    assert "_agent_prompt.txt" not in patch
    assert "edited calc.py" in (artifact / "model-output.txt").read_text(encoding="utf-8")
    assert not (artifact / "solution.py").exists()


def test_fake_agent_cli_breaking_the_repo_fails(tmp_path: Path) -> None:
    task_path = make_repo_task(tmp_path)
    agent = tmp_path / "bad_agent.py"
    agent.write_text(
        "import pathlib\n"
        "(pathlib.Path.cwd() / 'lib' / 'calc.py').write_text('def add(a, b):\\n    return 0\\n')\n",
        encoding="utf-8",
    )
    config = tmp_path / "cli.yaml"
    config.write_text(
        yaml.safe_dump(
            {
                "models": [
                    {
                        "name": "bad-agent",
                        "runner": "cli",
                        "options": {"command": [sys.executable, str(agent)], "timeout_s": 30},
                    }
                ],
                "tasks": [str(task_path)],
                "repeats": 1,
            }
        ),
        encoding="utf-8",
    )
    rows = asyncio.run(run_config(config, tmp_path / "cli-out"))
    assert [row.outcome for row in rows] == ["fail"]
    assert rows[0].tests_passed == 0 and rows[0].tests_total == 9
    assert load_attempts(tmp_path / "cli-out" / "results.jsonl")[0].outcome == "fail"


def test_http_runner_applies_diff_reply(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    task_path = make_repo_task(tmp_path)
    task = load_task(task_path)
    workdir = tmp_path / "work"
    copy_snapshot(task_path, workdir)
    monkeypatch.setenv("TEST_KEY", "secret-value")
    monkeypatch.setenv("TEST_BASE", "http://example.invalid/v1")
    diff = (
        "--- a/lib/calc.py\n+++ b/lib/calc.py\n@@ -1,2 +1,2 @@\n"
        " def add(a, b):\n-    return a - b\n+    return a + b\n"
    )
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content)["messages"][0]["content"])
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": f"```diff\n{diff}```"}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 20},
            },
        )

    runner = HTTPRunner(
        {"model": "test", "base_url_env": "TEST_BASE", "api_key_env": "TEST_KEY"},
        transport=httpx.MockTransport(handler),
    )
    result = asyncio.run(runner.generate(task, workdir))
    assert result.input_tokens == 10
    assert "Repository snapshot:" in seen[0] and BUGGY in seen[0]
    assert (workdir / "lib" / "calc.py").read_text(encoding="utf-8") == FIXED
    graded = asyncio.run(grade(task, task_path, workdir))
    assert graded.outcome == "pass", graded.log


@pytest.mark.parametrize(
    "content",
    [
        "```python\nprint('not a diff')\n```",
        "```diff\n--- a/lib/calc.py\n+++ b/lib/calc.py\n@@ -1,2 +1,2 @@\n-nope\n+nope\n```",
    ],
)
def test_http_runner_rejects_bad_diff_reply(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, content: str
) -> None:
    task_path = make_repo_task(tmp_path)
    task = load_task(task_path)
    workdir = tmp_path / "work"
    copy_snapshot(task_path, workdir)
    monkeypatch.setenv("TEST_KEY", "secret-value")
    monkeypatch.setenv("TEST_BASE", "http://example.invalid/v1")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    runner = HTTPRunner(
        {"model": "test", "base_url_env": "TEST_BASE", "api_key_env": "TEST_KEY"},
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(RunnerError):
        asyncio.run(runner.generate(task, workdir))


@pytest.mark.parametrize(
    "update,match",
    [
        ({"repo": None}, "need a repo snapshot"),
        ({"entrypoint": "solution.py"}, "no entrypoint"),
        ({"starter": "starter.py"}, "starting point"),
        ({"repo": "../outside"}, "stay inside"),
        ({"repo": "missing"}, "missing task directory"),
    ],
)
def test_repo_task_spec_validation(tmp_path: Path, update: dict[str, Any], match: str) -> None:
    task_path = make_repo_task(tmp_path)
    data = yaml.safe_load(task_path.read_text(encoding="utf-8"))
    data.update(update)
    task_path.write_text(yaml.safe_dump(data), encoding="utf-8")
    with pytest.raises(ValueError, match=match):
        load_task(task_path)


def test_module_task_rejects_repo(tmp_path: Path) -> None:
    task_path = make_repo_task(tmp_path)
    data = yaml.safe_load(task_path.read_text(encoding="utf-8"))
    data.update({"kind": "module", "repo": "repo", "entrypoint": "solution.py"})
    task_path.write_text(yaml.safe_dump(data), encoding="utf-8")
    with pytest.raises(ValueError, match="repo applies only"):
        load_task(task_path)


def test_repo_snapshot_rejects_symlinks_and_empty_directory(tmp_path: Path) -> None:
    task_path = make_repo_task(tmp_path)
    repo = task_dir(task_path, "repo")
    (repo / "link").symlink_to(repo / "README.md")
    with pytest.raises(ValueError, match="symlinks"):
        load_task(task_path)
    (repo / "link").unlink()
    empty = tmp_path / "repo_task" / "empty"
    empty.mkdir()
    data = yaml.safe_load(task_path.read_text(encoding="utf-8"))
    data["repo"] = "empty"
    task_path.write_text(yaml.safe_dump(data), encoding="utf-8")
    with pytest.raises(ValueError, match="empty task directory"):
        load_task(task_path)
