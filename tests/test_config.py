import copy
import tempfile
import unittest
from pathlib import Path

from harness import config as hc

MINIMAL = {
    "roles": ["pm", "discovery"],
    "worker_roles": ["discovery"],
    "local_endpoint": {"base_url": "http://127.0.0.1:8080/v1", "model": "m"},
}


class LoadTests(unittest.TestCase):
    def test_repo_config_loads(self):
        cfg = hc.load()
        self.assertEqual(cfg["evolve"]["candidates"], 4)
        self.assertEqual(cfg["max_retries"], 2)
        self.assertEqual(cfg["evolve"]["lambda"], 0.05)

    def test_defaults_filled(self):
        cfg = hc.validate(copy.deepcopy(MINIMAL))
        self.assertEqual(cfg["runner"]["seed"], 42)
        self.assertEqual(cfg["evolve"]["token_budget"], 400)
        self.assertEqual(cfg["evolve"]["mutator"]["base_url"], "http://127.0.0.1:8080/v1")
        self.assertEqual(cfg["evolve"]["mutator"]["model"], "m")
        self.assertIsNone(cfg["hermes_home"])

    def test_missing_required_key(self):
        bad = copy.deepcopy(MINIMAL)
        del bad["local_endpoint"]
        with self.assertRaisesRegex(hc.ConfigError, "local_endpoint"):
            hc.validate(bad)

    def test_wrong_type(self):
        bad = copy.deepcopy(MINIMAL)
        bad["evolve"] = {"candidates": "four"}
        with self.assertRaisesRegex(hc.ConfigError, r"evolve\.candidates: expected int, got str"):
            hc.validate(bad)

    def test_bool_rejected_for_int(self):
        bad = copy.deepcopy(MINIMAL)
        bad["max_retries"] = True  # type: ignore[assignment]
        with self.assertRaisesRegex(hc.ConfigError, "max_retries"):
            hc.validate(bad)

    def test_worker_not_in_roles(self):
        bad = copy.deepcopy(MINIMAL)
        bad["worker_roles"] = ["qa"]
        with self.assertRaisesRegex(hc.ConfigError, "qa"):
            hc.validate(bad)

    def test_profile_dir_must_be_plain_name(self):
        bad = copy.deepcopy(MINIMAL)
        bad["profile_dirs"] = {"pm": "../evil"}
        with self.assertRaisesRegex(hc.ConfigError, "plain folder name"):
            hc.validate(bad)

    def test_invalid_json_file(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "c.json"
            p.write_text("{not json", encoding="utf-8")
            with self.assertRaisesRegex(hc.ConfigError, "not valid JSON"):
                hc.load(p)

    def test_missing_file(self):
        with self.assertRaisesRegex(hc.ConfigError, "not found"):
            hc.load(Path(tempfile.gettempdir()) / "definitely-missing-harness.json")


class HermesHomeTests(unittest.TestCase):
    def setUp(self):
        self.cfg = hc.validate(copy.deepcopy(MINIMAL))

    def test_config_override_wins(self):
        cfg = dict(self.cfg, hermes_home="D:/custom")
        home = hc.resolve_hermes_home(
            cfg, {"HERMES_HOME": "E:/env", "LOCALAPPDATA": "C:/L"}, "win32"
        )
        self.assertEqual(home, Path("D:/custom"))

    def test_env_beats_platform_default(self):
        home = hc.resolve_hermes_home(
            self.cfg, {"HERMES_HOME": "E:/env", "LOCALAPPDATA": "C:/L"}, "win32"
        )
        self.assertEqual(home, Path("E:/env"))

    def test_blank_env_ignored(self):
        home = hc.resolve_hermes_home(
            self.cfg, {"HERMES_HOME": "  ", "LOCALAPPDATA": "C:/L"}, "win32"
        )
        self.assertEqual(home, Path("C:/L/hermes"))

    def test_windows_default_with_suffix(self):
        env = {"LOCALAPPDATA": "C:/L", "HERMES_DATA_DIR_SUFFIX": "-dev"}
        self.assertEqual(hc.resolve_hermes_home(self.cfg, env, "win32"), Path("C:/L/hermes-dev"))

    def test_windows_empty_localappdata(self):
        home = hc.resolve_hermes_home(self.cfg, {"LOCALAPPDATA": ""}, "win32")
        self.assertEqual(home, Path.home() / "AppData" / "Local" / "hermes")

    def test_posix_default(self):
        self.assertEqual(hc.resolve_hermes_home(self.cfg, {}, "linux"), Path.home() / ".hermes")

    def test_profile_dir_mapping(self):
        cfg = dict(self.cfg, profile_dirs={"pm": "project-manager"})
        self.assertEqual(hc.profile_dir(cfg, "pm", Path("H")), Path("H/profiles/project-manager"))
        self.assertEqual(hc.profile_dir(cfg, "discovery", Path("H")), Path("H/profiles/discovery"))


if __name__ == "__main__":
    unittest.main()
