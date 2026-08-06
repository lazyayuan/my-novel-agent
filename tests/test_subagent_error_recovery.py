"""run_subagent 迁移到 AgentLoop 后的行为回归测试。

harness：直接 import my_novel_agent.novel_agent，用 mock.patch.dict 替换
stream_messages_create 等模块级依赖；fake 响应为骨架契约形态
（属性对象 + dict 化 content 块 + dict 化 usage）。
"""
import types
import unittest
from unittest import mock

from my_novel_agent import novel_agent


class _FakeResponse:
    """骨架契约响应：属性访问 + dict 块 + dict usage。"""

    def __init__(self, stop_reason="end_turn", content=None, usage=None):
        self.stop_reason = stop_reason
        self.content = content if content is not None else [{"type": "text", "text": "done"}]
        self.usage = usage or {"input_tokens": 10, "output_tokens": 5}


def _tool_use(name="bash", tool_input=None, tool_id="tool-1"):
    return {"type": "tool_use", "id": tool_id, "name": name, "input": tool_input or {}}


class _FakeStream:
    """记录调用参数、按序返回预设响应的 stream_messages_create 替身。"""

    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = []

    def __call__(self, *, model, system, messages, tools, max_tokens,
                 print_stream=True, agent=""):
        self.calls.append({
            "model": model,
            "system": system,
            "messages": [dict(m) for m in messages],
            "tools": tools,
            "max_tokens": max_tokens,
        })
        idx = min(len(self.calls) - 1, len(self._responses) - 1)
        return self._responses[idx]


