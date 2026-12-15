"""Run SOUL.md files against exams and score them, keeping the grader out of process.

Exam checks never enter this process: inputs come from `grade.py --emit-inputs`
and scores from `grade.py --score`, both run as subprocesses. The holdout split
only ever returns aggregate numbers.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from harness.runner import Runner


class GradeError(RuntimeError):
    pass


def _grade(exam_dir: Path, args: list[str]) -> object:
    cmd = [sys.executable, "-B", str(Path(exam_dir) / "grade.py"), *args]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
    if proc.returncode != 0:
        raise GradeError(
            f"{Path(exam_dir).name}: grade.py {' '.join(args[:3])} failed: {proc.stderr.strip()[:400]}"
        )
    return json.loads(proc.stdout)


def emit_inputs(exam_dir: Path, split: str, role: str | None = None) -> list[dict]:
    args = ["--emit-inputs", "--split", split]
    if role:
        args += ["--role", role]
    return _grade(exam_dir, args)  # type: ignore[return-value]


def score(exam_dir: Path, split: str, outputs: dict, lam: float, role: str | None = None) -> dict:
    fd, path = tempfile.mkstemp(suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(outputs, fh, ensure_ascii=False)
        args = ["--score", "--split", split, "--outputs", path, "--lambda", str(lam)]
        if role:
            args += ["--role", role]
        return _grade(exam_dir, args)  # type: ignore[return-value]
    finally:
        os.unlink(path)


def combine(reports: list[dict], lam: float) -> dict:
    """Merge per-exam aggregates into one (weighted by scenario count)."""
    n = sum(r["n"] for r in reports)
    passed = sum(r["passed"] for r in reports)
    pass_rate = passed / n if n else 0.0
    avg_tokens = sum(r["avg_tokens"] * r["n"] for r in reports) / n if n else 0.0
    return {
        "n": n,
        "passed": passed,
        "pass_rate": round(pass_rate, 6),
        "avg_tokens": round(avg_tokens, 3),
        "fitness": round(pass_rate * 100 - lam * avg_tokens, 4),
    }


class RoleEval:
    """Inputs and scoring for one worker role across several exams."""

    def __init__(self, exams: list[Path], role: str, lam: float):
        self.exams = [Path(e) for e in exams]
        self.role = role
        self.lam = lam
        self.train_inputs = {e.name: emit_inputs(e, "train", role) for e in self.exams}
        self._holdout_inputs: dict[str, list[dict]] | None = None

    @property
    def train_ids(self) -> list[str]:
        return [i["id"] for e in self.exams for i in self.train_inputs[e.name]]

    def holdout_inputs(self) -> dict[str, list[dict]]:
        if self._holdout_inputs is None:
            self._holdout_inputs = {
                e.name: emit_inputs(e, "holdout", self.role) for e in self.exams
            }
        return self._holdout_inputs

    def run_train(self, runner: Runner, soul: str, only_ids: set[str] | None = None) -> dict:
        """Run (optionally a subset of) train inputs and score. Returns combined + per-id results."""
        reports, results, outputs = [], [], {}
        for e in self.exams:
            inputs = [
                i for i in self.train_inputs[e.name] if only_ids is None or i["id"] in only_ids
            ]
            outs = runner.run_many(soul, inputs)
            outputs.update(outs)
            rep = score(e, "train", outs, self.lam, self.role)
            if only_ids is not None:
                rep["results"] = [r for r in rep["results"] if r["id"] in only_ids]
                sub = rep["results"]
                rep.update(
                    n=len(sub),
                    passed=sum(r["passed"] for r in sub),
                    avg_tokens=(sum(r["tokens"] for r in sub) / len(sub)) if sub else 0.0,
                )
            reports.append(rep)
            results.extend(rep["results"])
        out = combine(reports, self.lam)
        out["results"] = results
        out["outputs"] = outputs
        return out

    def run_holdout(self, runner: Runner, soul: str) -> dict:
        """Aggregate-only holdout score. Per-scenario detail never leaves grade.py."""
        reports = []
        for e in self.exams:
            outs = runner.run_many(soul, self.holdout_inputs()[e.name])
            rep = score(e, "holdout", outs, self.lam, self.role)
            reports.append(
                {k: rep[k] for k in ("n", "passed", "pass_rate", "avg_tokens", "fitness")}
            )
        return combine(reports, self.lam)
