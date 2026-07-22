import json
import os
import tempfile
import threading
import unittest
import re
from pathlib import Path
from typing import Optional

from my_novel_agent.runtime_logging import RuntimeLogger


def _parse_jsonl_blocks(log_path: Path) -> list[dict]:
    """解析多行格式的 JSONL 日志文件，按空行分割 JSON 块。"""
    raw_text = log_path.read_text(encoding="utf-8")
    blocks = []
    current_block = []
    for line in raw_text.splitlines():
        if not line.strip() and current_block:
            blocks.append(json.loads("\n".join(current_block)))
            current_block = []
        elif line.strip():
            current_block.append(line)
    if current_block:
        blocks.append(json.loads("\n".join(current_block)))
    return blocks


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
        entries = _parse_jsonl_blocks(logger.log_path)
        self.assertEqual(2, len(entries))
        first = entries[0]
        second = entries[1]
        self.assertEqual("user_input", first["event"])
        self.assertEqual("model_response", second["event"])
        self.assertGreater(second["seq"], first["seq"])

    def test_session_id_and_log_path_use_session_oriented_layout(self):
        logger = RuntimeLogger(self.root, enabled=True, max_chars=200)

        self.assertRegex(logger.session_id, r"^\d{12}-[0-9a-f]{4}$")
        self.assertIsNotNone(logger.log_path)
        self.assertEqual(f"session_{logger.session_id}.jsonl", logger.log_path.name)
        self.assertEqual(logger.session_id[:8], logger.log_path.parent.name)

    def test_current_session_pointer_is_written(self):
        logger = RuntimeLogger(self.root, enabled=True, max_chars=200)

        current_path = self.root / ".logs" / "current.json"
        self.assertTrue(current_path.exists())
        payload = json.loads(current_path.read_text(encoding="utf-8"))
        self.assertEqual(1, payload["version"])
        self.assertEqual(logger.session_id, payload["session_id"])
        self.assertEqual(logger.session_id, payload["openviking_session_id"])
        self.assertEqual(
            str(Path(".logs") / logger.session_id[:8] / f"session_{logger.session_id}.jsonl"),
            payload["log_file"],
        )
        self.assertRegex(payload["created_at"], r"^\d{4}-\d{2}-\d{2}T")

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

    def test_concurrent_writes_are_parseable(self):
        logger = RuntimeLogger(self.root, enabled=True, max_chars=200)

        def writer(idx: int):
            for j in range(10):
                logger.log(
                    "tool_end",
                    "team",
                    {"agent_name": f"writer-{idx}", "agent_kind": "teammate", "iteration": j},
                )

        threads = [threading.Thread(target=writer, args=(i,)) for i in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        self.assertTrue(logger.log_path and logger.log_path.exists())
        entries = _parse_jsonl_blocks(logger.log_path)
        self.assertEqual(40, len(entries))
        seq_values = [entry["seq"] for entry in entries]
        self.assertEqual(list(range(1, 41)), sorted(seq_values))

    def test_non_lead_payload_sanitize_and_truncate(self):
        logger = RuntimeLogger(self.root, enabled=False, max_chars=32)
        payload = {
            "agent_name": "writer_agent",
            "agent_kind": "teammate",
            "tool_input": {"authHeader": "Bearer demo", "safe": "ok"},
            "tool_output": "x" * 200,
            "messages": [{"role": "user", "content": "y" * 120}],
        }

        cleaned = logger.sanitize(payload)

        self.assertEqual("writer_agent", cleaned["agent_name"])
        self.assertEqual("teammate", cleaned["agent_kind"])
        self.assertEqual("[REDACTED]", cleaned["tool_input"]["authHeader"])
        self.assertEqual("ok", cleaned["tool_input"]["safe"])
        self.assertIn("[truncated", cleaned["tool_output"])
        self.assertIn("[truncated", cleaned["messages"][0]["content"])

    @staticmethod
    def _restore_env(key: str, value: Optional[str]):
        if value is None:
            os.environ.pop(key, None)
            return
        os.environ[key] = value


if __name__ == "__main__":
    unittest.main()
