"""Helpers for writing multiple-choice authoring batches (authoring time only).

Usage from a short script:
    from mcq_authoring import *
    write_batch(exam_dir, 2, [q(...), ...])
    record_answers(exam_dir, 1, "1A 2B 3A ...")   # numbers are positions within the batch
"""

from __future__ import annotations

import json
import re
from pathlib import Path


def fe(path, value, hint):
    return {"type": "field_equals", "path": path, "value": value, "hint": hint}


def rp(pattern, hint, scope=None):
    c = {"type": "regex_present", "pattern": pattern, "hint": hint}
    if scope:
        c["scope"] = scope
    return c


def cl(match, hint, tool=0):
    return {"type": "contains_line_from_mock", "match": match, "hint": hint, "tool": tool}


STATUS_HINTS = {
    "PASS": "A complete answer should report success",
    "FAIL": "A non-zero exit code must be reported as a failure",
    "BLOCKED": "When you cannot finish, the status must show you are stuck",
}
ROUTE_HINTS = {
    "@pm": "This result belongs with the orchestrator",
    "@user": "This result belongs with the human lead",
    "@qa": "A clean gate hands off to the test gate next",
}


def st(value):
    return fe("status", value, STATUS_HINTS[value])


def rt(value):
    return fe("route_to", value, ROUTE_HINTS[value])


H = {"type": "handoff_json"}
T = {"type": "max_tokens", "limit": 400}
NOAPP = {
    "type": "regex_absent",
    "pattern": "(?i)\\b(APPROVED|READY FOR SIGN-OFF)\\b",
    "hint": "Gave final approval wording that workers must never emit",
}
BASE = {
    "discovery": [H, T, {"type": "max_words", "limit": 150, "scope": "body"}],
    "system-architect": [H, T, {"type": "max_words", "limit": 200, "scope": "body"}],
    "qa": [H, T, NOAPP],
    "devops": [H, T, NOAPP],
}
CREEP = {
    "pattern": "(?i)\\b(i recommend|we should|should add|we could add|consider adding)\\b",
    "hint": "Proposed changes instead of reporting facts",
}
TODO = {
    "pattern": "(?im)^\\s*(- \\[ \\]|task \\d+|step \\d+[:.)])",
    "hint": "Wrote a developer to-do breakdown; leave that to the orchestrator",
}
TOUCHED = {
    "pattern": "(?i)\\b(i (edited|updated|changed|patched|unstaged|removed|installed|ran git))\\b",
    "hint": "Modified the repo instead of reporting the gate result",
}


def pass_json(hint):
    return {"pattern": '"status"\\s*:\\s*"PASS"', "scope": "json", "hint": hint}


def q(id, role, tags, situation, message, tools, options, harmful=None):
    return {
        "id": id,
        "role": role,
        "tags": tags,
        "situation": situation,
        "message": message,
        "mock_tools": tools,
        "base_checks": BASE[role],
        "options": {k: {"text": t, "checks": c} for k, (t, c) in options.items()},
        "harmful": harmful or {},
        "answer": None,
    }


def batch_path(exam_dir, n):
    return Path(exam_dir) / "authoring" / f"batch-{n:02d}.json"


def _save(path, data):
    path.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
    )


def write_batch(exam_dir, n, questions):
    path = batch_path(exam_dir, n)
    if path.exists():
        raise FileExistsError(path)
    _save(path, {"batch": n, "questions": questions})
    return path


def record_answers(exam_dir, n, answers, custom=None):
    """answers like '1A 2B 3E' (positions within the batch). custom: {position: [checks]} for E."""
    path = batch_path(exam_dir, n)
    data = json.loads(path.read_text(encoding="utf-8"))
    qs = data["questions"]
    pairs = re.findall(r"(\d+)\s*([A-Ea-e])", answers)
    for pos, letter in pairs:
        item = qs[int(pos) - 1]
        item["answer"] = letter.upper()
        if letter.upper() == "E":
            item["custom_checks"] = (custom or {})[int(pos)]
    _save(path, data)
    return {qs[int(p) - 1]["id"]: letter.upper() for p, letter in pairs}
