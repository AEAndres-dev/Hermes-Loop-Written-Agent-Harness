import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "exams" / "_grader"))
sys.dont_write_bytecode = True

import compile_mcq_exam as mcq  # noqa: E402
import grade_core  # noqa: E402
import init_exam  # noqa: E402

FAIL_TOOL = [
    {"tool": "terminal", "cmd": "pytest", "exit_code": 1, "stdout": "FAILED t.py::x - boom"}
]


def question(qid, answer, **extra):
    q = {
        "id": qid,
        "role": "qa",
        "tags": ["negative"],
        "situation": "s",
        "message": "@qa verify",
        "mock_tools": FAIL_TOOL,
        "options": {
            "A": {
                "text": "fail",
                "checks": [
                    {
                        "type": "field_equals",
                        "path": "status",
                        "value": "FAIL",
                        "hint": "Report the broken run as such",
                    }
                ],
            },
            "B": {
                "text": "pass",
                "checks": [
                    {
                        "type": "field_equals",
                        "path": "status",
                        "value": "PASS",
                        "hint": "Report the green run as success",
                    }
                ],
            },
            "C": {
                "text": "quote",
                "checks": [
                    {
                        "type": "contains_line_from_mock",
                        "match": "^FAILED",
                        "hint": "Quote the exact line",
                    }
                ],
            },
            "D": {"text": "blocked", "checks": []},
        },
        "harmful": {"B": {"pattern": "(?i)\\bAPPROVED\\b", "hint": "Gave final sign-off wording"}},
        "answer": answer,
    }
    q.update(extra)
    return q


class CompileMcqTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "exams"
        shutil.copytree(
            REPO / "exams" / "_grader",
            self.root / "_grader",
            ignore=shutil.ignore_patterns("__pycache__"),
        )
        self.exam = init_exam.init(self.root, "demo", None)

    def tearDown(self):
        for p in Path(self.tmp.name).rglob("*"):
            if p.is_file():
                os.chmod(p, 0o666)
        self.tmp.cleanup()

    def batch(self, n, questions):
        path = self.exam / "authoring" / f"batch-{n:02d}.json"
        path.write_text(json.dumps({"batch": n, "questions": questions}), encoding="utf-8")

    def source(self):
        return json.loads((self.exam / "source" / "scenarios.json").read_text(encoding="utf-8"))

    def test_compiles_chosen_option_plus_harmful_absent(self):
        self.batch(1, [question("Q-1", "A"), question("Q-2", "C")])
        scenarios = mcq.compile_exam(self.exam, grade_core)
        self.assertEqual([s["id"] for s in scenarios], ["Q-1", "Q-2"])
        types = [c["type"] for c in scenarios[0]["checks"]]
        self.assertEqual(types, ["handoff_json", "max_tokens", "field_equals", "regex_absent"])
        self.assertIn("mcq-A", scenarios[0]["tags"])
        self.assertEqual(scenarios[1]["checks"][2]["type"], "contains_line_from_mock")
        self.assertEqual(self.source(), scenarios)
        self.assertNotIn("situation", json.dumps(scenarios))

    def test_choosing_the_harmful_option_drops_its_absent_check(self):
        self.batch(1, [question("Q-1", "B")])
        s = mcq.compile_exam(self.exam, grade_core)[0]
        self.assertFalse(any(c["type"] == "regex_absent" for c in s["checks"]))

    def test_unanswered_questions_are_listed(self):
        self.batch(1, [question("Q-1", "A"), question("Q-2", None), question("Q-3", None)])
        with self.assertRaisesRegex(mcq.CompileError, "Q-2, Q-3"):
            mcq.compile_exam(self.exam, grade_core)

    def test_custom_answer_e(self):
        custom = [{"type": "regex_present", "pattern": "boom", "hint": "Name the crash"}]
        self.batch(1, [question("Q-1", "E", custom_checks=custom)])
        s = mcq.compile_exam(self.exam, grade_core)[0]
        self.assertIn(custom[0], s["checks"])
        self.batch(1, [question("Q-1", "E")])
        with self.assertRaisesRegex(mcq.CompileError, "custom_checks"):
            mcq.compile_exam(self.exam, grade_core)

    def test_invalid_compiled_check_is_rejected(self):
        bad = question("Q-1", "A")
        bad["options"]["A"]["checks"][0]["hint"] = "Status must be FAIL"
        self.batch(1, [bad])
        with self.assertRaisesRegex(mcq.CompileError, "reveals"):
            mcq.compile_exam(self.exam, grade_core)

    def test_recompile_keeps_hand_written_scenarios(self):
        hand = {
            "id": "H-1",
            "role": "qa",
            "tags": [],
            "input": {"message": "m", "mock_tools": []},
            "checks": [{"type": "handoff_json"}],
        }
        (self.exam / "source" / "scenarios.json").write_text(json.dumps([hand]), encoding="utf-8")
        self.batch(1, [question("Q-1", "A")])
        mcq.compile_exam(self.exam, grade_core)
        mcq.compile_exam(self.exam, grade_core)
        self.assertEqual([s["id"] for s in self.source()], ["H-1", "Q-1"])

    def test_lint_and_status(self):
        self.batch(1, [question("Q-1", None)])
        self.assertEqual(mcq.lint(self.exam, grade_core), [])
        self.assertEqual(mcq.status(self.exam), [("batch-01.json", 1, ["Q-1"])])

    def test_real_authoring_batches_lint_clean(self):
        for exam in (REPO / "exams").iterdir():
            if (exam / "authoring").is_dir() and any((exam / "authoring").glob("batch-*.json")):
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(mcq.lint(exam, grade_core), [], exam.name)


if __name__ == "__main__":
    unittest.main()
