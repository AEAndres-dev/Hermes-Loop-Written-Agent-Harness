import unittest
from pathlib import Path

from harness import config as hc
from harness import soul

PROFILES = Path(__file__).resolve().parent.parent / "profiles"


class BaselineSoulTests(unittest.TestCase):
    def setUp(self):
        self.cfg = hc.load()

    def test_every_role_has_soul_and_version(self):
        for role in self.cfg["roles"]:
            self.assertTrue((PROFILES / role / "SOUL.md").is_file(), role)
            self.assertEqual(
                (PROFILES / role / "VERSION").read_text(encoding="utf-8").strip()[:1], "v", role
            )

    def test_workers_are_valid(self):
        for role in self.cfg["worker_roles"]:
            text = (PROFILES / role / "SOUL.md").read_text(encoding="utf-8")
            self.assertEqual(soul.problems(text, soul.WORKER_MAX_CHARS), [], role)
            self.assertIn(f'"role": "{role}"', text, role)

    def test_pm_is_valid_and_short(self):
        text = (PROFILES / "pm" / "SOUL.md").read_text(encoding="utf-8")
        self.assertEqual(soul.problems(text, soul.PM_MAX_CHARS, worker=False), [])
        self.assertIn("3 cloud calls", text)
        self.assertIn("MAX_RETRIES = 2", text)

    def test_workers_stay_under_mutation_cap(self):
        for role in self.cfg["worker_roles"]:
            size = len((PROFILES / role / "SOUL.md").read_text(encoding="utf-8"))
            self.assertLessEqual(size, self.cfg["evolve"]["max_soul_chars"], role)


class SoulRuleTests(unittest.TestCase):
    def test_detects_missing_header_and_length(self):
        out = soul.problems("# Identity\nhi\n", 5)
        self.assertTrue(any("missing headers" in p for p in out))
        self.assertTrue(any("too long" in p for p in out))

    def test_empty(self):
        self.assertEqual(soul.problems("   ", 100), ["empty"])


if __name__ == "__main__":
    unittest.main()
