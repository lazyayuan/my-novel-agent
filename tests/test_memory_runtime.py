"""记忆运行时工厂选择与 s_full commit 接线测试。"""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from my_novel_agent.file_memory import FileMemoryRuntime
from my_novel_agent.memory_runtime import create_memory_runtime
from my_novel_agent.openviking_memory import OpenVikingMemoryRuntime


class FactorySelectionTests(unittest.TestCase):
    def setUp(self):
        self.workdir = Path(tempfile.mkdtemp())

    def test_openviking_path_selects_openviking_runtime(self):
        runtime = create_memory_runtime(self.workdir, {"OPENVIKING_PATH": "/tmp/ov-store"})
        self.assertIsInstance(runtime, OpenVikingMemoryRuntime)
        self.assertEqual("/tmp/ov-store", runtime.path)

    def test_without_openviking_path_selects_file_runtime(self):
        runtime = create_memory_runtime(self.workdir, {})
        self.assertIsInstance(runtime, FileMemoryRuntime)
        self.assertTrue(runtime.is_configured())

    def test_blank_openviking_path_selects_file_runtime(self):
        runtime = create_memory_runtime(self.workdir, {"OPENVIKING_PATH": "   "})
        self.assertIsInstance(runtime, FileMemoryRuntime)


class _RecordingRuntime:
    """记录 commit 参数的 Protocol 替身。"""

    def __init__(self):
        self.commit_kwargs = None
        self.session_id = "sess-1"

    def commit(self, *, allow_disabled=True, messages=None, system=""):
        self.commit_kwargs = {
            "allow_disabled": allow_disabled,
            "messages": messages,
            "system": system,
        }
        return {"ok": True, "result": {"recorded": True}}


class CommitWiringTests(unittest.TestCase):
    def setUp(self):
        from my_novel_agent import s_full
        self.s_full = s_full

    def _call(self, runtime, **kwargs):
        patches = {
            "MEMORY_RUNTIME": runtime,
            "_LAST_LEAD_SYSTEM_PROMPT": kwargs.pop("_last_system", ""),
            "log_event": lambda *a, **k: None,
        }
        with mock.patch.dict(self.s_full.__dict__, patches):
            return self.s_full._request_openviking_commit("manual", allow_disabled=True, **kwargs)

    def test_commit_passes_messages_and_system_through(self):
        runtime = _RecordingRuntime()
        messages = [{"role": "user", "content": "记住这个偏好"}]

        result = self._call(runtime, messages=messages, system="lead system")

        self.assertTrue(result["ok"])
        self.assertEqual(
            {"allow_disabled": True, "messages": messages, "system": "lead system"},
            runtime.commit_kwargs,
        )

    def test_commit_falls_back_to_last_lead_system_prompt(self):
        runtime = _RecordingRuntime()

        self._call(runtime, messages=[{"role": "user", "content": "hi"}], _last_system="上一轮 system")

        self.assertEqual("上一轮 system", runtime.commit_kwargs["system"])


if __name__ == "__main__":
    unittest.main()
