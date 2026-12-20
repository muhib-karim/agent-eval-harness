"""Pure-Python unified diffs for repository tasks: build a diff from a snapshot, apply one.

Only text files are diffed. VCS metadata, caches and the CLI runner's prompt file are never
part of an agent's diff; a patch that names them is rejected.
"""

from __future__ import annotations

import difflib
import os
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

IGNORED_DIRS = frozenset(
    {".git", "__pycache__", ".pytest_cache", "node_modules", ".mypy_cache", ".ruff_cache"}
)
# The CLI runner writes the agent's prompt into the workdir; it is not an agent change.
IGNORED_FILES = frozenset({"_agent_prompt.txt"})
CONTEXT_LINES = 3
_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
_NO_NEWLINE = "\\ No newline at end of file"
_METADATA_PREFIXES = (
    "index ",
    "new file mode ",
    "deleted file mode ",
    "old mode ",
    "new mode ",
    "similarity index ",
    "dissimilarity index ",
)
_UNSUPPORTED_PREFIXES = (
    "rename from ",
    "rename to ",
    "copy from ",
    "copy to ",
    "Binary files ",
    "GIT binary patch",
)


class PatchError(ValueError):
    """A diff is malformed, touches a forbidden path, or does not apply."""


def _iter_files(root: Path) -> list[tuple[str, Path]]:
    files: list[tuple[str, Path]] = []
    if not root.is_dir():
        return files
    for current, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(name for name in dirnames if name not in IGNORED_DIRS)
        here = Path(current)
        for name in sorted(filenames):
            path = here / name
            rel = path.relative_to(root)
            if len(rel.parts) == 1 and name in IGNORED_FILES:
                continue
            if path.is_symlink() or not path.is_file():
                continue
            files.append((rel.as_posix(), path))
    files.sort()
    return files


def snapshot_files(root: Path) -> list[Path]:
    """Every file of a repository snapshot that an agent's diff may touch."""
    return [path for _, path in _iter_files(root)]


def _text(path: Path) -> str | None:
    data = path.read_bytes()
    if b"\0" in data:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def snapshot_text(root: Path) -> str:
    """The snapshot's text files, labelled by path, for an HTTP runner's prompt."""
    parts: list[str] = []
    for rel, path in _iter_files(root):
        text = _text(path)
        if text is None:
            continue
        parts.append(f"--- {rel} ---\n{text}")
        if not text.endswith("\n"):
            parts.append("\n")
    return "\n".join(parts)


def _emit(prefix: str, line: str) -> str:
    if line.endswith("\n"):
        return prefix + line
    return f"{prefix}{line}\n{_NO_NEWLINE}\n"


def _range(start: int, count: int) -> str:
    # SequenceMatcher offsets are 0-based; a unified diff is 1-based, and an empty side
    # names the line before the insertion point ("-0,0" for a new file).
    return f"{start},0" if count == 0 else f"{start + 1},{count}"


def _hunks(old: list[str], new: list[str]) -> str:
    matcher = difflib.SequenceMatcher(None, old, new, autojunk=False)
    parts: list[str] = []
    for group in matcher.get_grouped_opcodes(CONTEXT_LINES):
        old_start = group[0][1]
        new_start = group[0][3]
        old_count = group[-1][2] - old_start
        new_count = group[-1][4] - new_start
        parts.append(f"@@ -{_range(old_start, old_count)} +{_range(new_start, new_count)} @@\n")
        for tag, i1, i2, j1, j2 in group:
            if tag == "equal":
                parts.extend(_emit(" ", line) for line in old[i1:i2])
            if tag in ("delete", "replace"):
                parts.extend(_emit("-", line) for line in old[i1:i2])
            if tag in ("insert", "replace"):
                parts.extend(_emit("+", line) for line in new[j1:j2])
    return "".join(parts)


def snapshot_diff(snapshot: Path, workdir: Path) -> str:
    """Unified diff turning the ``snapshot`` tree into the ``workdir`` tree."""
    old_files = dict(_iter_files(snapshot))
    new_files = dict(_iter_files(workdir))
    parts: list[str] = []
    for rel in sorted(old_files.keys() | new_files.keys()):
        old_path = old_files.get(rel)
        new_path = new_files.get(rel)
        old_text = _text(old_path) if old_path is not None else None
        new_text = _text(new_path) if new_path is not None else None
        if old_path is not None and old_text is None:
            continue
        if new_path is not None and new_text is None:
            continue
        if old_text == new_text:
            continue
        old_lines = old_text.splitlines(keepends=True) if old_text else []
        new_lines = new_text.splitlines(keepends=True) if new_text else []
        parts.append(f"diff --git a/{rel} b/{rel}\n")
        parts.append(f"--- {'a/' + rel if old_path is not None else '/dev/null'}\n")
        parts.append(f"+++ {'b/' + rel if new_path is not None else '/dev/null'}\n")
        parts.extend(_hunks(old_lines, new_lines))
    return "".join(parts)


@dataclass(frozen=True)
class _Hunk:
    old_start: int
    old_count: int
    new_start: int
    new_count: int
    old_lines: list[str]
    new_lines: list[str]


@dataclass(frozen=True)
class _FilePatch:
    old_path: str | None
    new_path: str | None
    hunks: list[_Hunk]


