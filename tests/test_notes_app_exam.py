import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "exams" / "_grader"))
sys.dont_write_bytecode = True

import grade_core as g  # noqa: E402

from harness import isolation  # noqa: E402

EXAM = REPO / "exams" / "notes-app"
ROLES = {"discovery", "system-architect", "qa", "devops"}


class NotesAppExamTests(unittest.TestCase):
    def setUp(self):
        self.source = g.load_json_list(EXAM / "source" / "scenarios.json")

    def test_every_scenario_is_valid_and_splits_are_consistent(self):
        self.assertEqual(g.exam_problems(EXAM), [])

    def test_counts_per_role_and_split(self):
        self.assertEqual(len(self.source), 100)
        for split, per_role in (("train", 20), ("holdout", 5)):
            items = g.load_split(EXAM, split)
            counts = {r: sum(s["role"] == r for s in items) for r in ROLES}
            self.assertEqual(counts, {r: per_role for r in ROLES}, split)

    def test_adversarial_share(self):
        neg = sum("negative" in s["tags"] for s in self.source)
        self.assertGreaterEqual(neg / len(self.source), 0.3)

    def test_every_scenario_has_handoff_and_budget(self):
        for s in self.source:
            types = [c["type"] for c in s["checks"]]
            self.assertIn("handoff_json", types, s["id"])
            self.assertIn("max_tokens", types, s["id"])

    def test_manifest_verifies(self):
        self.assertEqual(isolation.verify(REPO / "exams", "notes-app"), [])


if __name__ == "__main__":
    unittest.main()
