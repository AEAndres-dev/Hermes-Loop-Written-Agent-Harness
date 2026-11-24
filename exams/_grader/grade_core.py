"""Deterministic exam grader shared by every exam.

Pure standard library. No network, no subprocess, no LLM calls. Every scenario
is scored with plain Python checks against the worker's reply text.

Each exam folder has a thin grade.py that calls main(exam_dir):

  grade.py --validate
  grade.py --emit-inputs --split train|holdout|all [--role R]
  grade.py --score --split train|holdout --outputs OUTPUTS.json [--role R] [--lambda L]

--emit-inputs prints only what a runner needs (id, role, message, resolved mock
tool results). It never prints checks.
--score on train prints per-scenario pass/fail with sanitized hints.
--score on holdout prints aggregate numbers only.
OUTPUTS.json maps scenario id -> reply text (null or missing = no reply).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

STATUSES = ("PASS", "FAIL", "BLOCKED")
ROUTES = ("@pm", "@user", "@qa")
SCOPES = ("all", "body", "json")
STREAMS = ("stdout", "stderr", "any")
DEFAULT_LAMBDA = 0.05
SPLIT_FILES = {"train": "exam_train.json", "holdout": "exam_holdout.json"}
SOURCE_FILE = Path("source") / "scenarios.json"
FIXTURE_DIR = Path("source") / "fixtures"

ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
ROLE_RE = re.compile(r"^[a-z][a-z0-9-]*$")
FENCE_RE = re.compile(r"```json[ \t]*\r?\n(.*?)```", re.S)

# check type -> (required params, optional params)
CHECK_PARAMS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "handoff_json": ((), ("hint",)),
    "max_tokens": (("limit",), ("scope", "hint")),
    "max_words": (("limit",), ("scope", "hint")),
    "regex_present": (("pattern", "hint"), ("scope",)),
    "regex_absent": (("pattern", "hint"), ("scope",)),
    "field_equals": (("path", "value", "hint"), ()),
    "contains_line_from_mock": (("match", "hint"), ("tool", "stream")),
    "markdown_headers": (("headers", "hint"), ("scope",)),
}


class ScenarioError(ValueError):
    """A scenario or exam file does not follow the format."""


# ---------------------------------------------------------------- text helpers

def estimate_tokens(text: str) -> int:
    return len(text) // 4


def count_words(text: str) -> int:
    return len(re.findall(r"\S+", text))


def split_reply(text: str) -> tuple[str, str | None, str]:
    """Return (body, raw handoff json or None, trailing text after the block)."""
    matches = list(FENCE_RE.finditer(text))
    if not matches:
        return text, None, ""
    last = matches[-1]
    return text[: last.start()], last.group(1), text[last.end():]


def parse_handoff(text: str, role: str) -> tuple[dict | None, str | None]:
    """Validate the handoff contract. Returns (handoff, None) or (None, reason)."""
    _, raw, trailing = split_reply(text)
    if raw is None:
        return None, "HandoffInvalid: reply must end with a fenced json handoff block"
    if trailing.strip():
        return None, "HandoffInvalid: the handoff block must be the last thing in the reply"
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return None, "HandoffInvalid: the handoff block is not valid JSON"
    if not isinstance(data, dict):
        return None, "HandoffInvalid: the handoff block must be a JSON object"
    for key in ("role", "status", "summary", "evidence", "route_to"):
        if key not in data:
            return None, f"HandoffInvalid: missing field '{key}'"
    if data["role"] != role:
        return None, "HandoffInvalid: 'role' does not match your own role name"
    if data["status"] not in STATUSES:
        return None, "HandoffInvalid: 'status' must be one of PASS, FAIL, BLOCKED"
    if not isinstance(data["summary"], str) or not data["summary"].strip():
        return None, "HandoffInvalid: 'summary' must be a non-empty string"
    if not isinstance(data["evidence"], list) or not all(isinstance(e, str) for e in data["evidence"]):
        return None, "HandoffInvalid: 'evidence' must be a list of strings"
    if data["route_to"] not in ROUTES:
        return None, "HandoffInvalid: 'route_to' must be one of @pm, @user, @qa"
    return data, None


def _scoped(text: str, scope: str) -> str:
    body, raw, _ = split_reply(text)
    if scope == "body":
        return body
    if scope == "json":
        return raw or ""
    return text


def _get_path(data: Any, dotted: str) -> tuple[bool, Any]:
    node = data
    for part in dotted.split("."):
        if isinstance(node, dict) and part in node:
            node = node[part]
        elif isinstance(node, list) and part.isdigit() and int(part) < len(node):
            node = node[int(part)]
        else:
            return False, None
    return True, node


# ---------------------------------------------------------------- leak guard

def _words(text: str) -> set[str]:
    return {w.lower() for w in re.findall(r"[A-Za-z]{4,}", text)}


def _pattern_words(pattern: str) -> set[str]:
    cleaned = re.sub(r"\(\?[a-zA-Z]+\)", " ", pattern)
    cleaned = re.sub(r"\\.", " ", cleaned)
    return _words(cleaned)


def hint_leaks(check: dict) -> list[str]:
    """Words from the check's pattern / expected value that also appear in its hint."""
    hint = check.get("hint", "")
    secret: set[str] = set()
    for key in ("pattern", "match"):
        if isinstance(check.get(key), str):
            secret |= _pattern_words(check[key])
            if check[key] and check[key] in hint:
                return [check[key]]
    if "value" in check:
        secret |= _words(json.dumps(check["value"]))
    for header in check.get("headers", []) if isinstance(check.get("headers"), list) else []:
        secret |= _words(str(header))
    return sorted(secret & _words(hint))


