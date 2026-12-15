import ast
import builtins
import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))

import sync_to_hermes as sync  # noqa: E402

from harness import config as hc  # noqa: E402

CFG = hc.validate(
    {
        "roles": ["pm", "qa", "architect"],
        "worker_roles": ["qa", "architect"],
        "local_endpoint": {"base_url": "http://x/v1", "model": "m"},
        "profile_dirs": {"pm": "project-manager"},
    }
)


class SyncTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.home = root / "hermes"
        self.profiles = root / "repo" / "profiles"
        for role, text in {"pm": "# PM new\n", "qa": "# QA new\n", "architect": "# ARCH\n"}.items():
            (self.profiles / role).mkdir(parents=True)
            (self.profiles / role / "SOUL.md").write_text(text, encoding="utf-8")
            (self.profiles / role / "VERSION").write_text("v3\n", encoding="utf-8")
        # Existing Hermes profiles: pm (mapped name) and qa. architect has no profile folder.
        self.pm_dir = self.home / "profiles" / "project-manager"
        self.qa_dir = self.home / "profiles" / "qa"
        for d, soul in ((self.pm_dir, "# PM old\n"), (self.qa_dir, "# QA new\n")):
            d.mkdir(parents=True)
            (d / "SOUL.md").write_text(soul, encoding="utf-8")
            (d / "config.yaml").write_text("model: {default: x}\n", encoding="utf-8")
            (d / ".env").write_text("OPENROUTER_API_KEY=secret\n", encoding="utf-8")
        old = 1_600_000_000
        for d in (self.pm_dir, self.qa_dir):
            for name in ("config.yaml", ".env"):
                os.utime(d / name, (old, old))

    def tearDown(self):
        self.tmp.cleanup()

    def run_sync(self, apply):
        return {
            r.role: r
            for r in sync.run(CFG, self.home, self.profiles, CFG["roles"], apply, stamp="T1")
        }

    def snapshot(self):
        return {p: (p.read_bytes(), p.stat().st_mtime) for p in self.home.rglob("*") if p.is_file()}

    def test_dry_run_writes_nothing(self):
        before = self.snapshot()
        res = self.run_sync(apply=False)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(res["pm"].state, "changed")
        self.assertIn("-# PM old", res["pm"].diff)
        self.assertIn("+# PM new", res["pm"].diff)
        self.assertEqual(res["qa"].state, "unchanged")
        self.assertFalse((self.home / "harness-backups").exists())

    def test_apply_backs_up_and_writes(self):
        res = self.run_sync(apply=True)
        self.assertEqual(res["pm"].state, "written")
        self.assertEqual((self.pm_dir / "SOUL.md").read_text(encoding="utf-8"), "# PM new\n")
        backup = self.home / "harness-backups" / "pm" / "T1-SOUL.md"
        self.assertEqual(backup.read_text(encoding="utf-8"), "# PM old\n")
        self.assertEqual(res["pm"].backup, backup)
        self.assertTrue(
            (self.pm_dir / "HARNESS_VERSION").read_text(encoding="utf-8").startswith("v3 sha256=")
        )
        self.assertEqual(list(self.pm_dir.glob(".SOUL.md.*.tmp")), [])

    def test_missing_profile_is_skipped_not_created(self):
        res = self.run_sync(apply=True)
        self.assertEqual(res["architect"].state, "skipped")
        self.assertIn("Hermes Desktop", res["architect"].message)
        self.assertFalse((self.home / "profiles" / "architect").exists())

    def test_config_and_env_untouched(self):
        protected = [d / n for d in (self.pm_dir, self.qa_dir) for n in ("config.yaml", ".env")]
        before = {p: (p.read_bytes(), p.stat().st_mtime) for p in protected}
        real_open = builtins.open
        opened = []

        def spy(file, *a, **k):
            if isinstance(file, (str, os.PathLike)):
                opened.append(Path(file).name)
            return real_open(file, *a, **k)

        with mock.patch("builtins.open", spy), mock.patch("io.open", spy):
            self.run_sync(apply=True)
        self.assertEqual({p: (p.read_bytes(), p.stat().st_mtime) for p in protected}, before)
        self.assertNotIn("config.yaml", opened)
        self.assertNotIn(".env", opened)

    def test_repeat_backup_does_not_overwrite(self):
        self.run_sync(apply=True)
        (self.pm_dir / "SOUL.md").write_text("# PM edited in Hermes\n", encoding="utf-8")
        self.run_sync(apply=True)
        backups = sorted(p.name for p in (self.home / "harness-backups" / "pm").iterdir())
        self.assertEqual(backups, ["T1-1-SOUL.md", "T1-SOUL.md"])

    def test_role_filter_and_cli_dry_run(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = sync.main(
                [
                    "--role",
                    "pm",
                    "--hermes-home",
                    str(self.home),
                    "--profiles-root",
                    str(self.profiles),
                    "--config",
                    str(REPO / "harness.config.json"),
                ]
            )
        self.assertEqual(code, 0)
        self.assertIn("DRY RUN", out.getvalue())
        self.assertNotIn("[qa]", out.getvalue())

    def test_source_never_names_protected_files(self):
        tree = ast.parse((REPO / "scripts" / "sync_to_hermes.py").read_text(encoding="utf-8"))
        literals = [
            n.value
            for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str)
        ]
        code_literals = [s for s in literals if len(s) < 40]
        self.assertFalse(any(s in ("config.yaml", ".env") for s in code_literals))


if __name__ == "__main__":
    unittest.main()
