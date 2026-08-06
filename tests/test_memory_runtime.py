"""记忆运行时工厂选择与 novel_agent commit 接线测试。"""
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

    def test_disabled_openviking_falls_back_to_file_runtime(self):
        runtime = create_memory_runtime(
            self.workdir, {"OPENVIKING_PATH": "/tmp/ov-store", "OPENVIKING_ENABLED": "0"}
        )
        self.assertIsInstance(runtime, FileMemoryRuntime)

    def test_enabled_openviking_still_selects_openviking(self):
        runtime = create_memory_runtime(
            self.workdir, {"OPENVIKING_PATH": "/tmp/ov-store", "OPENVIKING_ENABLED": "1"}
        )
        self.assertIsInstance(runtime, OpenVikingMemoryRuntime)


class _RecordingRuntime:
    """记录 commit 参数的 Protocol 替身。"""

    def __init__(self):
        self.commit_kwargs = None
        self.session_id = "sess-1"

    def commit(self, *, allow_disabled=True, messages=None, system="", tools=None):
        self.commit_kwargs = {
            "allow_disabled": allow_disabled,
            "messages": messages,
            "system": system,
            "tools": tools,
        }
        return {"ok": True, "result": {"recorded": True}}


class CommitWiringTests(unittest.TestCase):
    def setUp(self):
        from my_novel_agent import novel_agent
        self.novel_agent = novel_agent

    def _call(self, runtime, **kwargs):
        patches = {
            "MEMORY_RUNTIME": runtime,
            "_LAST_LEAD_SYSTEM_PROMPT": kwargs.pop("_last_system", ""),
            "log_event": lambda *a, **k: None,
        }
        with mock.patch.dict(self.novel_agent.__dict__, patches):
            return self.novel_agent._request_openviking_commit("manual", allow_disabled=True, **kwargs)

    def test_commit_passes_messages_and_system_through(self):
        runtime = _RecordingRuntime()
        messages = [{"role": "user", "content": "记住这个偏好"}]

        result = self._call(runtime, messages=messages, system="lead system")

        self.assertTrue(result["ok"])
        self.assertEqual(
            {"allow_disabled": True, "messages": messages, "system": "lead system", "tools": []},
            runtime.commit_kwargs,
        )

    def test_commit_falls_back_to_last_lead_system_prompt(self):
        runtime = _RecordingRuntime()

        self._call(runtime, messages=[{"role": "user", "content": "hi"}], _last_system="上一轮 system")

        self.assertEqual("上一轮 system", runtime.commit_kwargs["system"])


class ProtocolSurfaceTests(unittest.TestCase):
    """新增 Protocol 面：on_round_end / reset_cursor / note_compaction / commit(tools)。"""

    def setUp(self):
        self.workdir = Path(tempfile.mkdtemp())

    def test_openviking_new_surface_is_noop(self):
        ov = OpenVikingMemoryRuntime(path="")
        result = ov.on_round_end(messages=[{"role": "user", "content": "hi"}])
        self.assertFalse(result["ok"])
        # 不得抛异常
        ov.note_compaction()
        ov.reset_cursor([{"role": "user", "content": "hi"}])

    def test_openviking_commit_accepts_tools_kwarg(self):
        ov = OpenVikingMemoryRuntime(path="")
        result = ov.commit(
            messages=[{"role": "user", "content": "hi"}],
            system="s",
            tools=[{"name": "t"}],
        )
        self.assertEqual("not_ready", result.get("skipped"))

    def test_file_runtime_implements_new_surface(self):
        home = Path(tempfile.mkdtemp())
        runtime = FileMemoryRuntime(workdir=self.workdir, home=home)
        self.assertTrue(callable(runtime.on_round_end))
        self.assertTrue(callable(runtime.reset_cursor))
        self.assertTrue(callable(runtime.note_compaction))


