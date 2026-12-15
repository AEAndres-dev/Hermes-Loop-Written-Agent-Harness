import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))
sys.dont_write_bytecode = True

import evolve  # noqa: E402

from harness.mutator import BEGIN, END, Mutator, extract, hint_digest  # noqa: E402
from harness.runner import Runner  # noqa: E402
from tests.fixtures.core_startup_outputs import BAD, IDEAL  # noqa: E402

GIT_ENV = {
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@example.com",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@example.com",
}
CORE = REPO / "exams" / "core-startup"


def load(name):
    return json.loads((CORE / name).read_text(encoding="utf-8"))


MSG_TO_ID = {s["input"]["message"]: s["id"] for s in load("source/scenarios.json")}
HOLDOUT_IDS = {s["id"] for s in load("exam_holdout.json")}


def scenario_id(messages):
    return MSG_TO_ID[messages[1]["content"].split("\n")[0]]


def worker_client(holdout_regresses=False):
    """FIXED in the SOUL -> ideal replies; BROKEN -> empty replies; otherwise bad replies."""

    def client(base_url, model, messages, **kw):
        soul, sid = messages[0]["content"], scenario_id(messages)
        if "BROKEN" in soul:
            return ""
        if "FIXED" in soul:
            if holdout_regresses and sid in HOLDOUT_IDS:
                return BAD[sid][0]
            return IDEAL[sid]
        if holdout_regresses and sid in HOLDOUT_IDS:
            return IDEAL[sid]
        return BAD[sid][0]

    return client


def mutator_client(base_url, model, messages, seed, **kw):
    extracted = extract(messages[1]["content"])
    assert extracted is not None
    soul = extracted.rstrip("\n")
    return {
        1: f"{BEGIN}\n{soul}\n<!-- BROKEN -->\n{END}",
        2: f"thinking...\n{BEGIN}\n{soul}\n<!-- FIXED -->\n{END}",
        3: f"{BEGIN}\n# just a title\n{END}",
        4: f"{BEGIN}\n{soul}\n{END}",
    }[seed]


class EvolveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.repo = Path(self.tmp.name) / "repo"
        self.repo.mkdir()
        for rel in ("profiles", "harness.config.json", ".gitignore", ".gitattributes"):
            src = REPO / rel
            (
                shutil.copytree(src, self.repo / rel)
                if src.is_dir()
                else shutil.copy(src, self.repo / rel)
            )
        for rel in ("exams/_grader", "exams/core-startup"):
            shutil.copytree(
                REPO / rel, self.repo / rel, ignore=shutil.ignore_patterns("__pycache__")
            )
        self.env = dict(os.environ, **GIT_ENV)
        for cmd in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-q", "-m", "init"]):
            subprocess.run(
                ["git", "-C", str(self.repo), *cmd], check=True, env=self.env, capture_output=True
            )
        self._old_env = {k: os.environ.get(k) for k in GIT_ENV}
        os.environ.update(GIT_ENV)

    def tearDown(self):
        for k, v in self._old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        subprocess.run(["git", "-C", str(self.repo), "worktree", "prune"], capture_output=True)
        for p in Path(self.tmp.name).rglob("*"):
            if p.is_file():
                os.chmod(p, 0o666)
        self.tmp.cleanup()

    def git(self, *args):
        return subprocess.run(
            ["git", "-C", str(self.repo), *args], capture_output=True, text=True, env=self.env
        ).stdout

    def run_evolve(self, stamp, holdout_regresses=False, extra=()):
        runner = Runner(
            base_url="fake",
            model="worker",
            client=worker_client(holdout_regresses),
            cache_dir=self.repo / "runs" / "cache",
        )
        self.mutator = Mutator(base_url="fake", model="mut", client=mutator_client)
        argv = [
            "--exam",
            str(self.repo / "exams" / "core-startup"),
            "--roles",
            "qa",
            "--generations",
            "2",
            "--config",
            str(self.repo / "harness.config.json"),
            "--stamp",
            stamp,
            "--quiet",
            *extra,
        ]
        with contextlib.redirect_stderr(io.StringIO()) as err:
            code = evolve.run(argv, runner=runner, mutator=self.mutator, repo=self.repo)
        self.stderr = err.getvalue()
        return code

    def test_fixing_candidate_is_promoted_on_a_new_branch(self):
        before = (self.repo / "profiles" / "qa" / "SOUL.md").read_text(encoding="utf-8")
        self.assertEqual(self.run_evolve("t1"), 0)
        results = json.loads(
            (self.repo / "runs" / "t1" / "results.json").read_text(encoding="utf-8")
        )[0]
        self.assertTrue(results["promote"])
        self.assertIn("FIXED", results["soul"])
        self.assertEqual(results["best"]["pass_rate"], 1.0)
        # Branch has the winner and a bumped VERSION; the checkout is untouched.
        self.assertIn("evolve/t1", self.git("branch", "--list", "evolve/t1"))
        self.assertIn("FIXED", self.git("show", "evolve/t1:profiles/qa/SOUL.md"))
        self.assertEqual(self.git("show", "evolve/t1:profiles/qa/VERSION").strip(), "v2")
        self.assertEqual(
            (self.repo / "profiles" / "qa" / "SOUL.md").read_text(encoding="utf-8"), before
        )
        self.assertEqual(self.git("status", "--porcelain").strip(), "")
        self.assertFalse((self.repo / "runs" / "t1" / "wt").exists())
        report = (self.repo / "runs" / "t1" / "report.md").read_text(encoding="utf-8")
        self.assertIn("git merge evolve/t1", report)
        self.assertIn("PROMOTE v1 -> v2", report)
        log = (self.repo / "runs" / "t1" / "log.jsonl").read_text(encoding="utf-8")
        self.assertIn("candidate_rejected", log)  # the invalid and the identical candidates

    def test_regressing_candidate_never_wins_and_selection_is_deterministic(self):
        self.run_evolve("a", extra=("--no-promote",))
        self.run_evolve("b", extra=("--no-promote",))
        ra = json.loads((self.repo / "runs" / "a" / "results.json").read_text(encoding="utf-8"))[0]
        rb = json.loads((self.repo / "runs" / "b" / "results.json").read_text(encoding="utf-8"))[0]
        self.assertEqual(ra["soul"], rb["soul"])
        self.assertNotIn("BROKEN", ra["soul"])
        self.assertEqual(self.git("branch", "--list", "evolve/*").strip(), "")

    def test_mutator_never_sees_checks_inputs_or_holdout(self):
        self.run_evolve("m", extra=("--no-promote",))
        # Everything exam-derived sits in the failure-message section; the SOUL.md that follows
        # is the mutator's own working copy and may legitimately mention @pm etc.
        sections = [m[1]["content"].split("Current SOUL.md:")[0] for m in self.mutator.requests]
        self.assertTrue(sections and all("Failure messages" in x for x in sections))
        sent = json.dumps(sections)
        scenarios = load("source/scenarios.json")
        for s in scenarios:
            self.assertNotIn(s["id"], sent)
            self.assertNotIn(s["input"]["message"], sent)
            for c in s["checks"]:
                for key in ("pattern", "match"):
                    if key in c:
                        self.assertNotIn(json.dumps(c[key])[1:-1], sent)
        self.assertNotIn("holdout", sent.lower())

    def test_holdout_drop_blocks_promotion(self):
        self.assertEqual(self.run_evolve("h", holdout_regresses=True), 0)
        r = json.loads((self.repo / "runs" / "h" / "results.json").read_text(encoding="utf-8"))[0]
        self.assertFalse(r["promote"])
        self.assertEqual(r["reason"], "holdout pass rate dropped")
        self.assertEqual(self.git("branch", "--list", "evolve/*").strip(), "")
        self.assertIn(
            "No role was promoted",
            (self.repo / "runs" / "h" / "report.md").read_text(encoding="utf-8"),
        )

    def test_dirty_profiles_abort(self):
        (self.repo / "profiles" / "qa" / "SOUL.md").write_text("# edited\n", encoding="utf-8")
        self.assertEqual(self.run_evolve("d"), 2)
        self.assertIn("uncommitted", self.stderr)

    def test_tampered_manifest_aborts(self):
        target = self.repo / "exams" / "core-startup" / "exam_train.json"
        os.chmod(target, 0o666)
        target.write_bytes(target.read_bytes() + b" ")
        self.assertEqual(self.run_evolve("x", extra=("--no-promote",)), 2)
        self.assertIn("do not verify", self.stderr)


class MutatorUnitTests(unittest.TestCase):
    def test_digest_drops_ids_and_counts(self):
        res = [
            {"id": "A", "passed": False, "hints": ["h1", "h2"]},
            {"id": "B", "passed": False, "hints": ["h1"]},
            {"id": "C", "passed": True, "hints": []},
        ]
        self.assertEqual(hint_digest(res), [("h1", 2), ("h2", 1)])

    def test_extract_takes_last_block_and_strips_think(self):
        text = f"<think>{BEGIN}x{END}</think>{BEGIN}\nfirst\n{END} then {BEGIN}\nsecond\n{END}"
        self.assertEqual(extract(text), "second\n")
        self.assertIsNone(extract("no markers"))

    def test_pick_best_tie_breaks(self):
        e = [
            {"fitness": 90, "soul": "aaaa", "seed": 1},
            {"fitness": 90, "soul": "aa", "seed": 3},
            {"fitness": 90, "soul": "bb", "seed": 2},
            {"fitness": 80, "soul": "a", "seed": 4},
        ]
        self.assertEqual(evolve.pick_best(e)["seed"], 2)


if __name__ == "__main__":
    unittest.main()