class RunSubagentAgentLoopTests(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.stream = _FakeStream([_FakeResponse()])
        self.emit_token_summary_calls = []
        self.estimate = {"input_estimate": 10, "payload_units": 1}
        self.budget = None

        def _log_event(event, component, payload):
            self.events.append((event, component, payload))

        self.patches = {
            "stream_messages_create": self.stream,
            "PROMPTS": types.SimpleNamespace(build=lambda *a, **k: "subagent system prompt"),
            "TEAM": types.SimpleNamespace(config={"team_name": "default"}),
            "MCP_RUNTIME": None,
            "TRACE": None,
            "TOOLS": [],
            "log_event": _log_event,
            "is_fixed_teammate": lambda name: name == "writer_agent",
            "fixed_teammate_tool_names": lambda name: ["read_file", "write_file", "edit_file", "ask_user"],
            "build_agent_log_context": lambda *a, **k: {"agent_name": "subagent-explore"},
            "max_output_tokens_for_model": lambda model: 16000,
            "context_window_for_model": lambda model: 100000,
            "current_model_id": lambda: "test-model",
            "subagent_token_budget_for_profile": lambda role: self.budget,
            "observe_context_estimate": lambda *a, **k: dict(self.estimate),
            "observe_context_actual": lambda *a, **k: None,
            "begin_usage_scope": lambda agent: {"agent": agent},
            "end_usage_scope": lambda scope: None,
            "emit_token_summary": lambda *a, **k: self.emit_token_summary_calls.append(a),
            "snapshot_usage": lambda resp: dict(getattr(resp, "usage", None) or {}),
            "summarize_log_value": lambda value: {"preview": str(value)[:50]},
            "tool_output_log_fields": lambda name, output, status: {"output": str(output)[:100]},
            "_resolve_stream_enabled": lambda agent: False,
            "run_bash": lambda command: "bash output",
            "run_read": lambda path, limit=None, start_line=None: "file content",
            "run_write": lambda path, content: "written",
            "run_edit": lambda path, old_string, new_string, replace_all=False: "edited",
            "run_graph_read_cypher": lambda cypher, params=None, limit=None: "graph rows",
            "run_ask_user": lambda question, context=None, options=None, caller_name="": "user answer",
        }

    def _run(self, prompt="请执行任务", agent_type="Explore", caller_name=""):
        with mock.patch.dict(novel_agent.__dict__, self.patches):
            return novel_agent.run_subagent(prompt, agent_type=agent_type, caller_name=caller_name)

    def _events(self, name):
        return [(e, c, p) for (e, c, p) in self.events if e == name]

    def test_tool_error_is_returned_to_model_and_loop_continues(self):
        """工具异常 → 错误内容 + is_error 回给模型，循环继续到 end_turn。"""
        self.stream = _FakeStream([
            _FakeResponse("tool_use", [_tool_use("bash", {"command": "bad command"})]),
            _FakeResponse("end_turn", [{"type": "text", "text": "修复后完成"}]),
        ])
        self.patches["stream_messages_create"] = self.stream
        self.patches["run_bash"] = lambda command: (_ for _ in ()).throw(RuntimeError("boom"))

        result = self._run()

        self.assertEqual("修复后完成", result)
        self.assertEqual(2, len(self.stream.calls))
        second_messages = self.stream.calls[1]["messages"]
        tool_result_msg = second_messages[-1]
        self.assertEqual("user", tool_result_msg["role"])
        tool_results = [b for b in tool_result_msg["content"] if b.get("type") == "tool_result"]
        self.assertEqual(1, len(tool_results))
        self.assertIn("工具 bash 调用失败", tool_results[0]["content"])
        self.assertTrue(tool_results[0].get("is_error"))
        shutdown = self._events("agent_shutdown")
        self.assertEqual(1, len(shutdown))
        self.assertEqual("completed", shutdown[0][2]["reason"])

    def test_subagent_raises_after_more_than_five_tool_errors(self):
        """累计第 6 次工具异常 → RuntimeError 向上抛出。"""
        self.stream = _FakeStream([
            _FakeResponse("tool_use", [_tool_use("bash", {"command": "x"}, tool_id=f"t{i}")])
            for i in range(10)
        ])
        self.patches["stream_messages_create"] = self.stream
        self.patches["run_bash"] = lambda command: (_ for _ in ()).throw(RuntimeError("boom"))

        with self.assertRaises(RuntimeError):
            self._run()

        self.assertEqual(6, len(self.stream.calls))
        shutdown = self._events("agent_shutdown")
        self.assertEqual("error", shutdown[0][2]["reason"])
        self.assertEqual(1, len(self._events("agent_loop_error")))

    def test_subagent_uses_current_model_id_when_available(self):
        self.patches["current_model_id"] = lambda: "custom-model"
        self._run()
        self.assertEqual("custom-model", self.stream.calls[0]["model"])

    def test_subagent_emits_token_summary_at_end(self):
        self._run()
        self.assertEqual(1, len(self.emit_token_summary_calls))
        self.assertEqual("subagent-explore", self.emit_token_summary_calls[0][0])

    def test_subagent_stops_before_request_when_budget_would_be_exceeded(self):
        """软预算闸：投影超限 → 不发请求，返回预算消息。"""
        self.budget = 1000
        self.estimate = {"input_estimate": 500, "payload_units": 1}
        self.stream = _FakeStream([_FakeResponse()])
        self.patches["stream_messages_create"] = self.stream

        result = self._run()

        self.assertEqual(0, len(self.stream.calls))
        self.assertIn("budget exceeded", result)
        self.assertIn("Request blocked before model call", result)
        exceeded = self._events("subagent_budget_exceeded")
        self.assertEqual(1, len(exceeded))
        self.assertTrue(exceeded[0][2]["request_skipped"])
        shutdown = self._events("agent_shutdown")
        self.assertEqual("budget_exceeded", shutdown[0][2]["reason"])

    def test_subagent_hard_budget_gate_stops_after_usage_exhausts_budget(self):
        """硬预算闸：上轮用量耗尽预算 → 第二轮请求前终止。"""
        self.budget = 100
        self.estimate = {"input_estimate": 10, "payload_units": 1}
        self.patches["max_output_tokens_for_model"] = lambda model: 50
        self.stream = _FakeStream([
            _FakeResponse("tool_use", [_tool_use("bash", {"command": "ok"})]),
        ])
        self.patches["stream_messages_create"] = self.stream
        # usage input 100 + output 50 → used=150 > 100 → 第二轮硬闸
        first = _FakeResponse("tool_use", [_tool_use("bash", {"command": "ok"})],
                              usage={"input_tokens": 100, "output_tokens": 50})
        self.stream = _FakeStream([first])
        self.patches["stream_messages_create"] = self.stream

        result = self._run()

        self.assertEqual(1, len(self.stream.calls))
        self.assertIn("Stopped before another model request", result)
        shutdown = self._events("agent_shutdown")
        self.assertEqual("budget_exhausted", shutdown[0][2]["reason"])
        self.assertEqual(150, shutdown[0][2]["budget_used"])

    def test_subagent_clamps_max_tokens_to_remaining_budget(self):
        self.budget = 10000
        # input_estimate=0 时投影恰等于 request_max，软闸放行、max_tokens 被钳到剩余预算
        self.estimate = {"input_estimate": 0, "payload_units": 1}
        self._run()
        self.assertEqual(10000, self.stream.calls[0]["max_tokens"])

    def test_fixed_teammate_delegated_write_uses_member_write_gate(self):
        """general-purpose + fixed caller → write_file 走成员写闸门。"""
        gate_calls = []

        def _gate(member, path, content):
            gate_calls.append((member, path, content))
            return "gated-write"

        def _run_write_fail(path, content):
            raise AssertionError("直写路径不应被调用")

        self.stream = _FakeStream([
            _FakeResponse("tool_use", [_tool_use("write_file", {"path": "a.md", "content": "x"})]),
            _FakeResponse("end_turn", [{"type": "text", "text": "写入完成"}]),
        ])
        self.patches["stream_messages_create"] = self.stream
        self.patches["run_write"] = _run_write_fail
        self.patches["TEAM"] = types.SimpleNamespace(
            config={"team_name": "default"},
            _write_file_for_member=_gate,
        )

        result = self._run(agent_type="general-purpose", caller_name="writer_agent")

        self.assertEqual("写入完成", result)
        self.assertEqual([("writer_agent", "a.md", "x")], gate_calls)


if __name__ == "__main__":
    unittest.main()