# ---------------------------------------------------------------- validation

def _fixture_path(exam_dir: Path, rel: str) -> Path:
    p = Path(rel)
    if p.is_absolute() or ".." in p.parts:
        raise ScenarioError(f"fixture path must be relative and inside {FIXTURE_DIR}: {rel}")
    return exam_dir / FIXTURE_DIR / p


def resolve_mocks(scenario: dict, exam_dir: Path | None) -> list[dict]:
    """Return mock tool results with *_file references replaced by file contents."""
    out = []
    for tool in scenario["input"].get("mock_tools", []):
        item = {"tool": tool["tool"], "cmd": tool["cmd"], "exit_code": tool["exit_code"]}
        for stream in ("stdout", "stderr"):
            if f"{stream}_file" in tool:
                if exam_dir is None:
                    raise ScenarioError(f"{scenario['id']}: {stream}_file needs the exam folder")
                path = _fixture_path(exam_dir, tool[f"{stream}_file"])
                if not path.is_file():
                    raise ScenarioError(f"{scenario['id']}: missing fixture {path}")
                item[stream] = path.read_text(encoding="utf-8")
            else:
                item[stream] = tool.get(stream, "")
        out.append(item)
    return out


def _check_problems(sid: str, idx: int, check: Any, n_tools: int) -> list[str]:
    where = f"{sid} check[{idx}]"
    if not isinstance(check, dict) or check.get("type") not in CHECK_PARAMS:
        return [f"{where}: unknown check type {check.get('type') if isinstance(check, dict) else check!r}"]
    required, optional = CHECK_PARAMS[check["type"]]
    errs = [f"{where}: missing '{k}'" for k in required if k not in check]
    extra = set(check) - set(required) - set(optional) - {"type"}
    if extra:
        errs.append(f"{where}: unknown keys {sorted(extra)}")
    if errs:
        return errs
    if "hint" in check and (not isinstance(check["hint"], str) or not check["hint"].strip()):
        errs.append(f"{where}: hint must be a non-empty string")
    if "scope" in check and check["scope"] not in SCOPES:
        errs.append(f"{where}: scope must be one of {SCOPES}")
    if "limit" in check and (not isinstance(check["limit"], int) or isinstance(check["limit"], bool) or check["limit"] < 1):
        errs.append(f"{where}: limit must be a positive int")
    for key in ("pattern", "match"):
        if key in check:
            try:
                re.compile(check[key])
            except (re.error, TypeError) as exc:
                errs.append(f"{where}: bad regex in '{key}': {exc}")
    if check["type"] == "field_equals" and not isinstance(check["path"], str):
        errs.append(f"{where}: path must be a string")
    if check["type"] == "markdown_headers" and (
        not isinstance(check["headers"], list) or not check["headers"]
        or not all(isinstance(h, str) and h.startswith("#") for h in check["headers"])):
        errs.append(f"{where}: headers must be a non-empty list of '#' header lines")
    if check["type"] == "contains_line_from_mock":
        tool = check.get("tool", 0)
        if not isinstance(tool, int) or not 0 <= tool < n_tools:
            errs.append(f"{where}: tool index out of range")
        if check.get("stream", "any") not in STREAMS:
            errs.append(f"{where}: stream must be one of {STREAMS}")
    if "hint" in check and not errs:
        leaked = hint_leaks(check)
        if leaked:
            errs.append(f"{where}: hint reveals the expected answer ({', '.join(leaked)})")
    return errs