def _safe_rel(value: str) -> str:
    if not value or "\\" in value or "\0" in value:
        raise PatchError("unsafe path in diff")
    pure = PurePosixPath(value)
    if pure.is_absolute() or not pure.parts or any(part in ("", ".", "..") for part in pure.parts):
        raise PatchError(f"unsafe path in diff: {value}")
    if pure.parts[0] in IGNORED_DIRS or (len(pure.parts) == 1 and pure.parts[0] in IGNORED_FILES):
        raise PatchError(f"path is not part of the agent's diff: {value}")
    return pure.as_posix()


def _patch_path(raw: str) -> str | None:
    value = raw.rstrip("\r\n").split("\t", 1)[0].strip()
    if value == "/dev/null":
        return None
    if value.startswith('"'):
        raise PatchError("quoted paths are not supported")
    if value.startswith(("a/", "b/")):
        value = value[2:]
    return _safe_rel(value)


def _strip_newline(old_lines: list[str], new_lines: list[str], prefix: str) -> None:
    if prefix in (" ", "-") and old_lines and old_lines[-1].endswith("\n"):
        old_lines[-1] = old_lines[-1][:-1]
    if prefix in (" ", "+") and new_lines and new_lines[-1].endswith("\n"):
        new_lines[-1] = new_lines[-1][:-1]


def _parse_hunk(lines: list[str], index: int) -> tuple[_Hunk, int]:
    match = _HUNK.match(lines[index])
    if match is None:
        raise PatchError("malformed hunk header")
    old_start = int(match[1])
    old_count = int(match[2]) if match[2] is not None else 1
    new_start = int(match[3])
    new_count = int(match[4]) if match[4] is not None else 1
    index += 1
    old_lines: list[str] = []
    new_lines: list[str] = []
    previous = ""
    while len(old_lines) < old_count or len(new_lines) < new_count:
        if index >= len(lines):
            raise PatchError("truncated hunk")
        body = lines[index]
        index += 1
        if body.startswith("\\"):
            _strip_newline(old_lines, new_lines, previous)
            continue
        if not body or body[0] not in " +-":
            raise PatchError("malformed hunk line")
        text = body[1:]
        if body[0] in " -":
            if len(old_lines) >= old_count:
                raise PatchError("hunk has more lines than its header")
            old_lines.append(text)
        if body[0] in " +":
            if len(new_lines) >= new_count:
                raise PatchError("hunk has more lines than its header")
            new_lines.append(text)
        previous = body[0]
    if index < len(lines) and lines[index].startswith("\\"):
        index += 1
        _strip_newline(old_lines, new_lines, previous)
    return _Hunk(old_start, old_count, new_start, new_count, old_lines, new_lines), index


def parse_patch(diff: str) -> list[_FilePatch]:
    """Parse a unified diff (with or without ``diff --git`` headers) without applying it."""
    lines = diff.splitlines(keepends=True)
    index = 0
    patches: list[_FilePatch] = []
    while index < len(lines):
        line = lines[index]
        if line.startswith("diff --git ") or line.startswith(_METADATA_PREFIXES):
            index += 1
        elif line.startswith(_UNSUPPORTED_PREFIXES):
            raise PatchError("renames, copies and binary diffs are not supported")
        elif line.startswith("--- "):
            if index + 1 >= len(lines) or not lines[index + 1].startswith("+++ "):
                raise PatchError("malformed file header")
            old_path = _patch_path(line[4:])
            new_path = _patch_path(lines[index + 1][4:])
            if old_path is None and new_path is None:
                raise PatchError("malformed file header")
            index += 2
            hunks: list[_Hunk] = []
            while index < len(lines) and lines[index].startswith("@@ "):
                hunk, index = _parse_hunk(lines, index)
                hunks.append(hunk)
            patches.append(_FilePatch(old_path, new_path, hunks))
        elif not line.strip():
            index += 1
        else:
            raise PatchError("unexpected line in diff")
    return patches


def apply_patch(root: Path, diff: str) -> None:
    """Apply a unified diff to the files under ``root``; reject paths outside the repo."""
    base = root.resolve()
    for file_patch in parse_patch(diff):
        old_path, new_path = file_patch.old_path, file_patch.new_path
        if old_path is not None and new_path is not None and old_path != new_path:
            raise PatchError("renames are not supported")
        target_rel = new_path if new_path is not None else old_path
        assert target_rel is not None  # parse_patch rejects a header with no path
        target = base / target_rel
        if not target.resolve().is_relative_to(base) or target.is_symlink():
            raise PatchError(f"unsafe path in diff: {target_rel}")
        if old_path is None:
            original: list[str] = []
        else:
            source = base / old_path
            if source.is_symlink() or not source.is_file():
                raise PatchError(f"patch modifies a missing file: {old_path}")
            text = _text(source)
            if text is None:
                raise PatchError(f"cannot patch a binary file: {old_path}")
            original = text.splitlines(keepends=True)
        result: list[str] = []
        cursor = 0
        for hunk in file_patch.hunks:
            position = hunk.old_start if hunk.old_count == 0 else hunk.old_start - 1
            if position < cursor or position > len(original):
                raise PatchError(f"hunk does not apply to {target_rel}")
            result.extend(original[cursor:position])
            if original[position : position + len(hunk.old_lines)] != hunk.old_lines:
                raise PatchError(f"hunk does not apply to {target_rel}")
            result.extend(hunk.new_lines)
            cursor = position + len(hunk.old_lines)
        result.extend(original[cursor:])
        if new_path is None:
            target.unlink()
            parent = target.parent
            while parent != base and parent.is_dir() and not any(parent.iterdir()):
                parent.rmdir()
                parent = parent.parent
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("".join(result), encoding="utf-8", newline="")