class MemoryModelCallTests(unittest.TestCase):
    """_memory_model_call 的 tools 透传（提取同构 / 召回为空）。"""

    def setUp(self):
        from my_novel_agent import novel_agent
        self.novel_agent = novel_agent

    def _call(self, **kwargs):
        captured = {}

        def fake_stream(**stream_kwargs):
            captured.update(stream_kwargs)

            class _Resp:
                content = []

            return _Resp()

        patches = {
            "current_model_id": lambda: "claude-test",
            "stream_messages_create": fake_stream,
            "max_output_tokens_for_model": lambda _model: 128,
        }
        with mock.patch.dict(self.novel_agent.__dict__, patches):
            self.novel_agent._memory_model_call(**kwargs)
        return captured

    def test_extraction_tools_forwarded(self):
        tools = [{"name": "send_message", "input_schema": {}}]
        captured = self._call(system="s", messages=[{"role": "user", "content": "hi"}], tools=tools)
        self.assertEqual(tools, captured["tools"])
        self.assertEqual("memory", captured["agent"])

    def test_recall_tools_default_empty(self):
        captured = self._call(system="s", messages=[{"role": "user", "content": "hi"}])
        self.assertEqual([], captured["tools"])

    def test_returns_text_block_only_not_thinking(self):
        """返回只含 text block；thinking 中带花括号不得污染 JSON 解析。"""
        class _Block:
            def __init__(self, btype, text):
                self.type = btype
                self.text = text

        class _Resp:
            stop_reason = "end_turn"
            content = [
                _Block("thinking", '注意格式：{"selected_memories": ["x.md"]}'),
                _Block("text", '{"selected_memories": ["user_writing_style_preference.md"]}'),
            ]

            class usage:
                input_tokens = output_tokens = 1
                cache_creation_input_tokens = cache_read_input_tokens = 0

        patches = {
            "current_model_id": lambda: "claude-test",
            "stream_messages_create": lambda **kw: _Resp(),
            "max_output_tokens_for_model": lambda _model: 128,
            "TRACE": None,
        }
        with mock.patch.dict(self.novel_agent.__dict__, patches):
            out = self.novel_agent._memory_model_call(
                system="s", messages=[{"role": "user", "content": "hi"}]
            )
        self.assertEqual(out, '{"selected_memories": ["user_writing_style_preference.md"]}')


class MemoryTraceTests(unittest.TestCase):
    """记忆调用 trace：agent='memory' + purpose/触发元数据 + cache token。"""

    def setUp(self):
        from my_novel_agent import novel_agent
        self.novel_agent = novel_agent

    def _patch(self, trace):
        class _Resp:
            stop_reason = "end_turn"
            content = []

            class usage:
                input_tokens = 100
                output_tokens = 20
                cache_creation_input_tokens = 5
                cache_read_input_tokens = 90

        return {
            "current_model_id": lambda: "claude-test",
            "stream_messages_create": lambda **kw: _Resp(),
            "max_output_tokens_for_model": lambda _m: 128,
            "TRACE": trace,
        }

    def test_extraction_call_traced_with_metadata(self):
        class _Trace:
            enabled = True

            def __init__(self):
                self.requests = []
                self.responses = []

            def log_request(self, *, agent, request_id, payload):
                self.requests.append((agent, request_id, payload))

            def log_response(self, *, agent, request_id, response):
                self.responses.append((agent, request_id, response))

        trace = _Trace()
        meta = {"purpose": "extraction", "reason": "round", "window": 4, "trailing": False}
        with mock.patch.dict(self.novel_agent.__dict__, self._patch(trace)):
            self.novel_agent._memory_model_call(
                system="s", messages=[{"role": "user", "content": "hi"}],
                tools=[{"name": "t"}], trace_meta=meta,
            )

        self.assertEqual(1, len(trace.requests))
        agent, request_id, payload = trace.requests[0]
        self.assertEqual("memory", agent)
        self.assertEqual("claude-test", payload["model"])
        self.assertEqual("extraction", payload["metadata"]["purpose"])
        self.assertEqual("round", payload["metadata"]["reason"])
        self.assertEqual(4, payload["metadata"]["window"])
        self.assertFalse(payload["metadata"]["trailing"])
        self.assertEqual([{"name": "t"}], payload["tools"])

        self.assertEqual(1, len(trace.responses))
        resp_agent, resp_id, response = trace.responses[0]
        self.assertEqual("memory", resp_agent)
        self.assertEqual(request_id, resp_id)
        self.assertEqual(90, response["usage"]["cache_read_input_tokens"])
        self.assertEqual(5, response["usage"]["cache_creation_input_tokens"])

    def test_recall_call_traced_with_purpose(self):
        class _Trace:
            enabled = True

            def __init__(self):
                self.requests = []

            def log_request(self, *, agent, request_id, payload):
                self.requests.append(payload)

            def log_response(self, *, agent, request_id, response):
                pass

        trace = _Trace()
        with mock.patch.dict(self.novel_agent.__dict__, self._patch(trace)):
            self.novel_agent._memory_model_call(
                system="s", messages=[{"role": "user", "content": "hi"}],
                trace_meta={"purpose": "recall"},
            )
        self.assertEqual("recall", trace.requests[0]["metadata"]["purpose"])

    def test_trace_disabled_logs_nothing(self):
        class _Trace:
            enabled = False

            def log_request(self, **kw):
                raise AssertionError("不应记录")

            def log_response(self, **kw):
                raise AssertionError("不应记录")

        with mock.patch.dict(self.novel_agent.__dict__, self._patch(_Trace())):
            result = self.novel_agent._memory_model_call(
                system="s", messages=[{"role": "user", "content": "hi"}],
            )
        self.assertEqual("", result)


if __name__ == "__main__":
    unittest.main()
