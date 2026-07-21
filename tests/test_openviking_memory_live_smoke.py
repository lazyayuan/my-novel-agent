from __future__ import annotations

import importlib.util
import os
import tempfile
import time
import unittest
from pathlib import Path
from typing import Optional
from unittest import mock

from my_novel_agent.openviking_memory import OpenVikingMemoryRuntime


LIVE_SMOKE_ENV = "RUN_LIVE_SMOKE"


def _live_smoke_enabled() -> bool:
    return os.getenv(LIVE_SMOKE_ENV) == "1"


def _openviking_package_ready() -> bool:
    return importlib.util.find_spec("openviking") is not None


def _openviking_config_path() -> Optional[Path]:
    configured = str(os.getenv("OPENVIKING_CONFIG_FILE") or "").strip()
    if configured:
        candidate = Path(configured).expanduser()
        return candidate if candidate.exists() else None
    default_path = Path.home() / ".openviking" / "ov.conf"
    return default_path if default_path.exists() else None


def _openviking_live_ready() -> bool:
    return _live_smoke_enabled() and _openviking_package_ready() and _openviking_config_path() is not None


def _sum_counts(payload) -> int:
    if not isinstance(payload, dict):
        return 0
    total = 0
    for value in payload.values():
        try:
            total += int(value)
        except (TypeError, ValueError):
            continue
    return total


@unittest.skipUnless(
    _openviking_live_ready(),
    "Set RUN_LIVE_SMOKE=1 and ensure the openviking package plus a valid OpenViking config file are available to run this live smoke test.",
)
class OpenVikingMemoryLiveSmokeTests(unittest.TestCase):
    def test_embedded_session_memory_roundtrip(self):
        session_id = f"openviking-live-smoke-{int(time.time())}-{os.getpid()}"
        memory_token = f"nebula-sparrow-{session_id}"
        query = f"{memory_token} 对应的用户偏好是什么？请回忆回复语言和写作节奏。"

        with tempfile.TemporaryDirectory(prefix="openviking-live-smoke-") as data_dir:
            with mock.patch.dict(
                os.environ,
                {
                    "OPENVIKING_PATH": data_dir,
                    "OPENVIKING_ENABLED": "1",
                },
                clear=False,
            ):
                runtime = OpenVikingMemoryRuntime.from_env()

                start = runtime.start_session(session_id)
                self.assertTrue(start["ok"], start)
                self.assertTrue(runtime.ready, runtime.status_snapshot())
                self.assertEqual(Path(data_dir), Path(runtime.path))

                user_sync = runtime.sync_message(
                    "user",
                    (
                        f"请记住这次 live smoke 的唯一口令 {memory_token}。"
                        "我偏好中文回复，也偏好慢热悬疑风格。"
                    ),
                )
                assistant_sync = runtime.sync_message(
                    "assistant",
                    (
                        f"已记录口令 {memory_token}。"
                        "后续我会优先使用中文，并保持慢热悬疑的叙事节奏。"
                    ),
                )
                self.assertTrue(user_sync["ok"], user_sync)
                self.assertTrue(assistant_sync["ok"], assistant_sync)

                commit = runtime.commit()
                self.assertTrue(commit["ok"], commit)
                task_id = str((commit.get("result") or {}).get("task_id") or "").strip()
                self.assertTrue(task_id, commit)

                deadline = time.time() + 300
                task = None
                while time.time() < deadline:
                    polled = runtime.refresh_commit_status()
                    if not polled.get("ok"):
                        if polled.get("skipped") == "task_not_found":
                            time.sleep(2)
                            continue
                        self.fail(f"openviking task poll failed: {polled}")
                    task = polled["result"]
                    status = str(task.get("status") or "").lower()
                    if status == "completed":
                        break
                    if status == "failed":
                        self.fail(f"openviking task failed: {task}")
                    time.sleep(2)
                else:
                    self.fail(f"openviking commit did not finish before timeout: {task}")

                extracted_total = _sum_counts(((task or {}).get("result") or {}).get("memories_extracted"))
                self.assertGreater(
                    extracted_total,
                    0,
                    f"expected at least one extracted memory, got task={task}",
                )

                search = runtime.prepare_turn(query)
                self.assertTrue(search["ok"], search)
                self.assertIn("<openviking_memory>", search["memory_block"], search["memory_block"])
                self.assertTrue(search["used_contexts"], search)
                self.assertGreater(runtime.last_search.get("memory_count", 0), 0, runtime.last_search)

                used = runtime.record_used(search["used_contexts"])
                self.assertTrue(used["ok"], used)


if __name__ == "__main__":
    unittest.main()
