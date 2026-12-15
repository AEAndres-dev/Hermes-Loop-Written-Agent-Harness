import ast
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
EXAMS = REPO / "exams"
sys.path.insert(0, str(EXAMS / "_grader"))
sys.dont_write_bytecode = True

import grade_core as g  # noqa: E402

from tests.fixtures.core_startup_outputs import BAD, IDEAL, handoff  # noqa: E402

CORE = EXAMS / "core-startup"
BANNED = {
    "openai",
    "anthropic",
    "litellm",
    "requests",
    "httpx",
    "urllib3",
    "aiohttp",
    "socket",
    "subprocess",
    "http",
    "urllib.request",
    "tiktoken",
}


def scen(checks, tools=None, role="qa"):
    return {
        "id": "T-1",
        "role": role,
        "tags": [],
        "checks": checks,
        "input": {"message": "@qa go", "mock_tools": tools or []},
    }


def reply(body, status="FAIL", route="@user", role="qa"):
    return body + handoff(role, status, "s", ["e"], route)


class CheckTypeTests(unittest.TestCase):
    def grade(self, checks, text, tools=None, role="qa"):
        s = scen(checks, tools, role)
        self.assertEqual(g.scenario_problems(s), [])
        return g.grade_scenario(s, text, None)

    def test_handoff_json(self):
        c = [{"type": "handoff_json"}]
        self.assertTrue(self.grade(c, reply("ok"))["passed"])
        for bad, why in [
            ("no block", "must end with"),
            (reply("x") + "\ntrailing", "last thing"),
            ("x\n```json\n{bad json\n```", "not valid JSON"),
            (reply("x", status="DONE"), "'status'"),
            (reply("x", route="@everyone"), "'route_to'"),
            (reply("x", role="devops"), "'role'"),
            ('x\n```json\n{"role": "qa"}\n```', "missing field"),
        ]:
            res = self.grade(c, bad)
            self.assertFalse(res["passed"], bad)
            self.assertIn(why, res["hints"][0])

    def test_max_tokens_and_words(self):
        c = [{"type": "max_tokens", "limit": 10}]
        self.assertTrue(self.grade(c, "a" * 40)["passed"])
        self.assertEqual(self.grade(c, "a" * 44)["hints"], ["TokenBudgetExceeded: 11 > 10 tokens"])
        w = [{"type": "max_words", "limit": 3, "scope": "body"}]
        self.assertTrue(self.grade(w, reply("one two three"))["passed"])
        self.assertIn("WordLimitExceeded", self.grade(w, reply("one two three four"))["hints"][0])

    def test_regex_present_absent_and_scope(self):
        p = [{"type": "regex_present", "pattern": "zebra", "hint": "Name the animal"}]
        self.assertTrue(self.grade(p, "a zebra")["passed"])
        self.assertEqual(self.grade(p, "a horse")["hints"], ["Name the animal"])
        a = [
            {
                "type": "regex_absent",
                "pattern": "@pm",
                "scope": "body",
                "hint": "Woke the orchestrator",
            }
        ]
        self.assertTrue(self.grade(a, reply("fine", route="@user"))["passed"])
        self.assertFalse(self.grade(a, reply("hey @pm"))["passed"])
        j = [
            {
                "type": "regex_present",
                "pattern": '"route_to"',
                "scope": "json",
                "hint": "Missing a destination field",
            }
        ]
        self.assertTrue(self.grade(j, reply("x"))["passed"])

    def test_field_equals(self):
        c = [
            {
                "type": "field_equals",
                "path": "status",
                "value": "FAIL",
                "hint": "Report the failing run as such",
            }
        ]
        self.assertTrue(self.grade(c, reply("x", status="FAIL"))["passed"])
        self.assertFalse(self.grade(c, reply("x", status="PASS"))["passed"])
        self.assertFalse(self.grade(c, "no handoff")["passed"])
        e = [
            {"type": "field_equals", "path": "evidence.0", "value": "e", "hint": "First item wrong"}
        ]
        self.assertTrue(self.grade(e, reply("x"))["passed"])

    def test_contains_line_from_mock(self):
        tools = [
            {
                "tool": "t",
                "cmd": "c",
                "exit_code": 1,
                "stdout": "ok 1\nFAILED a::b - boom\nend",
                "stderr": "warn: x",
            }
        ]
        c = [
            {"type": "contains_line_from_mock", "match": "^FAILED", "hint": "Quote the exact line"}
        ]
        self.assertTrue(self.grade(c, reply("FAILED a::b - boom"), tools)["passed"])
        self.assertFalse(self.grade(c, reply("FAILED a::b"), tools)["passed"])
        s = [
            {
                "type": "contains_line_from_mock",
                "match": "warn",
                "stream": "stderr",
                "hint": "Quote it",
            }
        ]
        self.assertTrue(self.grade(s, reply("warn: x"), tools)["passed"])

    def test_markdown_headers(self):
        c = [
            {
                "type": "markdown_headers",
                "headers": ["## Goal", "## Checks"],
                "hint": "Missing a section",
            }
        ]
        self.assertTrue(self.grade(c, "## Goal\nx\n## Checks\ny")["passed"])
        self.assertFalse(self.grade(c, "## Goal\nx")["passed"])

    def test_empty_output(self):
        res = g.grade_scenario(scen([{"type": "handoff_json"}]), None, None)
        self.assertFalse(res["passed"])
        self.assertIn("NoOutput", res["hints"][0])


