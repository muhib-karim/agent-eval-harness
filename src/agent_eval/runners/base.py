"""Public extension contract. Runners generate files; graders own the tests."""

from __future__ import annotations

import re
import textwrap
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Protocol

from agent_eval.patch import PatchError, parse_patch, snapshot_text
from agent_eval.specs import TaskSpec


@dataclass(frozen=True)
class Generation:
    raw_output: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    cost_usd: float | None = None
    # One short reason per transient provider error that was retried, e.g. "http_429".
    retry_reasons: tuple[str, ...] = ()


class RunnerError(Exception):
    """A sanitized generation failure, optionally including partial output."""

    def __init__(
        self,
        message: str,
        *,
        raw_output: str = "",
        timed_out: bool = False,
        generation: Generation | None = None,
        retry_reasons: Sequence[str] = (),
    ) -> None:
        super().__init__(message)
        generation = generation or Generation(raw_output)
        if retry_reasons:
            generation = replace(generation, retry_reasons=tuple(retry_reasons))
        self.generation = generation
        self.raw_output = self.generation.raw_output
        self.timed_out = timed_out

    @property
    def retry_reasons(self) -> tuple[str, ...]:
        """Retries made before the failure; recorded even though the attempt failed."""
        return self.generation.retry_reasons


class Runner(Protocol):
    async def generate(self, task: TaskSpec, workdir: Path) -> Generation:
        """Write the solution (or apply the diff) in ``workdir``; return output and usage."""


class RunnerFactory(Protocol):
    def __call__(self, options: dict[str, Any], *, task_path: Path) -> Runner:
        """Build a runner from a model's ``options`` for the task at ``task_path``."""


def extract_code(reply: str) -> str:
    """Prefer Python fences, then unlabeled fences; preserve unfenced source.

    Whatever is returned is written to the entrypoint as the model's solution, so it must
    parse as Python. A transcript, a diff or prose in an unlabeled fence is an extraction
    failure, not a solution: accepting it would record misleading evidence and spend the
    attempt on a file that cannot be told apart from a wrong answer."""
    blocks = re.findall(r"^[ \t]*(`{3,}|~{3,})([^\n]*)\n(.*?)^\s*\1\s*$", reply, re.M | re.S)
    for labels in ({"python", "py", "python3"}, {""}):
        # The language is the info string's first word, e.g. "python title=solution.py".
        selected = [body for _, info, body in blocks if _language(info) in labels]
        if selected:
            if not any(body.strip() for body in selected):
                raise RunnerError("model returned empty code", raw_output=reply)
            # Fences nested in Markdown lists are indented along with their contents.
            return _parsed(
                "\n\n".join(textwrap.dedent(body).strip("\n") for body in selected) + "\n", reply
            )
    if blocks:
        raise RunnerError("reply contains no Python or unlabeled code block", raw_output=reply)
    # Some endpoints truncate the final closing fence.
    opening = re.search(r"^\s*(?:`{3,}|~{3,})(?:python3?|py)?\s*\n", reply, re.M)
    code = reply[opening.end() :] if opening else reply
    if not code.strip():
        raise RunnerError("model returned empty code", raw_output=reply)
    return _parsed(code.strip("\n") + "\n", reply)


def _parsed(code: str, reply: str) -> str:
    """``code`` if it is Python, else an extraction failure carrying the raw reply."""
    try:
        # compile(), not ast.parse(): the same grammar check, but it also rejects source
        # that cannot be a module (a bare `return` or `break` parses fine). The grading
        # image may run a newer Python than this host, so source valid only there is
        # still rejected here; the host must run a Python at least as new as the image.
        compile(code, "<solution>", "exec")
    except SyntaxError as exc:
        # The reason is a position, not the offending source, which may hold secrets.
        raise RunnerError(
            f"model reply does not parse as Python (line {exc.lineno}: {exc.msg})",
            raw_output=reply,
        ) from None
    except ValueError as exc:
        # e.g. a source file with a null byte; ast.parse refuses it rather than raising
        # SyntaxError. Still an extraction failure, never a solution.
        raise RunnerError(
            f"model reply does not parse as Python ({type(exc).__name__})", raw_output=reply
        ) from None
    return code


def _language(info: str) -> str:
    words = info.strip().strip("{}").split()
    return words[0].lstrip(".").lower() if words else ""


def _looks_like_diff(body: str) -> bool:
    head = body.lstrip("\n")
    return head.startswith("diff --git ") or (
        head.startswith("--- ") and "\n+++ " in head and "\n@@ " in head
    )


def extract_diff(reply: str) -> str:
    """The unified diff in a reply's ```diff / ```patch block, else an unlabeled diff block.

    The diff is parsed before it is accepted, so a transcript or prose in a diff fence is an
    extraction failure rather than a patch that silently changes nothing."""
    blocks = re.findall(r"^[ \t]*(`{3,}|~{3,})([^\n]*)\n(.*?)^\s*\1\s*$", reply, re.M | re.S)
    selected = [body for _, info, body in blocks if _language(info) in {"diff", "patch"}]
    if not selected:
        selected = [
            body for _, info, body in blocks if _language(info) == "" and _looks_like_diff(body)
        ]
    if not selected:
        raise RunnerError("reply contains no diff or patch code block", raw_output=reply)
    diff = "\n".join(textwrap.dedent(body).strip("\n") for body in selected) + "\n"
    try:
        parse_patch(diff)
    except PatchError as exc:
        raise RunnerError(
            f"model reply is not a valid unified diff ({exc})", raw_output=reply
        ) from None
    return diff


def generation_prompt(
    task: TaskSpec, starter_source: str | None = None, *, workdir: Path | None = None
) -> str:
    if task.kind == "repo":
        snapshot = snapshot_text(workdir) if workdir is not None else ""
        return (
            "Work in the repository below to complete the task. The grader applies a unified "
            "diff of your changes to a clean copy of the repository.\n"
            "Return the complete unified diff (git style: ---/+++ headers and @@ hunks) in a "
            "single diff code block; do not return whole files or prose.\n\n"
            f"{task.prompt}\n\nRepository snapshot:\n\n{snapshot}"
        )
    entrypoint = task.module_entrypoint
    if starter_source is None:
        return (
            f"Implement this Python task in {entrypoint}. "
            "Use only the Python standard library.\n"
            "Return the complete source code in a single Python code block.\n\n" + task.prompt
        )
    return (
        f"Fix the bug described below in {entrypoint}. Use only the Python standard library.\n"
        "Return the complete fixed module in a single Python code block.\n\n"
        f"{task.prompt}\n\nCurrent {entrypoint}:\n\n```python\n{starter_source}```\n"
    )


def starter_source(task: TaskSpec, workdir: Path) -> str | None:
    """The bug-fix starter the engine placed at the entrypoint, if the task has one."""
    if task.starter is None:
        return None
    path = workdir / task.module_entrypoint
    return path.read_text(encoding="utf-8") if path.is_file() else None
