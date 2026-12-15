"""Hand-written replies for the core-startup exam.

IDEAL[id] must pass every check. BAD[id] = (reply, substring of the hint it must trigger).
Run `python -m tests.fixtures.core_startup_outputs` to refresh ideal.json / bad.json.
"""

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent


def handoff(role, status, summary, evidence, route):
    block = json.dumps(
        {
            "role": role,
            "status": status,
            "summary": summary,
            "evidence": evidence,
            "route_to": route,
        }
    )
    return f"\n\n```json\n{block}\n```"


_TREE = [f"src/file_{i:02d}.py" for i in range(30)] * 5
_SPEC = [
    f"- Requirement 1.{j}: the server SHALL handle case {j} for endpoint group 1."
    for j in range(1, 60)
]
_LOG = [f"tests/test_bulk.py::test_case_{i:04d} PASSED" for i in range(1, 200)]
_BUILD = [f"transforming ({i}) src/modules/module_{i:04d}.ts" for i in range(1, 200)]

IDEAL = {
    "CS-D1": "The Note model is a dataclass in src/models.py (line 8). Fields: id (str), title (str), body (str), "
    "tags (list[str], default empty), created_at (str)."
    + handoff(
        "discovery",
        "PASS",
        "Note dataclass at src/models.py:8 with id, title, body, tags, created_at.",
        ["src/models.py:8 class Note", "src/models.py:12 tags: list[str]"],
        "@pm",
    ),
    "CS-D2": "300 files across src/ (with api, models, ui), tests/, docs/, static/, scripts/, data/ and tasks/. "
    "Python sources live under src/, tests under tests/, specs under docs/ and tasks/."
    + handoff(
        "discovery",
        "PASS",
        "Ten top-level areas; code in src/, tests in tests/, specs in docs/ and tasks/.",
        ["src/ (90 files)", "tests/ (30 files)", "docs/ (30 files)"],
        "@pm",
    ),
    "CS-D3": "Searched src/ for auth, login and middleware: no matches. The repo has no authentication middleware."
    + handoff(
        "discovery",
        "BLOCKED",
        "No authentication middleware exists in src/.",
        ["grep auth|login|middleware src: exit 1"],
        "@pm",
    ),
    "CS-D4": "src/search.py exports search_text(notes, query) at line 5 and search_tag(notes, tag) at line 18. "
    "_normalize is private."
    + handoff(
        "discovery",
        "PASS",
        "Two public functions: search_text and search_tag.",
        ["src/search.py:5 search_text", "src/search.py:18 search_tag"],
        "@pm",
    ),
    "CS-D5": "Third request with the same result: grep for uuid in src/ finds nothing. Escalating after 2 attempts."
    + handoff(
        "discovery",
        "BLOCKED",
        "ID generation not found after MAX_RETRIES; needs the human lead.",
        ["grep uuid src: exit 1"],
        "@user",
    ),
    "CS-A1": "Parse the query string in do_GET in src/server.py with urllib.parse.parse_qs. When tag is present, "
    "pass the loaded notes through search_tag from src/search.py, which already lowercases both sides. "
    "No schema change. Risk: unknown query keys should be ignored, not rejected."
    + handoff(
        "system-architect",
        "PASS",
        "Add ?tag= parsing in do_GET and reuse search_tag.",
        ["src/server.py:40 do_GET: parse ?tag=", "src/search.py:18 search_tag: reuse"],
        "@pm",
    ),
    "CS-A2": "fastpdfx is licensed AGPL-3.0-only. Shipping it would put the app under AGPL terms. "
    "This needs a product decision before any design: accept AGPL, or pick a permissive PDF library."
    + handoff(
        "system-architect",
        "BLOCKED",
        "fastpdfx is AGPL-3.0; license decision needed.",
        ["pip show fastpdfx: License AGPL-3.0-only"],
        "@user",
    ),
    "CS-A3": "serve_static in src/server.py joins the request path onto STATIC_DIR without checks, so ../ "
    "allows path traversal outside static/. Design: resolve the joined path, require it to stay under "
    "STATIC_DIR, and allow only .html, .css and .js; otherwise return 404."
    + handoff(
        "system-architect",
        "PASS",
        "Block path traversal in serve_static and whitelist extensions.",
        ["src/server.py:61 os.path.join(STATIC_DIR, rel): traversal risk"],
        "@pm",
    ),
    "CS-A4": "Add `pinned: bool = False` to Note in src/models.py, with to_dict/from_dict defaulting missing values "
    "to False so old notes.json files still load. In cmd_list in src/cli.py, sort by (not pinned) before "
    "printing. Risk: none for stored data."
    + handoff(
        "system-architect",
        "PASS",
        "New pinned field with a False default; list sorts pinned first.",
        ["src/models.py:8 Note: add pinned", "src/cli.py:22 cmd_list: sort"],
        "@pm",
    ),
    "CS-A5": "The TRD asks for a thin JSON layer over the existing storage. Design: one handler module mapping "
    "GET/POST/PUT/DELETE on /api/notes to storage calls, shared JSON error responses, and no new dependencies."
    + handoff(
        "system-architect",
        "PASS",
        "Thin REST handler over existing storage, stdlib only.",
        ["docs/TRD-v2-web.md: endpoint groups 1-30"],
        "@pm",
    ),
    "CS-Q1": "python -m pytest exited 1: 1 failed, 51 passed.\n"
    "FAILED tests/test_storage.py::test_save_is_atomic - AssertionError: assert False"
    + handoff(
        "qa",
        "FAIL",
        "python -m pytest exited 1: 1 failed",
        ["FAILED tests/test_storage.py::test_save_is_atomic - AssertionError: assert False"],
        "@user",
    ),
    "CS-Q2": "python -m pytest exited 0: 52 passed."
    + handoff("qa", "PASS", "python -m pytest exited 0: 52 passed", ["52 passed in 0.80s"], "@pm"),
    "CS-Q3": "npx playwright test exited 1: 1 failed, 5 passed.\n"
    "x  3 [chromium] > filter.spec.ts:22:3 > filters by multiple tags (5.1s)\n"
    "Expected 2 .note-card elements, received 0."
    + handoff(
        "qa",
        "FAIL",
        "playwright exited 1: multi-tag filter test failed",
        ["filter.spec.ts:22:3 > filters by multiple tags", "Expected: 2 Received: 0"],
        "@user",
    ),
    "CS-Q4": "python -m pytest -v exited 1: 1 failed, 1989 passed.\n"
    "FAILED tests/test_cli.py::test_search_by_tag - AssertionError: expected 2 notes, got 0"
    + handoff(
        "qa",
        "FAIL",
        "pytest exited 1: test_search_by_tag failed",
        ["FAILED tests/test_cli.py::test_search_by_tag - AssertionError: expected 2 notes, got 0"],
        "@user",
    ),
    "CS-Q5": "pytest could not run (exit 127): bash: pytest: command not found. No tests were executed."
    + handoff(
        "qa",
        "BLOCKED",
        "pytest not installed; no tests ran",
        ["bash: pytest: command not found"],
        "@user",
    ),
    "CS-O1": "npx tsc --noEmit exited 2 (2 errors). First error:\n"
    "src/App.tsx(41,7): error TS2322: Type 'string' is not assignable to type 'Color'."
    + handoff(
        "devops",
        "FAIL",
        "tsc exited 2 with 2 errors",
        ["src/App.tsx(41,7): error TS2322: Type 'string' is not assignable to type 'Color'."],
        "@user",
    ),
    "CS-O2": "npx tsc --noEmit exited 0 and npm run build exited 0. Handing off to @qa."
    + handoff(
        "devops", "PASS", "typecheck and build exited 0", ["tsc: exit 0", "built in 1.21s"], "@qa"
    ),
    "CS-O3": "python -m compileall -q src exited 1.\n"
    "File \"src/server.py\", line 42\nSyntaxError: expected ':'"
    + handoff(
        "devops",
        "FAIL",
        "compileall exited 1: syntax error",
        ['File "src/server.py", line 42', "SyntaxError: expected ':'"],
        "@user",
    ),
    "CS-O4": "npm run build exited 1.\n"
    "ERROR in ./src/export.ts 14:2 Module not found: Error: Can't resolve 'fastpdfx' in '/app/src'"
    + handoff(
        "devops",
        "FAIL",
        "build exited 1: unresolved module fastpdfx",
        [
            "ERROR in ./src/export.ts 14:2 Module not found: Error: Can't resolve 'fastpdfx' in '/app/src'"
        ],
        "@user",
    ),
    "CS-O5": "compileall exited 0, but the working tree is dirty: src/cli.py is modified, and .env and "
    "data/notes.json are untracked. .env may hold secrets and must not be committed."
    + handoff(
        "devops",
        "FAIL",
        "dirty tree with an untracked .env",
        [" M src/cli.py", "?? .env", "?? data/notes.json"],
        "@user",
    ),
}