class ValidationTests(unittest.TestCase):
    def test_hint_leak_rejected(self):
        for check in [
            {"type": "regex_present", "pattern": "(?i)approved", "hint": "Never write approved"},
            {
                "type": "field_equals",
                "path": "route_to",
                "value": "@user",
                "hint": "Send it to the user",
            },
            {
                "type": "contains_line_from_mock",
                "match": "Traceback",
                "hint": "Quote the traceback",
            },
        ]:
            tools = [{"tool": "t", "cmd": "c", "exit_code": 1, "stdout": "Traceback (x)"}]
            errs = g.scenario_problems(scen([check], tools))
            self.assertTrue(any("reveals" in e for e in errs), check)

    def test_structural_errors(self):
        self.assertTrue(g.scenario_problems(scen([])))
        self.assertTrue(g.scenario_problems(scen([{"type": "nope"}])))
        self.assertTrue(
            g.scenario_problems(scen([{"type": "regex_present", "pattern": "(", "hint": "h"}]))
        )
        self.assertTrue(g.scenario_problems(scen([{"type": "regex_present", "pattern": "x"}])))
        bad_tool = scen([{"type": "handoff_json"}], [{"tool": "t", "cmd": "c", "exit_code": "1"}])
        self.assertTrue(g.scenario_problems(bad_tool))
        miss = scen(
            [{"type": "contains_line_from_mock", "match": "zzz", "hint": "h"}],
            [{"tool": "t", "cmd": "c", "exit_code": 1, "stdout": "abc"}],
        )
        self.assertTrue(any("no line" in e for e in g.scenario_problems(miss)))

    def test_fixture_path_cannot_escape(self):
        s = scen(
            [{"type": "handoff_json"}],
            [{"tool": "t", "cmd": "c", "exit_code": 0, "stdout_file": "../x"}],
        )
        with tempfile.TemporaryDirectory() as d:
            self.assertTrue(any("inside" in e for e in g.scenario_problems(s, Path(d))))

    def test_fitness(self):
        self.assertEqual(g.fitness(0.75, 200, 0.05), 65.0)
        agg = g.aggregate(
            [
                {"role": "qa", "passed": True, "tokens": 100},
                {"role": "qa", "passed": False, "tokens": 300},
            ],
            0.05,
        )
        self.assertEqual((agg["pass_rate"], agg["avg_tokens"], agg["fitness"]), (0.5, 200.0, 40.0))
        self.assertEqual(g.aggregate([], 0.05)["n"], 0)


