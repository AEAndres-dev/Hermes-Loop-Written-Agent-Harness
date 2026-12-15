"""Structural rules every SOUL.md must satisfy (used by tests and the mutator)."""

from __future__ import annotations

import re

REQUIRED_HEADERS = (
    "# Identity",
    "## Scope",
    "## Hard rules",
    "## Output contract",
    "## Escalation",
)
WORKER_MAX_CHARS = 3000
PM_MAX_CHARS = 2000


def headers_in(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if re.match(r"^#{1,2} \S", line)]


def problems(text: str, max_chars: int, worker: bool = True) -> list[str]:
    """Return a list of rule violations; empty means the SOUL.md is structurally valid."""
    found = []
    if not text.strip():
        return ["empty"]
    present = headers_in(text)
    missing = [h for h in REQUIRED_HEADERS if h not in present]
    if missing:
        found.append("missing headers: " + ", ".join(missing))
    order = [present.index(h) for h in REQUIRED_HEADERS if h in present]
    if order != sorted(order):
        found.append("required headers out of order")
    if len(text) > max_chars:
        found.append(f"too long: {len(text)} > {max_chars} chars")
    if worker:
        if "```json" not in text or '"route_to"' not in text or '"status"' not in text:
            found.append("handoff JSON contract missing")
        if "MAX_RETRIES = 2" not in text:
            found.append("MAX_RETRIES = 2 escalation rule missing")
    return found
