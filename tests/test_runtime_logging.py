import json
import os
import tempfile
import unittest
from pathlib import Path
from typing import Optional

from runtime_logging import RuntimeLogger


class RuntimeLoggingTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)

    def test_jsonl_is_written_and_parseable(self):
        logger = RuntimeLogger(self.root, enabled=True, max_chars=200)
        logger.log("user_input", "repl", {"query": "hello"})
        logger.log("model_response", "lead_loop", {"stop_reason": "end_turn"})

        self.assertTrue(logger.log_path and logger.log_path.exists())
        lines = logger.log_path.read_text(encoding="utf-8").splitlines()
        self.assertEqual(2, len(lines))
        first = json.loads(lines[0])
        second = json.loads(lines[1])
        self.assertEqual("user_input", first["event"])
        self.assertEqual("model_response", second["event"])
        self.assertGreater(second["seq"], first["seq"])

    def test_from_env_enablement_and_disablement(self):
        old = os.environ.get("NOVEL_AGENT_LOG")
        self.addCleanup(self._restore_env, "NOVEL_AGENT_LOG", old)

        os.environ.pop("NOVEL_AGENT_LOG", None)
        enabled_logger = RuntimeLogger.from_env(self.root)
        self.assertTrue(enabled_logger.enabled)

        os.environ["NOVEL_AGENT_LOG"] = "off"
        disabled_logger = RuntimeLogger.from_env(self.root)
        self.assertFalse(disabled_logger.enabled)

    def test_recursive_redaction(self):
        logger = RuntimeLogger(self.root, enabled=False, max_chars=200)
        payload = {
            "token": "abc",
            "nested": {
                "api_key": "key-1",
                "authHeader": "Bearer x",
                "safe": "ok",
            },
            "items": [{"password_hint": "p"}, {"content": "ok"}],
        }

        cleaned = logger.sanitize(payload)

        self.assertEqual("[REDACTED]", cleaned["token"])
        self.assertEqual("[REDACTED]", cleaned["nested"]["api_key"])
        self.assertEqual("[REDACTED]", cleaned["nested"]["authHeader"])
        self.assertEqual("ok", cleaned["nested"]["safe"])
        self.assertEqual("[REDACTED]", cleaned["items"][0]["password_hint"])
        self.assertEqual("ok", cleaned["items"][1]["content"])

    def test_long_string_truncation(self):
        logger = RuntimeLogger(self.root, enabled=False, max_chars=16)
        cleaned = logger.sanitize({"text": "x" * 64})
        self.assertIn("[truncated", cleaned["text"])
        self.assertLess(len(cleaned["text"]), 120)

    def test_logging_failure_does_not_raise(self):
        logger = RuntimeLogger(self.root, enabled=True, max_chars=200)
        logger.log_path = self.root / "missing-parent" / "session.jsonl"

        logger.log("event_one", "repl", {"x": 1})
        logger.log("event_two", "repl", {"x": 2})

        self.assertTrue(logger._warned)

    @staticmethod
    def _restore_env(key: str, value: Optional[str]):
        if value is None:
            os.environ.pop(key, None)
            return
        os.environ[key] = value


if __name__ == "__main__":
    unittest.main()