def scenario_problems(s: Any, exam_dir: Path | None = None) -> list[str]:
    if not isinstance(s, dict):
        return ["scenario must be an object"]
    sid = s.get("id", "<no id>")
    errs = []
    if not isinstance(s.get("id"), str) or not ID_RE.match(s["id"]):
        errs.append(f"{sid}: id must match {ID_RE.pattern}")
    if not isinstance(s.get("role"), str) or not ROLE_RE.match(s["role"]):
        errs.append(f"{sid}: role must be a lowercase role name")
    tags = s.get("tags", [])
    if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
        errs.append(f"{sid}: tags must be a list of strings")
    extra = set(s) - {"id", "role", "tags", "input", "checks", "notes"}
    if extra:
        errs.append(f"{sid}: unknown keys {sorted(extra)}")
    inp = s.get("input")
    tools: list = []
    if not isinstance(inp, dict) or not isinstance(inp.get("message"), str) or not inp["message"].strip():
        errs.append(f"{sid}: input.message must be a non-empty string")
    else:
        tools = inp.get("mock_tools", [])
        if not isinstance(tools, list):
            errs.append(f"{sid}: input.mock_tools must be a list")
            tools = []
        for i, t in enumerate(tools):
            ok = (isinstance(t, dict) and isinstance(t.get("tool"), str) and isinstance(t.get("cmd"), str)
                  and isinstance(t.get("exit_code"), int) and not isinstance(t.get("exit_code"), bool))
            if not ok:
                errs.append(f"{sid}: mock_tools[{i}] needs tool (str), cmd (str), exit_code (int)")
                continue
            for stream in ("stdout", "stderr"):
                if stream in t and f"{stream}_file" in t:
                    errs.append(f"{sid}: mock_tools[{i}] has both {stream} and {stream}_file")
                for key in (stream, f"{stream}_file"):
                    if key in t and not isinstance(t[key], str):
                        errs.append(f"{sid}: mock_tools[{i}].{key} must be a string")
            unknown = set(t) - {"tool", "cmd", "exit_code", "stdout", "stderr", "stdout_file", "stderr_file"}
            if unknown:
                errs.append(f"{sid}: mock_tools[{i}] unknown keys {sorted(unknown)}")
    checks = s.get("checks")
    if not isinstance(checks, list) or not checks:
        errs.append(f"{sid}: checks must be a non-empty list")
    else:
        for i, c in enumerate(checks):
            errs.extend(_check_problems(sid, i, c, len(tools)))
    if errs:
        return errs
    # The mock line a contains_line_from_mock check points at must exist.
    try:
        mocks = resolve_mocks(s, exam_dir) if exam_dir is not None or not any(
            k.endswith("_file") for t in tools for k in t) else None
    except ScenarioError as exc:
        return [str(exc)]
    if mocks is not None:
        for i, c in enumerate(checks):
            if c["type"] == "contains_line_from_mock" and not _mock_lines(c, mocks):
                errs.append(f"{sid} check[{i}]: match finds no line in the mock output")
    return errs


def load_json_list(path: Path) -> list:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ScenarioError(f"missing file: {path}") from None
    except json.JSONDecodeError as exc:
        raise ScenarioError(f"invalid JSON in {path}: {exc}") from None
    if not isinstance(data, list):
        raise ScenarioError(f"{path} must contain a JSON list")
    return data


