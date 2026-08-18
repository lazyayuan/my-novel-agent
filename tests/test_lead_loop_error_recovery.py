"""lead agent_loop 迁移到 AgentLoop 后的工具错误与中断恢复回归测试。

harness：直接 import my_novel_agent.novel_agent，用 mock.patch.dict 替换
stream_messages_create 等模块级依赖；fake 响应为骨架契约形态
（属性对象 + dict 化 content 块 + dict 化 usage）。
"""
import copy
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
    """记录调用参数、按序返回预设响应的 stream_messages_create 替身。

    响应耗尽后再次调用直接失败，便于抓住"多请求了一轮"的回归。
    """

    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = []

    def __call__(self, *, model, system, messages, tools, max_tokens,
                 print_stream=True, agent="", protected_prefix_messages=0):
        if len(self.calls) >= len(self._responses):
            raise AssertionError("stream_messages_create 调用次数超出预设响应数")
        self.calls.append({
            "model": model,
            "system": system,
            "messages": copy.deepcopy(messages),
            "tools": tools,
            "max_tokens": max_tokens,
        })
        return self._responses[len(self.calls) - 1]


class LeadLoopToolErrorRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.progress_calls = []
        self.emit_token_summary_calls = []
        self.end_scope_calls = []
        self.safe_prints = []
        self.model_id = "test-model"
        self.tool_handlers = {}
        self.stream = _FakeStream([_FakeResponse()])

    def _base_patches(self):
        def _log_event(event, component, payload):
            self.events.append((event, component, payload))

        return {
            "stream_messages_create": self.stream,
            "PROMPTS": types.SimpleNamespace(build=lambda *a, **k: "lead system prompt"),
            "TEAM": types.SimpleNamespace(config={"team_name": "default"}),
            "BG": types.SimpleNamespace(drain=lambda: []),
            "BUS": types.SimpleNamespace(read_inbox=lambda name: [], set_reply_target=lambda *a: None),
            "TODO": types.SimpleNamespace(
                update=lambda todos, agent_name="": "ok",
                has_open_items=lambda agent_name="": False,
            ),
            "HOOKS": types.SimpleNamespace(run_hooks=lambda kind, ctx: {"blocked": False, "messages": []}),
            "PROGRESS": None,
            "TRACE": None,
            "TOOLS": [],
            "TOOL_HANDLERS": dict(self.tool_handlers),
            "MCP_RUNTIME": None,
            "MEMORY_RUNTIME": None,
            "log_event": _log_event,
            "emit_progress": lambda *a, **k: self.progress_calls.append((a, k)),
            "plan_context_compaction": lambda **kw: (
                types.SimpleNamespace(tier=0, projected_ratio=0.1, estimated_input_tokens=1000, context_window=100000),
                {"input_estimate": 1000},
            ),
            "rule_compact_messages": lambda messages, **kw: types.SimpleNamespace(
                messages=list(messages), changed=False, tier=0, stats={}, error=None,
            ),
            "auto_compact": lambda messages: list(messages),
            "observe_context_estimate": lambda *a, **k: {"input_estimate": 1000, "payload_units": 1},
            "observe_context_actual": lambda *a, **k: None,
            "begin_usage_scope": lambda agent: {"agent": agent},
            "end_usage_scope": lambda scope: self.end_scope_calls.append(scope),
            "emit_token_summary": lambda *a, **k: self.emit_token_summary_calls.append((a, k)),
            "snapshot_usage": lambda resp: dict(getattr(resp, "usage", None) or {}),
            "current_model_id": lambda: self.model_id,
            "max_output_tokens_for_model": lambda model: 16000,
            "context_window_for_model": lambda model: 100000,
            "summarize_log_value": lambda value: {"preview": str(value)[:50]},
            "tool_output_log_fields": lambda name, output, status: {"output": str(output)[:100]},
            "_tool_progress_snapshot": lambda name, output, status: (
                f"{name} done", str(output)[:120], status != "ok", str(output),
            ),
            "_resolve_stream_enabled": lambda agent: False,
            "lead_tools": lambda: [],
            "_get_novel_context": lambda: "ctx",
            "ACTIVE_GRAPH_PROJECT_ID": "test-project",
            "safe_print_text": lambda text: self.safe_prints.append(text),
            "_render_todo_progress": lambda out: str(out),
            # 直通而非真实线程超时：真实实现在线程里跑工具，handler 抛的
            # KeyboardInterrupt 无法传播回主线程，中断语义测不到。
            "run_with_timeout": lambda fn, **kw: fn(**kw),
        }

    def _run(self, messages=None, turn_query=""):
        msgs = messages if messages is not None else [{"role": "user", "content": "hello"}]
        with mock.patch.dict(novel_agent.__dict__, self._base_patches()):
            novel_agent.agent_loop(msgs, turn_query)
        return msgs

    def _events(self, name):
        return [p for (e, _c, p) in self.events if e == name]

    def test_tool_error_is_returned_to_model_and_loop_continues(self):
        """工具异常 → "Error: boom" + is_error 回给模型，循环继续到 end_turn。"""
        self.stream = _FakeStream([
            _FakeResponse("tool_use", [_tool_use("bash", {"command": "bad"}, "tool-1")]),
            _FakeResponse("end_turn", [{"type": "text", "text": "完成"}]),
        ])
        self.tool_handlers["bash"] = lambda **_kw: (_ for _ in ()).throw(RuntimeError("boom"))

        messages = self._run()

        self.assertEqual(2, len(self.stream.calls))
        last_user = self.stream.calls[1]["messages"][-1]
        self.assertEqual("user", last_user["role"])
        tool_results = [b for b in last_user["content"] if b.get("type") == "tool_result"]
        self.assertEqual(1, len(tool_results))
        self.assertEqual("tool-1", tool_results[0]["tool_use_id"])
        self.assertIn("Error: boom", tool_results[0]["content"])
        self.assertTrue(tool_results[0].get("is_error"))
        # 循环没有中断：assistant 文本已落盘，turn_complete 记录 end_turn
        self.assertEqual("assistant", messages[-1]["role"])
        complete = self._events("turn_complete")
        self.assertEqual(1, len(complete))
        self.assertEqual("end_turn", complete[0]["stop_reason"])

    def test_loop_stops_after_sixth_cumulative_tool_error(self):
        """累计第 6 次工具异常 → turn 结束（闭包错误计数累计不重置）。"""
        self.stream = _FakeStream([
            _FakeResponse("tool_use", [_tool_use("bash", {"command": f"bad-{i}"}, f"tool-{i}")])
            for i in range(1, 7)
        ])
        self.tool_handlers["bash"] = lambda **_kw: (_ for _ in ()).throw(RuntimeError("boom"))

        self._run()

        self.assertEqual(6, len(self.stream.calls))
        complete = self._events("turn_complete")
        self.assertTrue(complete)
        self.assertEqual("tool_error_limit_exceeded", complete[-1]["stop_reason"])
        self.assertEqual(6, complete[-1]["tool_error_count"])
        self.assertEqual(5, complete[-1]["max_tool_errors"])

    def test_loop_uses_current_model_id_when_available(self):
        """stream 调用的 model 参数取自 current_model_id()（每轮动态解析）。"""
        def run_once():
            self.stream = _FakeStream([_FakeResponse("end_turn", [{"type": "text", "text": "完成"}])])
            self._run()
            return self.stream.calls[0]["model"]

        self.model_id = "model-a"
        self.assertEqual("model-a", run_once())
        self.model_id = "model-b"
        self.assertEqual("model-b", run_once())

    def test_loop_emits_token_summary_once_at_turn_end(self):
        """turn 结束 → emit_token_summary（agent "lead"）与 end_usage_scope 各一次。"""
        self.stream = _FakeStream([_FakeResponse("end_turn", [{"type": "text", "text": "完成"}])])

        self._run()

        self.assertEqual(1, len(self.emit_token_summary_calls))
        args, kwargs = self.emit_token_summary_calls[0]
        self.assertEqual("lead", args[0])
        self.assertEqual({"agent": "lead"}, kwargs.get("scope"))
        self.assertEqual(1, len(self.end_scope_calls))

    def test_stream_none_interrupts_without_assistant_append(self):
        """stream 返回 None → turn_interrupted，不追加 assistant；finally 仍关账。"""
        self.stream = _FakeStream([None])

        messages = self._run()

        self.assertEqual([{"role": "user", "content": "hello"}], messages)
        self.assertEqual(1, len(self._events("turn_interrupted")))
        # 旧用例（中断关账）移植：中断路径同样走 finally 的 close_usage_scope
        self.assertEqual(1, len(self.emit_token_summary_calls))
        self.assertEqual(1, len(self.end_scope_calls))

    def test_dispatch_interrupt_preserves_partial_tool_results(self):
        """工具分发期间中断 → 已完成工具的部分结果保留进 messages。"""
        self.stream = _FakeStream([
            _FakeResponse("tool_use", [
                _tool_use("bash", {"command": "ok"}, "tool-1"),
                _tool_use("bash", {"command": "ok"}, "tool-2"),
            ]),
        ])
        tool_call_count = {"n": 0}

        def bash_handler(**_kw):
            tool_call_count["n"] += 1
            if tool_call_count["n"] == 1:
                return "first tool done"
            raise KeyboardInterrupt

        self.tool_handlers["bash"] = bash_handler

        messages = self._run()

        # user + assistant(两个 tool_use 块) + 部分结果 user
        self.assertEqual(3, len(messages))
        self.assertEqual("assistant", messages[1]["role"])
        last_user = messages[-1]
        self.assertEqual("user", last_user["role"])
        tool_results = [b for b in last_user["content"] if b.get("type") == "tool_result"]
        self.assertEqual(1, len(tool_results))
        self.assertEqual("tool-1", tool_results[0]["tool_use_id"])
        self.assertIn("first tool done", tool_results[0]["content"])
        self.assertEqual(1, len(self._events("turn_interrupted")))

    def test_interrupt_between_rounds_does_not_duplicate_tool_results(self):
        """两轮之间中断（修复验证）：上轮已落盘的 tool_result 不再重复追加。

        第一轮正常完成工具轮（tool_result 已由轮末回调落盘）；第二轮
        stream 抛 KeyboardInterrupt。legacy 实现中 _interrupt_results 仍指向
        上轮结果会重复追加一份，新实现按 phase 判断跳过。
        """
        first = _FakeResponse("tool_use", [_tool_use("bash", {"command": "ok"}, "tool-1")])
        calls = []

        def stream(*, model, system, messages, tools, max_tokens, print_stream=True,
                   agent="", protected_prefix_messages=0):
            calls.append({"model": model, "messages": copy.deepcopy(messages)})
            if len(calls) == 1:
                return first
            raise KeyboardInterrupt

        self.stream = stream
        self.tool_handlers["bash"] = lambda **_kw: "ok output"

        messages = self._run()

        tool_result_users = [
            m for m in messages
            if m.get("role") == "user"
            and isinstance(m.get("content"), list)
            and any(isinstance(b, dict) and b.get("type") == "tool_result" for b in m["content"])
        ]
        self.assertEqual(1, len(tool_result_users))
        self.assertEqual(3, len(messages))  # user + assistant + tool_result user（无重复）
        self.assertEqual(1, len(self._events("turn_interrupted")))


if __name__ == "__main__":
    unittest.main()
