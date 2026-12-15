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
sys.dont_write_bytecode = True

import freeze_exams  # noqa: E402
import init_exam  # noqa: E402
import split_exam  # noqa: E402

from harness import isolation  # noqa: E402

ROLES = ["discovery", "system-architect", "qa", "devops"]


def synthetic(n_per_role, start=0):
    out = []
    for role in ROLES:
        for i in range(start, start + n_per_role):
            out.append(
                {
                    "id": f"S-{role}-{i:03d}",
                    "role": role,
                    "tags": [],
                    "input": {"message": f"@{role} case {i}", "mock_tools": []},
                    "checks": [{"type": "handoff_json"}, {"type": "max_tokens", "limit": 400}],
                }
            )
    return out


def quiet(fn, *args):
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        return fn(*args)


class ExamToolTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "exams"
        shutil.copytree(
            REPO / "exams" / "_grader",
            self.root / "_grader",
            ignore=shutil.ignore_patterns("__pycache__"),
        )
        self.exam = init_exam.init(self.root, "demo", "C:/somewhere")

    def tearDown(self):
        for p in Path(self.tmp.name).rglob("*"):
            if p.is_file():
                os.chmod(p, 0o666)
        self.tmp.cleanup()

    def write_source(self, scenarios):
        (self.exam / "source" / "scenarios.json").write_text(
            json.dumps(scenarios), encoding="utf-8"
        )

    def read(self, name):
        return [s["id"] for s in json.loads((self.exam / name).read_text(encoding="utf-8"))]

    def test_init_layout_and_refuses_existing(self):
        for rel in (
            "grade.py",
            "README.md",
            "source/scenarios.json",
            "exam_train.json",
            "exam_holdout.json",
        ):
            self.assertTrue((self.exam / rel).is_file(), rel)
        self.assertIn("C:/somewhere", (self.exam / "README.md").read_text(encoding="utf-8"))
        with self.assertRaises(FileExistsError):
            init_exam.init(self.root, "demo", None)
        with self.assertRaises(ValueError):
            init_exam.init(self.root, "Bad Name", None)

    def test_split_is_stratified_and_stable(self):
        self.write_source(synthetic(25))
        counts = split_exam.split(self.exam)
        for role in ROLES:
            self.assertEqual(counts[role], {"train": 20, "holdout": 5})
        train1, hold1 = set(self.read("exam_train.json")), set(self.read("exam_holdout.json"))
        self.assertEqual(split_exam.split(self.exam), counts)  # idempotent
        self.write_source(synthetic(25) + synthetic(3, start=25))
        split_exam.split(self.exam)
        train2, hold2 = set(self.read("exam_train.json")), set(self.read("exam_holdout.json"))
        self.assertTrue(train1 <= train2 and hold1 <= hold2)
        self.assertEqual(len(train2) + len(hold2), 112)

    def test_empty_exam_splits_and_grades_as_no_scenarios(self):
        self.assertEqual(split_exam.split(self.exam), {})
        outputs = Path(self.tmp.name) / "o.json"
        outputs.write_text("{}", encoding="utf-8")
        sys.path.insert(0, str(self.root / "_grader"))
        import grade_core

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = grade_core.main(
                self.exam, ["--score", "--split", "train", "--outputs", str(outputs)]
            )
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out.getvalue())["note"], "no scenarios")

    def test_freeze_verify_tamper_unfreeze(self):
        self.write_source(synthetic(5))
        split_exam.split(self.exam)
        args = ["--exams-root", str(self.root)]
        self.assertEqual(quiet(freeze_exams.main, ["--exam", "demo", *args]), 0)
        self.assertEqual(isolation.verify(self.root, "demo"), [])
        self.assertEqual(quiet(freeze_exams.main, ["--verify", *args]), 0)
        self.assertFalse(os.access(self.exam / "exam_train.json", os.W_OK))
        manifest = (self.exam / "MANIFEST.sha256").read_text(encoding="utf-8")
        self.assertIn("_grader/grade_core.py", manifest)

        # Split refuses while frozen.
        self.assertEqual(quiet(split_exam.main, ["--exam", "demo", *args]), 2)

        # One-byte tamper in the exam is detected.
        target = self.exam / "exam_holdout.json"
        os.chmod(target, 0o666)
        target.write_bytes(target.read_bytes() + b" ")
        self.assertIn("demo: modified demo/exam_holdout.json", isolation.verify(self.root, "demo"))
        self.assertEqual(quiet(freeze_exams.main, ["--verify", *args]), 1)

        # Tampering with the shared grader breaks the manifest too.
        quiet(freeze_exams.main, ["--unfreeze", "--exam", "demo", *args])
        split_exam.split(self.exam)
        quiet(freeze_exams.main, ["--exam", "demo", *args])
        quiet(freeze_exams.main, ["--unfreeze-grader", *args])
        (self.root / "_grader" / "grade_core.py").write_text("# changed\n", encoding="utf-8")
        self.assertIn("demo: modified _grader/grade_core.py", isolation.verify(self.root, "demo"))

    def test_new_file_detected_and_other_exams_untouched(self):
        other = init_exam.init(self.root, "other", None)
        quiet(freeze_exams.main, ["--exam", "other", "--exams-root", str(self.root)])
        before = (other / "MANIFEST.sha256").read_bytes()
        self.write_source(synthetic(5))
        split_exam.split(self.exam)
        quiet(freeze_exams.main, ["--exam", "demo", "--exams-root", str(self.root)])
        self.assertEqual((other / "MANIFEST.sha256").read_bytes(), before)
        (self.exam / "authoring" / "sneaky.json").write_text("{}", encoding="utf-8")
        self.assertIn(
            "demo: unexpected new file demo/authoring/sneaky.json",
            isolation.verify(self.root, "demo"),
        )

    def test_freeze_rejects_invalid_exam(self):
        self.write_source(synthetic(5))  # not split yet
        code = quiet(freeze_exams.main, ["--exam", "demo", "--exams-root", str(self.root)])
        self.assertEqual(code, 1)
        self.assertFalse((self.exam / "MANIFEST.sha256").exists())


if __name__ == "__main__":
    unittest.main()