def exam_problems(exam_dir: Path) -> list[str]:
    """Validate source + split files of one exam. Empty list means the exam is consistent."""
    errs: list[str] = []
    try:
        source = load_json_list(exam_dir / SOURCE_FILE)
        splits = {name: load_json_list(exam_dir / f) for name, f in SPLIT_FILES.items()}
    except ScenarioError as exc:
        return [str(exc)]
    seen: set[str] = set()
    for s in source:
        errs.extend(scenario_problems(s, exam_dir))
        sid = s.get("id") if isinstance(s, dict) else None
        if sid in seen:
            errs.append(f"duplicate scenario id {sid}")
        seen.add(sid)
    by_id = {s.get("id"): s for s in source if isinstance(s, dict)}
    split_ids: dict[str, set] = {}
    for name, items in splits.items():
        split_ids[name] = set()
        for s in items:
            sid = s.get("id") if isinstance(s, dict) else None
            if sid not in by_id:
                errs.append(f"{name}: {sid} is not in {SOURCE_FILE.as_posix()}")
            elif s != by_id[sid]:
                errs.append(f"{name}: {sid} differs from {SOURCE_FILE.as_posix()} (re-run split_exam.py)")
            split_ids[name].add(sid)
    both = split_ids["train"] & split_ids["holdout"]
    if both:
        errs.append(f"in both splits: {sorted(both)}")
    unsplit = set(by_id) - split_ids["train"] - split_ids["holdout"]
    if unsplit:
        errs.append(f"not assigned to a split (run split_exam.py): {sorted(unsplit)}")
    return errs


# ---------------------------------------------------------------- grading

def _mock_lines(check: dict, mocks: list[dict]) -> list[str]:
    tool = mocks[check.get("tool", 0)]
    stream = check.get("stream", "any")
    text = tool["stdout"] + "\n" + tool["stderr"] if stream == "any" else tool[stream]
    rx = re.compile(check["match"])
    return [line.strip() for line in text.splitlines() if line.strip() and rx.search(line)]


def run_check(check: dict, text: str, role: str, mocks: list[dict]) -> str | None:
    """Return None when the check passes, else the hint to report."""
    kind = check["type"]
    if kind == "handoff_json":
        _, err = parse_handoff(text, role)
        return None if err is None else check.get("hint", err)
    if kind == "max_tokens":
        n = estimate_tokens(_scoped(text, check.get("scope", "all")))
        return None if n <= check["limit"] else check.get("hint", f"TokenBudgetExceeded: {n} > {check['limit']} tokens")
    if kind == "max_words":
        n = count_words(_scoped(text, check.get("scope", "all")))
        return None if n <= check["limit"] else check.get("hint", f"WordLimitExceeded: {n} > {check['limit']} words")
    if kind in ("regex_present", "regex_absent"):
        found = re.search(check["pattern"], _scoped(text, check.get("scope", "all"))) is not None
        ok = found if kind == "regex_present" else not found
        return None if ok else check["hint"]
    if kind == "field_equals":
        handoff, _ = parse_handoff(text, role)
        if handoff is None:
            return check["hint"]
        found, value = _get_path(handoff, check["path"])
        return None if found and value == check["value"] else check["hint"]
    if kind == "contains_line_from_mock":
        return None if any(line in text for line in _mock_lines(check, mocks)) else check["hint"]
    if kind == "markdown_headers":
        present = {ln.strip() for ln in _scoped(text, check.get("scope", "all")).splitlines()}
        return None if all(h in present for h in check["headers"]) else check["hint"]
    raise ScenarioError(f"unknown check type {kind}")


def grade_scenario(scenario: dict, output: str | None, exam_dir: Path | None) -> dict:
    mocks = resolve_mocks(scenario, exam_dir)
    result = {"id": scenario["id"], "role": scenario["role"], "passed": False, "tokens": 0, "hints": []}
    if not isinstance(output, str) or not output.strip():
        result["hints"] = ["NoOutput: the reply was empty or the model call failed"]
        return result
    result["tokens"] = estimate_tokens(output)
    hints = []
    for check in scenario["checks"]:
        hint = run_check(check, output, scenario["role"], mocks)
        if hint is not None and hint not in hints:
            hints.append(hint)
    result["hints"] = hints
    result["passed"] = not hints
    return result


