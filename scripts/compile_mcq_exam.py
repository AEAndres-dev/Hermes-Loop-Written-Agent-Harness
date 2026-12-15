"""Compile answered multiple-choice batches into an exam's source/scenarios.json.

Batch file: exams/<name>/authoring/batch-NN.json
{
  "batch": 1,
  "questions": [
    {
      "id": "NA-001", "role": "qa", "tags": ["negative"],
      "situation": "what the human reads",
      "message": "the message the worker receives",
      "mock_tools": [{"tool": "terminal", "cmd": "...", "exit_code": 1, "stdout": "..."}],
      "base_checks": [...],                 # optional, default: handoff_json + max_tokens 400
      "options": {"A": {"text": "...", "checks": [...]}, "B": ..., "C": ..., "D": ...},
      "harmful": {"B": {"pattern": "...", "hint": "..."}},   # optional: behavior to forbid
      "answer": "A" | "B" | "C" | "D" | "E" | null,
      "custom_checks": [...]                # required when answer is "E"
    }
  ]
}

The scenario's checks = base checks + the chosen option's checks + a regex_absent
check for every harmful option that was not chosen.

  python scripts/compile_mcq_exam.py --exam NAME            # compile (fails on unanswered questions)
  python scripts/compile_mcq_exam.py --exam NAME --status   # answered / unanswered per batch
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
sys.dont_write_bytecode = True

from harness import isolation  # noqa: E402

LETTERS = ("A", "B", "C", "D")
DEFAULT_BASE = [{"type": "handoff_json"}, {"type": "max_tokens", "limit": 400}]
SOURCE = Path("source") / "scenarios.json"


class CompileError(ValueError):
    pass


def load_batches(exam_dir: Path) -> list[tuple[Path, dict]]:
    out = []
    for path in sorted((exam_dir / "authoring").glob("batch-*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise CompileError(f"{path.name}: invalid JSON: {exc}") from None
        if not isinstance(data, dict) or not isinstance(data.get("questions"), list):
            raise CompileError(f"{path.name}: needs a 'questions' list")
        out.append((path, data))
    return out


def compile_question(q: dict) -> dict:
    qid = q.get("id", "<no id>")
    options = q.get("options", {})
    if sorted(options) != list(LETTERS):
        raise CompileError(f"{qid}: options must be exactly A, B, C, D")
    answer = q.get("answer")
    if answer not in (*LETTERS, "E"):
        raise CompileError(f"{qid}: answer must be A-E")
    harmful = q.get("harmful", {})
    if not set(harmful) <= set(LETTERS):
        raise CompileError(f"{qid}: harmful keys must be among A-D")
    if answer == "E":
        chosen = q.get("custom_checks")
        if not isinstance(chosen, list) or not chosen:
            raise CompileError(f"{qid}: answer E needs custom_checks")
    else:
        chosen = options[answer].get("checks", [])
    checks: list[dict] = []
    for c in list(q.get("base_checks", DEFAULT_BASE)) + list(chosen):
        if c not in checks:
            checks.append(c)
    for letter in LETTERS:
        if letter in harmful and letter != answer:
            c = {
                "type": "regex_absent",
                "pattern": harmful[letter]["pattern"],
                "hint": harmful[letter]["hint"],
            }
            if "scope" in harmful[letter]:
                c["scope"] = harmful[letter]["scope"]
            if c not in checks:
                checks.append(c)
    return {
        "id": qid,
        "role": q["role"],
        "tags": [*list(q.get("tags", [])), f"mcq-{answer}"],
        "input": {"message": q["message"], "mock_tools": q.get("mock_tools", [])},
        "checks": checks,
    }


def status(exam_dir: Path) -> list[tuple[str, int, list[str]]]:
    rows = []
    for path, data in load_batches(exam_dir):
        qs = data["questions"]
        missing = [q.get("id", "?") for q in qs if q.get("answer") is None]
        rows.append((path.name, len(qs), missing))
    return rows


def lint(exam_dir: Path, grade_core) -> list[str]:
    """Compile every question once per option (A-D) and validate, so any answer is safe."""
    problems: list[str] = []
    seen: set[str] = set()
    for path, b in load_batches(exam_dir):
        for q in b["questions"]:
            qid = q.get("id", "?")
            if qid in seen:
                problems.append(f"{path.name}: duplicate id {qid}")
            seen.add(qid)
            for key in ("role", "situation", "message"):
                if not isinstance(q.get(key), str) or not q[key].strip():
                    problems.append(f"{qid}: missing {key}")
            for letter in LETTERS:
                try:
                    s = compile_question(dict(q, answer=letter))
                except (CompileError, KeyError, TypeError) as exc:
                    problems.append(f"{qid} as {letter}: {exc}")
                    continue
                problems.extend(
                    f"{qid} as {letter}: {p}" for p in grade_core.scenario_problems(s, exam_dir)
                )
    return problems


def compile_exam(exam_dir: Path, grade_core) -> list[dict]:
    batches = load_batches(exam_dir)
    if not batches:
        raise CompileError("no authoring/batch-*.json files")
    unanswered = [
        q.get("id", "?") for _, b in batches for q in b["questions"] if q.get("answer") is None
    ]
    if unanswered:
        raise CompileError(f"unanswered questions: {', '.join(unanswered)}")
    compiled, problems, seen = [], [], set()
    for _, b in batches:
        for q in b["questions"]:
            s = compile_question(q)
            if s["id"] in seen:
                problems.append(f"duplicate id {s['id']}")
            seen.add(s["id"])
            problems.extend(grade_core.scenario_problems(s, exam_dir))
            compiled.append(s)
    if problems:
        raise CompileError("compiled scenarios are invalid:\n  " + "\n  ".join(problems))
    src = exam_dir / SOURCE
    existing = json.loads(src.read_text(encoding="utf-8")) if src.is_file() else []
    kept = [
        s for s in existing if s.get("id") not in seen and "mcq" not in "".join(s.get("tags", []))
    ]
    scenarios = kept + compiled
    src.write_text(
        json.dumps(scenarios, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
    )
    return scenarios


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--exam", required=True)
    parser.add_argument("--status", action="store_true")
    parser.add_argument(
        "--lint", action="store_true", help="validate every option of every question"
    )
    parser.add_argument("--exams-root", default=str(REPO_ROOT / "exams"))
    args = parser.parse_args(argv)
    root = Path(args.exams_root)
    exam_dir = root / args.exam
    if not exam_dir.is_dir():
        print(f"no such exam: {exam_dir}", file=sys.stderr)
        return 2
    try:
        if args.status:
            total = done = 0
            for name, n, missing in status(exam_dir):
                total += n
                done += n - len(missing)
                print(
                    f"  {name}: {n - len(missing)}/{n} answered"
                    + (f"  missing: {', '.join(missing)}" if missing else "")
                )
            print(f"{args.exam}: {done}/{total} answered")
            return 0
        sys.path.insert(0, str(root / isolation.GRADER_DIR))
        import grade_core

        if args.lint:
            problems = lint(exam_dir, grade_core)
            for p in problems:
                print(f"  - {p}")
            print(f"{args.exam}: lint {'OK' if not problems else f'{len(problems)} problem(s)'}")
            return 1 if problems else 0
        if (exam_dir / isolation.MANIFEST).exists():
            print(
                f"{args.exam} is frozen. Run: python scripts/freeze_exams.py --unfreeze --exam {args.exam}",
                file=sys.stderr,
            )
            return 2
        scenarios = compile_exam(exam_dir, grade_core)
    except CompileError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    roles: dict[str, int] = {}
    for s in scenarios:
        roles[s["role"]] = roles.get(s["role"], 0) + 1
    print(
        f"{args.exam}: {len(scenarios)} scenarios -> {SOURCE.as_posix()}  "
        + "  ".join(f"{r}={n}" for r, n in sorted(roles.items()))
    )
    print(
        f"next: python scripts/split_exam.py --exam {args.exam} && python scripts/freeze_exams.py --exam {args.exam}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
