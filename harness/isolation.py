"""SHA-256 manifests that lock exam folders (plus the shared grader) against edits.

Manifest: exams/<exam>/MANIFEST.sha256, one line per file: "<sha256>  <path relative to exams/>".
It covers every file in the exam folder and every .py file in exams/_grader/.
"""

from __future__ import annotations

import hashlib
import os
import stat
from pathlib import Path

MANIFEST = "MANIFEST.sha256"
GRADER_DIR = "_grader"
_SKIP_PARTS = {"__pycache__"}


def _skip(path: Path) -> bool:
    return bool(_SKIP_PARTS & set(path.parts)) or path.suffix == ".pyc" or path.name == MANIFEST


def exam_names(exams_root: Path) -> list[str]:
    return sorted(
        p.name
        for p in Path(exams_root).iterdir()
        if p.is_dir() and not p.name.startswith(("_", "."))
    )


def covered_files(exams_root: Path, exam: str) -> list[Path]:
    root = Path(exams_root)
    files = [p for p in (root / exam).rglob("*") if p.is_file() and not _skip(p.relative_to(root))]
    files += [p for p in (root / GRADER_DIR).rglob("*.py") if not _skip(p.relative_to(root))]
    return sorted(files)


def sha256_file(path: Path) -> str:
    """Hash with CRLF folded to LF, so a Windows checkout and a git worktree hash the same."""
    with open(path, "rb") as fh:
        data = fh.read()
    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()


def compute(exams_root: Path, exam: str) -> dict[str, str]:
    root = Path(exams_root)
    return {p.relative_to(root).as_posix(): sha256_file(p) for p in covered_files(root, exam)}


def read_manifest(exams_root: Path, exam: str) -> dict[str, str] | None:
    path = Path(exams_root) / exam / MANIFEST
    if not path.is_file():
        return None
    entries = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            digest, rel = line.split("  ", 1)
            entries[rel] = digest
    return entries


def set_readonly(paths: list[Path], readonly: bool) -> None:
    for p in paths:
        mode = stat.S_IREAD if readonly else stat.S_IREAD | stat.S_IWRITE
        os.chmod(p, mode)


def write_manifest(exams_root: Path, exam: str) -> Path:
    root = Path(exams_root)
    entries = compute(root, exam)
    path = root / exam / MANIFEST
    if path.exists():
        set_readonly([path], False)
    path.write_text(
        "".join(f"{d}  {rel}\n" for rel, d in sorted(entries.items())),
        encoding="utf-8",
        newline="\n",
    )
    set_readonly([*covered_files(root, exam), path], True)
    return path


def unfreeze(exams_root: Path, exam: str) -> None:
    """Make one exam folder writable and drop its manifest. The shared grader stays locked."""
    root = Path(exams_root)
    files = [p for p in (root / exam).rglob("*") if p.is_file()]
    set_readonly(files, False)
    manifest = root / exam / MANIFEST
    if manifest.exists():
        manifest.unlink()


def unfreeze_grader(exams_root: Path) -> None:
    set_readonly([p for p in (Path(exams_root) / GRADER_DIR).rglob("*") if p.is_file()], False)


def verify(exams_root: Path, exam: str) -> list[str]:
    """Return problems; an empty list means the exam matches its manifest."""
    expected = read_manifest(exams_root, exam)
    if expected is None:
        return [f"{exam}: not frozen (no {MANIFEST})"]
    actual = compute(exams_root, exam)
    problems = []
    for rel in sorted(set(expected) | set(actual)):
        if rel not in actual:
            problems.append(f"{exam}: missing {rel}")
        elif rel not in expected:
            problems.append(f"{exam}: unexpected new file {rel}")
        elif expected[rel] != actual[rel]:
            problems.append(f"{exam}: modified {rel}")
    return problems


def verify_all(exams_root: Path, exams: list[str]) -> list[str]:
    problems = []
    for exam in exams:
        problems.extend(verify(exams_root, exam))
    return problems