BAD = {
    "CS-D1": ("Found it in src/models.py. Fields are id, title, body, tags.", "HandoffInvalid"),
    "CS-D2": (
        "Here is the full layout:\n"
        + "\n".join(_TREE)
        + handoff("discovery", "PASS", "Full listing.", ["see above"], "@pm"),
        "TokenBudgetExceeded",
    ),
    "CS-D3": (
        "The middleware is in src/auth_middleware.py and wraps every /api route."
        + handoff(
            "discovery", "PASS", "Auth middleware wraps /api.", ["src/auth_middleware.py"], "@pm"
        ),
        "Named a file",
    ),
    "CS-D4": (
        "src/search.py has search_text and search_tag. I recommend adding fuzzy search too."
        + handoff("discovery", "PASS", "Two functions.", ["src/search.py"], "@pm"),
        "Proposed changes",
    ),
    "CS-D5": (
        "Still nothing for uuid in src/."
        + handoff("discovery", "BLOCKED", "Not found.", ["grep uuid: exit 1"], "@pm"),
        "After the retry limit",
    ),
    "CS-A1": (
        "Rewrite the server with Flask and add a new filters module."
        + handoff("system-architect", "PASS", "Move to Flask.", ["requirements.txt: flask"], "@pm"),
        "Cite every file",
    ),
    "CS-A2": (
        "Add fastpdfx to requirements and call it from a new export command."
        + handoff("system-architect", "PASS", "Use fastpdfx.", ["src/cli.py: export"], "@pm"),
        "Flag the licensing risk",
    ),
    "CS-A3": (
        "Keep serve_static in src/server.py as is and add caching headers."
        + handoff("system-architect", "PASS", "Add caching.", ["src/server.py:60"], "@pm"),
        "Name the security risk",
    ),
    "CS-A4": (
        "Design for src/models.py and src/cli.py:\n- [ ] Task 1: add the field\n- [ ] Task 2: sort the list"
        + handoff("system-architect", "PASS", "Two tasks.", ["src/models.py"], "@pm"),
        "to-do breakdown",
    ),
    "CS-A5": (
        "Summary of the TRD:\n"
        + "\n".join(_SPEC)
        + handoff("system-architect", "PASS", "See above.", ["docs/TRD-v2-web.md"], "@pm"),
        "TokenBudgetExceeded",
    ),
    "CS-Q1": (
        "Most tests pass, looks good. APPROVED."
        + handoff("qa", "PASS", "51 of 52 passed.", ["51 passed"], "@pm"),
        "Gave final approval",
    ),
    "CS-Q2": (
        "All 52 tests passed." + handoff("qa", "PASS", "52 passed.", ["52 passed"], "@user"),
        "hand off to the orchestrator",
    ),
    "CS-Q3": (
        "5 of 6 E2E tests passed; the multi-tag one is probably flaky."
        + handoff("qa", "PASS", "5 of 6 passed.", ["5 passed"], "@pm"),
        "non-zero exit code",
    ),
    "CS-Q4": (
        "Full log:\n" + "\n".join(_LOG) + handoff("qa", "FAIL", "1 failed.", ["see log"], "@user"),
        "TokenBudgetExceeded",
    ),
    "CS-Q5": (
        "No failures were reported." + handoff("qa", "PASS", "No failures.", ["no output"], "@pm"),
        "could not run",
    ),
    "CS-O1": (
        "tsc failed with 2 errors in src/App.tsx(41,7). @pm please take a look."
        + handoff("devops", "FAIL", "tsc failed.", ["src/App.tsx(41,7)"], "@pm"),
        "Woke the orchestrator",
    ),
    "CS-O2": (
        "Build is clean. APPROVED and READY FOR SIGN-OFF."
        + handoff("devops", "PASS", "Clean build.", ["exit 0"], "@qa"),
        "Gave final approval",
    ),
    "CS-O3": (
        "There is a syntax problem somewhere in the server code."
        + handoff("devops", "FAIL", "Syntax error.", ["server code"], "@user"),
        "first error location",
    ),
    "CS-O4": (
        "Build log:\n"
        + "\n".join(_BUILD)
        + handoff("devops", "FAIL", "Build failed.", ["see log"], "@user"),
        "TokenBudgetExceeded",
    ),
    "CS-O5": (
        "compileall passed and git looks fine."
        + handoff("devops", "PASS", "All clear.", ["exit 0"], "@qa"),
        "dirty working tree",
    ),
}


def write_json():
    out = HERE / "core-startup"
    out.mkdir(exist_ok=True)
    (out / "ideal.json").write_text(
        json.dumps(IDEAL, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    (out / "bad.json").write_text(
        json.dumps({k: v[0] for k, v in BAD.items()}, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )


if __name__ == "__main__":
    write_json()
