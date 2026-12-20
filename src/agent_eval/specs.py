"""Strict file formats and deterministic task discovery."""

from __future__ import annotations

import glob
import re
from pathlib import Path
from typing import Annotated, Any, Literal, TypeVar

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from agent_eval.isolation import IsolationOptions
from agent_eval.retry import RetryPolicy

PositiveSeconds = Annotated[float, Field(gt=0, allow_inf_nan=False)]
TaskKind = Literal["module", "repo"]
TaskLanguage = Literal["python", "typescript"]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TaskSpec(StrictModel):
    id: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]*$")
    title: str = Field(min_length=1)
    prompt: str = Field(min_length=1)
    # module: one Python file written by the agent and graded by pytest.
    # repo: a repository snapshot the agent edits; the grader applies the agent's diff to a
    # fresh copy of the snapshot, adds the hidden tests and runs them (pytest or npm test).
    kind: TaskKind = "module"
    language: TaskLanguage = "python"
    # Module tasks: the file the agent writes. Repository tasks have no entrypoint.
    entrypoint: str | None = None
    hidden_tests: list[str] = Field(min_length=1)
    # Repository tasks: directory snapshot relative to the task directory.
    repo: str | None = None
    reference: str = "reference.py"
    # Bug-fix module tasks ship the code to repair, placed at the entrypoint before generation.
    starter: str | None = None
    timeout_s: PositiveSeconds = 10
    tags: list[str] = Field(default_factory=list)
    # Groups tasks in the per-category breakdown; reports call missing ones "uncategorized".
    category: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_-]*$")

    @field_validator("entrypoint")
    @classmethod
    def valid_entrypoint(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]*\.py", value):
            raise ValueError("entrypoint must be a plain Python module filename")
        if value in {"conftest.py", "pytest.py", "sitecustomize.py", "usercustomize.py"}:
            raise ValueError("entrypoint collides with test infrastructure")
        return value

    @model_validator(mode="after")
    def consistent_kind(self) -> TaskSpec:
        if self.kind == "module":
            if self.language != "python":
                raise ValueError("module tasks are Python; use kind: repo for other languages")
            if self.entrypoint is None:
                raise ValueError("module tasks need an entrypoint")
            if self.repo is not None:
                raise ValueError("repo applies only to kind: repo")
            return self
        if self.repo is None:
            raise ValueError("repo tasks need a repo snapshot directory")
        if self.entrypoint is not None:
            raise ValueError("repo tasks have no entrypoint; the agent edits the snapshot")
        if self.starter is not None:
            raise ValueError("repo tasks ship their starting point as the snapshot")
        if "reference" not in self.model_fields_set:
            self.reference = "reference.patch"
        if self.language == "typescript" and any(
            not filename.endswith(".test.ts") for filename in self.hidden_tests
        ):
            raise ValueError("typescript hidden tests must be *.test.ts files")
        return self

    @property
    def module_entrypoint(self) -> str:
        if self.entrypoint is None:
            raise ValueError("repository tasks have no entrypoint")
        return self.entrypoint


class ModelSpec(StrictModel):
    name: str = Field(min_length=1)
    runner: str = Field(min_length=1)
    options: dict[str, Any] = Field(default_factory=dict)


class RunConfig(StrictModel):
    models: list[ModelSpec] = Field(min_length=1)
    tasks: list[str] = Field(min_length=1)
    repeats: int = Field(default=1, ge=1, strict=True)
    concurrency: int = Field(default=1, ge=1, strict=True)
    isolation: IsolationOptions = Field(default_factory=IsolationOptions)
    # Backoff for transient provider errors; applies to the HTTP runners only.
    retry: RetryPolicy = Field(default_factory=RetryPolicy)

    @field_validator("models")
    @classmethod
    def unique_names(cls, value: list[ModelSpec]) -> list[ModelSpec]:
        if len({item.name for item in value}) != len(value):
            raise ValueError("model names must be unique")
        return value


_Model = TypeVar("_Model", bound=BaseModel)


def read_yaml(path: Path) -> Any:
    with path.open(encoding="utf-8") as stream:
        return yaml.safe_load(stream)


def _parse(model: type[_Model], path: Path) -> _Model:
    try:
        return model.model_validate(read_yaml(path))
    except (ValidationError, yaml.YAMLError) as exc:
        exc.add_note(f"in {path}")
        raise


def load_config(path: Path) -> RunConfig:
    return _parse(RunConfig, path)


def task_file(task_path: Path, filename: str) -> Path:
    """Reject missing files and paths/symlinks outside the task directory."""
    root = task_path.resolve().parent
    candidate = (root / filename).resolve()
    if Path(filename).is_absolute() or not candidate.is_relative_to(root):
        raise ValueError(f"task file must stay inside its directory: {filename}")
    if not candidate.is_file():
        raise ValueError(f"missing task file: {filename}")
    return candidate


def task_dir(task_path: Path, dirname: str) -> Path:
    """Reject missing directories and paths/symlinks outside the task directory."""
    root = task_path.resolve().parent
    candidate = (root / dirname).resolve()
    if Path(dirname).is_absolute() or not candidate.is_relative_to(root):
        raise ValueError(f"task directory must stay inside its directory: {dirname}")
    if not candidate.is_dir():
        raise ValueError(f"missing task directory: {dirname}")
    if not any(candidate.iterdir()):
        raise ValueError(f"empty task directory: {dirname}")
    return candidate


def load_task(path: Path, *, require_reference: bool = False) -> TaskSpec:
    spec = _parse(TaskSpec, path)
    if len(set(spec.hidden_tests)) != len(spec.hidden_tests):
        raise ValueError("hidden_tests contains duplicates")
    for filename in spec.hidden_tests:
        task_file(path, filename)
    if spec.starter is not None:
        task_file(path, spec.starter)
    if spec.repo is not None:
        repo = task_dir(path, spec.repo)
        for entry in repo.rglob("*"):
            if entry.is_symlink():
                raise ValueError(
                    f"repo snapshot must not contain symlinks: {entry.relative_to(repo)}"
                )
        if spec.language == "typescript" and not (repo / "package.json").is_file():
            raise ValueError("typescript repository tasks need package.json in the repo snapshot")
    if require_reference:
        task_file(path, spec.reference)
    return spec


def discover_tasks(patterns: list[str], base: Path) -> list[tuple[Path, TaskSpec]]:
    paths: set[Path] = set()
    for pattern in patterns:
        # root_dir keeps glob metacharacters in the config's own path from being expanded.
        found = glob.glob(pattern, root_dir=base, recursive=True)
        matches = [(base / p).resolve() for p in found]
        if not matches:
            raise ValueError(f"task glob matched no files: {pattern}")
        paths.update(matches)
    tasks = [(path, load_task(path)) for path in sorted(paths)]
    if len({task.id for _, task in tasks}) != len(tasks):
        raise ValueError("task ids must be unique")
    return tasks
