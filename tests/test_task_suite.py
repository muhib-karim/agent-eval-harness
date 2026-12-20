"""Every bundled task is solvable, and its hidden tests actually test something.

Reference solutions live in tests/fixtures/reference/<task_id>.py (module tasks) or
<task_id>.patch (repository tasks), outside the shipped task directories, and are used only
here and by the offline mock demo.
"""

import asyncio
import shutil
import tempfile
from pathlib import Path

import pytest

from agent_eval.engine import validate_task
from agent_eval.grader import Grade, grade
from agent_eval.specs import TaskSpec, load_task, task_dir

ROOT = Path(__file__).resolve().parent.parent
REFERENCES = ROOT / "tests" / "fixtures" / "reference"
TASK_PATHS = sorted(
    [*(ROOT / "tasks").glob("*/task.yaml"), *(ROOT / "tasks-ts").glob("*/task.yaml")]
)
TASKS = [(path, load_task(path)) for path in TASK_PATHS]
MODULE_PATHS = [path for path, task in TASKS if task.kind == "module"]
REPO_PATHS = [path for path, task in TASKS if task.kind == "repo"]
CATEGORIES = {"algorithms", "parsing", "stateful", "bug-fix", "repository", "typescript"}
EMPTY_MODULE = ""
# Imports succeed and every call returns None, so only tests that assert nothing pass.
PERMISSIVE_STUB = "def __getattr__(name):\n    return lambda *args, **kwargs: None\n"


def reference_path(task: TaskSpec) -> Path:
    suffix = ".patch" if task.kind == "repo" else ".py"
    return REFERENCES / f"{task.id}{suffix}"


def grade_source(task_path: Path, source: str) -> Grade:
    task = load_task(task_path)

    async def run() -> Grade:
        with tempfile.TemporaryDirectory(prefix="agent-eval-suite-") as directory:
            workdir = Path(directory)
            (workdir / task.module_entrypoint).write_text(source, encoding="utf-8")
            return await grade(task, task_path, workdir)

    return asyncio.run(run())


def grade_snapshot(task_path: Path) -> Grade:
    """Grade a repository task with no agent changes: the snapshot as shipped."""
    task = load_task(task_path)

    async def run() -> Grade:
        with tempfile.TemporaryDirectory(prefix="agent-eval-suite-") as directory:
            workdir = Path(directory)
            shutil.copytree(task_dir(task_path, task.repo or ""), workdir, dirs_exist_ok=True)
            return await grade(task, task_path, workdir)

    return asyncio.run(run())


def test_suite_shape() -> None:
    tasks = [task for _, task in TASKS]
    assert len(tasks) >= 22
    assert {task.category for task in tasks} == CATEGORIES
    assert sum(task.category == "bug-fix" for task in tasks) >= 4
    assert sum(task.kind == "repo" for task in tasks) >= 3
    assert sum(task.language == "typescript" for task in tasks) >= 3
    for task in tasks:
        assert (task.starter is not None) == (task.category == "bug-fix"), task.id
        if task.kind == "repo":
            assert task.repo is not None and task.entrypoint is None, task.id


def test_references_are_kept_out_of_task_directories() -> None:
    for path, task in TASKS:
        assert not (path.parent / task.reference).exists(), task.id
        assert reference_path(task).is_file(), task.id
    assert {p.stem for p in REFERENCES.glob("*.py")} == {
        task.id for _, task in TASKS if task.kind == "module"
    }
    assert {p.stem for p in REFERENCES.glob("*.patch")} == {
        task.id for _, task in TASKS if task.kind == "repo"
    }


@pytest.mark.parametrize("task_path", TASK_PATHS, ids=lambda p: p.parent.name)
def test_reference_passes_every_hidden_test(task_path: Path) -> None:
    task = load_task(task_path)
    result = asyncio.run(validate_task(task_path, reference_path(task)))
    assert result.outcome == "pass", result.log
    assert result.total >= 8


@pytest.mark.parametrize("task_path", MODULE_PATHS, ids=lambda p: p.parent.name)
@pytest.mark.parametrize("source", [EMPTY_MODULE, PERMISSIVE_STUB], ids=["empty", "stub"])
def test_no_hidden_test_passes_on_a_stub(task_path: Path, source: str) -> None:
    result = grade_source(task_path, source)
    assert result.outcome != "pass"
    assert result.passed == 0, result.log


@pytest.mark.parametrize("task_path", REPO_PATHS, ids=lambda p: p.parent.name)
def test_unmodified_repository_fails_hidden_tests(task_path: Path) -> None:
    task = load_task(task_path)
    result = grade_snapshot(task_path)
    assert result.outcome != "pass", result.log
    assert result.passed < result.total
    assert result.diff == ""
    if task.language == "typescript":
        # A starter that throws is a stub: no hidden test may pass on it.
        assert result.passed == 0, result.log
    else:
        # Python repository tasks keep regression tests passing on the buggy snapshot.
        assert 0 < result.passed < result.total, result.log


@pytest.mark.parametrize(
    "task_path",
    [p for p in MODULE_PATHS if load_task(p).starter is not None],
    ids=lambda p: p.parent.name,
)
def test_bug_fix_starter_fails_the_bug_and_passes_regressions(task_path: Path) -> None:
    task = load_task(task_path)
    assert task.starter is not None
    result = grade_source(task_path, (task_path.parent / task.starter).read_text("utf-8"))
    assert result.outcome == "fail", result.log
    assert 0 < result.passed < result.total