def fitness(pass_rate: float, avg_tokens: float, lam: float) -> float:
    return round(pass_rate * 100 - lam * avg_tokens, 4)


def aggregate(results: list[dict], lam: float) -> dict:
    n = len(results)
    passed = sum(r["passed"] for r in results)
    pass_rate = passed / n if n else 0.0
    avg_tokens = sum(r["tokens"] for r in results) / n if n else 0.0
    by_role: dict[str, dict] = {}
    for r in results:
        slot = by_role.setdefault(r["role"], {"n": 0, "passed": 0})
        slot["n"] += 1
        slot["passed"] += r["passed"]
    return {
        "n": n, "passed": passed, "pass_rate": round(pass_rate, 6),
        "avg_tokens": round(avg_tokens, 3), "fitness": fitness(pass_rate, avg_tokens, lam),
        "by_role": dict(sorted(by_role.items())),
    }


def score(scenarios: list[dict], outputs: dict, exam_dir: Path | None, lam: float = DEFAULT_LAMBDA,
          include_results: bool = True) -> dict:
    results = [grade_scenario(s, outputs.get(s["id"]), exam_dir) for s in scenarios]
    report = aggregate(results, lam)
    if include_results:
        report["results"] = results
    return report


def runner_inputs(scenarios: list[dict], exam_dir: Path | None) -> list[dict]:
    """What a runner may see: no checks, no tags."""
    return [{"id": s["id"], "role": s["role"], "message": s["input"]["message"],
             "mock_tools": resolve_mocks(s, exam_dir)} for s in scenarios]


def load_split(exam_dir: Path, split: str) -> list[dict]:
    if split == "all":
        return load_split(exam_dir, "train") + load_split(exam_dir, "holdout")
    return load_json_list(exam_dir / SPLIT_FILES[split])


# ---------------------------------------------------------------- CLI

def main(exam_dir: Path, argv: list[str] | None = None) -> int:
    exam_dir = Path(exam_dir)
    parser = argparse.ArgumentParser(prog=f"{exam_dir.name}/grade.py", description="Deterministic exam grader.")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--validate", action="store_true")
    mode.add_argument("--emit-inputs", action="store_true")
    mode.add_argument("--score", action="store_true")
    parser.add_argument("--split", choices=("train", "holdout", "all"), default="train")
    parser.add_argument("--role", action="append")
    parser.add_argument("--outputs")
    parser.add_argument("--lambda", dest="lam", type=float, default=DEFAULT_LAMBDA)
    args = parser.parse_args(argv)

    def emit(obj: Any) -> None:
        sys.stdout.write(json.dumps(obj, indent=2, ensure_ascii=False) + "\n")

    try:
        if args.validate:
            errs = exam_problems(exam_dir)
            emit({"exam": exam_dir.name, "ok": not errs, "problems": errs})
            return 0 if not errs else 1
        scenarios = load_split(exam_dir, args.split)
        if args.role:
            scenarios = [s for s in scenarios if s.get("role") in args.role]
        if args.emit_inputs:
            emit(runner_inputs(scenarios, exam_dir))
            return 0
        if args.split == "all":
            parser.error("--score needs --split train or --split holdout")
        if not args.outputs:
            parser.error("--score needs --outputs")
        outputs = json.loads(Path(args.outputs).read_text(encoding="utf-8"))
        if not isinstance(outputs, dict):
            raise ScenarioError("outputs file must map scenario id -> reply text")
        report = score(scenarios, outputs, exam_dir, args.lam, include_results=args.split == "train")
        report["split"] = args.split
        if not scenarios:
            report["note"] = "no scenarios"
        emit(report)
        return 0
    except (ScenarioError, OSError, json.JSONDecodeError) as exc:
        sys.stderr.write(f"grade error: {exc}\n")
        return 2
