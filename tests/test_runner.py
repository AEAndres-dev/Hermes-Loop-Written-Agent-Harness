import tempfile
import unittest
from pathlib import Path

from harness import runner as rn
from tests.fake_llm import FakeError, FakeLLM

INP = {
    "id": "X-1",
    "message": "@qa verify",
    "mock_tools": [
        {
            "tool": "terminal",
            "cmd": "pytest",
            "exit_code": 1,
            "stdout": "FAILED a::b",
            "stderr": "",
        },
        {"tool": "git", "cmd": "git status", "exit_code": 0, "stdout": "", "stderr": ""},
    ],
}


class RenderTests(unittest.TestCase):
    def test_transcript(self):
        text = rn.render_user_message(INP)
        self.assertTrue(text.startswith("@qa verify"))
        self.assertIn("[1] terminal: $ pytest\nexit_code: 1\nstdout:\nFAILED a::b", text)
        self.assertIn("[2] git: $ git status\nexit_code: 0\n(no output)", text)
        self.assertIn("final reply now", text)


class RunnerHttpTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def make(self, url, **kw):
        return rn.Runner(base_url=url, model="m", cache_dir=Path(self.tmp.name) / "cache", **kw)

    def test_request_shape_auth_and_cache(self):
        fake = FakeLLM(lambda body: "<think>hmm</think>\nhello")
        with fake as url:
            r = self.make(url, api_key="secret-key")
            self.assertEqual(r.run_one("SOUL TEXT", INP), "hello")
            self.assertEqual(r.run_one("SOUL TEXT", INP), "hello")
            r.run_one("OTHER SOUL", INP)
        self.assertEqual((r.calls, r.hits), (2, 1))
        body = fake.bodies[0]
        self.assertEqual([m["role"] for m in body["messages"]], ["system", "user"])
        self.assertEqual(body["messages"][0]["content"], "SOUL TEXT")
        self.assertEqual((body["temperature"], body["seed"], body["stream"]), (0, 42, False))
        self.assertEqual(body["_headers"].get("Authorization"), "Bearer secret-key")
        self.assertEqual(len(list((Path(self.tmp.name) / "cache").rglob("*.json"))), 2)

    def test_http_error_becomes_failed_scenario_and_is_not_cached(self):
        def boom(body):
            raise FakeError(503, "overloaded")

        with FakeLLM(boom) as url:
            r = self.make(url)
            self.assertIsNone(r.run_one("S", INP))
            self.assertIsNone(r.run_one("S", INP))
        self.assertEqual(r.calls, 2)
        self.assertIn("HTTP 503", r.errors["X-1"])

    def test_timeout_and_unreachable(self):
        with FakeLLM(lambda body: "late", delay=1.5) as url:
            r = self.make(url, timeout=0.3)
            self.assertIsNone(r.run_one("S", INP))
        self.assertIn("X-1", r.errors)
        r2 = self.make("http://127.0.0.1:9/v1", timeout=1)
        self.assertIsNone(r2.run_one("S", INP))

    def test_cache_key_depends_on_soul_model_and_params(self):
        r = self.make("http://x/v1")
        k = r.cache_key("S", INP)
        self.assertNotEqual(k, r.cache_key("S2", INP))
        self.assertNotEqual(k, rn.Runner(base_url="x", model="m2").cache_key("S", INP))
        self.assertNotEqual(k, rn.Runner(base_url="x", model="m", seed=7).cache_key("S", INP))

    def test_api_key_from_env(self):
        import os

        os.environ["HARNESS_TEST_KEY"] = "abc"
        try:
            self.assertEqual(rn.api_key_from({"api_key_env": "HARNESS_TEST_KEY"}), "abc")
            self.assertIsNone(rn.api_key_from({"api_key_env": "HARNESS_TEST_MISSING"}))
            self.assertIsNone(rn.api_key_from({}))
        finally:
            del os.environ["HARNESS_TEST_KEY"]


if __name__ == "__main__":
    unittest.main()