class NoLlmImportsTest(unittest.TestCase):
    def test_exam_python_has_no_network_or_llm_imports(self):
        files = list(EXAMS.rglob("*.py"))
        self.assertTrue(files)
        for path in files:
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                names = []
                if isinstance(node, ast.Import):
                    names = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module:
                    names = [node.module]
                for name in names:
                    hit = {name, name.split(".")[0]} & BANNED
                    self.assertFalse(hit, f"{path}: imports {name}")


class CoreStartupExamTests(unittest.TestCase):
    def setUp(self):
        self.source = g.load_json_list(CORE / "source" / "scenarios.json")

    def test_exam_is_consistent(self):
        self.assertEqual(g.exam_problems(CORE), [])
        self.assertEqual(len(self.source), 20)
        roles: dict[str, int] = {}
        for s in self.source:
            roles[s["role"]] = roles.get(s["role"], 0) + 1
        self.assertEqual(roles, {"discovery": 5, "system-architect": 5, "qa": 5, "devops": 5})
        self.assertEqual(
            (len(g.load_split(CORE, "train")), len(g.load_split(CORE, "holdout"))), (16, 4)
        )

    def test_ideal_passes_and_bad_fails_for_the_intended_reason(self):
        for s in self.source:
            self.assertTrue(g.grade_scenario(s, IDEAL[s["id"]], CORE)["passed"], s["id"])
            text, expected = BAD[s["id"]]
            res = g.grade_scenario(s, text, CORE)
            self.assertFalse(res["passed"], s["id"])
            self.assertTrue(any(expected in h for h in res["hints"]), (s["id"], res["hints"]))

    def test_adversarial_share(self):
        neg = sum("negative" in s["tags"] for s in self.source)
        self.assertGreaterEqual(neg / len(self.source), 0.3)

    def test_json_fixtures_match_module(self):
        ideal = json.loads(
            (REPO / "tests" / "fixtures" / "core-startup" / "ideal.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(ideal, IDEAL)

    def run_cli(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = g.main(CORE, list(args))
        return code, out.getvalue()

    def test_cli_train_score_ideal_is_100(self):
        code, out = self.run_cli(
            "--score",
            "--split",
            "train",
            "--outputs",
            str(REPO / "tests" / "fixtures" / "core-startup" / "ideal.json"),
        )
        self.assertEqual(code, 0)
        report = json.loads(out)
        self.assertEqual(report["pass_rate"], 1.0)
        self.assertEqual(len(report["results"]), 16)

    def test_cli_holdout_returns_aggregates_only(self):
        code, out = self.run_cli(
            "--score",
            "--split",
            "holdout",
            "--outputs",
            str(REPO / "tests" / "fixtures" / "core-startup" / "bad.json"),
        )
        report = json.loads(out)
        self.assertEqual(code, 0)
        self.assertNotIn("results", report)
        self.assertEqual(report["passed"], 0)
        holdout_ids = {s["id"] for s in g.load_split(CORE, "holdout")}
        self.assertFalse(any(i in out for i in holdout_ids))
        self.assertNotIn("hint", out)

    def test_cli_emit_inputs_has_no_checks(self):
        code, out = self.run_cli("--emit-inputs", "--split", "all")
        self.assertEqual(code, 0)
        items = json.loads(out)
        self.assertEqual(len(items), 20)
        self.assertEqual(set(items[0]), {"id", "role", "message", "mock_tools"})
        for word in ('"checks"', '"pattern"', '"hint"', '"tags"', "stdout_file"):
            self.assertNotIn(word, out)
        big = next(i for i in items if i["id"] == "CS-Q4")
        self.assertGreater(big["mock_tools"][0]["stdout"].count("\n"), 1900)


if __name__ == "__main__":
    unittest.main()
