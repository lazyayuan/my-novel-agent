"""TeammateManager._loop work 段迁移到 AgentLoop.run() 后的上下文压缩回归测试。

harness：直接 import my_novel_agent.novel_agent，用 mock.patch.dict 替换
模块级依赖；以 object.__new__ 构造真实 TeammateManager 实例，
monkeypatch 实例依赖；直接同步调用 tm._loop。fixed teammate 的 idle
phase 不会超时退出，通过 inbox 的 shutdown_request 收尾。
fake 响应为骨架契约形态（属性对象 + dict 化 content 块 + dict 化 usage）。
"""
import threading
import types
import unittest
from unittest import mock

from my_novel_agent import novel_agent


class _FakeResponse:
    """骨架契约响应：属性访问 + dict 块 + dict usage。"""

    def __init__(self, stop_reason="end_turn", content=None, usage=None):
        self.stop_reason = stop_reason
        self.content = content if content is not None else [{"type": "text", "text": "完成"}]
        self.usage = usage or {"input_tokens": 10, "output_tokens": 5}


class _FakeStream:
    """记录调用参数、按序返回预设响应的 stream_messages_create 替身。"""

    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = []

    def __call__(self, *, model, system, messages, tools, max_tokens,
                 print_stream=True, agent="", protected_prefix_messages=0):
        self.calls.append({
            "model": model,
            "system": system,
            "messages": [dict(m) for m in messages],
            "tools": tools,
            "max_tokens": max_tokens,
            "protected_prefix_messages": protected_prefix_messages,
        })
        idx = min(len(self.calls) - 1, len(self._responses) - 1)
        return self._responses[idx]


class _FakeBus:
    """MessageBus 替身：read_inbox 按次返回预设序列（耗尽后空列表），send 捕获。"""

    def __init__(self, inbox_sequences):
        self._inbox_sequences = list(inbox_sequences)
        self.sent = []
        self._wake_events = {}

    def read_inbox(self, name):
        if self._inbox_sequences:
            return self._inbox_sequences.pop(0)
        return []

    def get_wake_event(self, name):
        return self._wake_events.setdefault(name, threading.Event())

    def send(self, sender, to, content, msg_type="message", extra=None, msg_id=None):
        self.sent.append({"from": sender, "to": to, "content": content, "type": msg_type})
        return f"Sent {msg_type} to {to}"

    def set_reply_target(self, *args, **kwargs):
        pass

    def add_pending_incoming(self, *args, **kwargs):
        pass

    def mark_replied_from_send(self, *args, **kwargs):
        pass


def _make_teammate(bus, dispatch):
    """构造真实 TeammateManager 实例（跳过 __init__）并注入测试依赖。"""
    tm = object.__new__(novel_agent.TeammateManager)
    tm.config = {"team_name": "default", "members": []}
    tm.bus = bus
    tm.task_mgr = None
    tm.threads = {}
    tm._restart_counts = {}
    tm.status_transitions = []
    tm.appended_history = []
    tm._prompt_name_for = lambda name: "teammate"
    tm.tools_for_agent = lambda name: [{"name": "read_file"}]
    tm._dispatch_tool = dispatch
    tm._find_auto_claim_task = lambda name: None
    tm._check_exit_guards = lambda *args, **kwargs: False
    tm._set_status = lambda name, status: tm.status_transitions.append((name, status))
    tm._append_member_history = lambda name, messages: tm.appended_history.extend(messages)
    return tm


_SHUTDOWN_REQUEST = {"type": "shutdown_request", "request_id": "req-1"}


class TeammateLoopContextCompactionTests(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.stream = _FakeStream([_FakeResponse()])
        self.inbox_sequences = []
        self.prompt_build_calls = []

        def _log_event(event, component, payload):
            self.events.append((event, component, payload))

        def _build_prompt(*args, **kwargs):
            self.prompt_build_calls.append(dict(kwargs))
            novel_context = (kwargs.get("runtime_context") or {}).get("novel_context", "")
            return f"teammate system prompt{novel_context}"

        self.patches = {
            "stream_messages_create": self.stream,
            "PROMPTS": types.SimpleNamespace(build=_build_prompt),
            "TRACE": None,
            "PROGRESS": None,
            "MCP_RUNTIME": None,
            "TOOLS": [{"name": "read_file", "input_schema": {"properties": {}, "required": []}}],
            "TODO": types.SimpleNamespace(has_open_items=lambda agent_name="unknown": False),
            "ACTIVE_GRAPH_PROJECT_ID": None,
            "POLL_INTERVAL": 0.001,
            "IDLE_TIMEOUT": 0.01,
            "is_fixed_teammate": lambda name: True,
            "build_agent_log_context": lambda *a, **k: {"agent_name": "writer-1"},
            "log_event": _log_event,
            "_get_novel_context": lambda: "ctx",
            "current_model_id": lambda: "test-model",
            "max_output_tokens_for_model": lambda model: 4096,
            "context_window_for_model": lambda model: 100000,
            "snapshot_usage": lambda resp: dict(getattr(resp, "usage", None) or {}),
            "observe_context_estimate": lambda *a, **k: {"payload_units": 1},
            "observe_context_actual": lambda *a, **k: {},
            "begin_usage_scope": lambda agent: {"agent": agent},
            "end_usage_scope": lambda scope: None,
            "emit_token_summary": lambda *a, **k: None,
            "summarize_log_value": lambda value: {"preview": str(value)[:50]},
            "tool_output_log_fields": lambda tool_name, output, status: {"output": str(output)[:100]},
            "_tool_progress_snapshot": lambda tool_name, output, status: (
                f"{tool_name} 完成", "", str(status) != "ok", "",
            ),
            "emit_progress": lambda *a, **k: True,
            "run_with_timeout": lambda fn, **kw: fn(**kw),
            "plan_context_compaction": lambda **k: (
                {"tier": 0, "projected_ratio": None, "estimated_input_tokens": 0, "context_window": None},
                {},
            ),
            "rule_compact_messages": lambda messages, **k: types.SimpleNamespace(
                messages=list(messages), changed=False, tier=0, stats={}, error=None,
            ),
            "auto_compact": lambda messages: list(messages),
        }

    def _run(self, name="writer-1"):
        bus = _FakeBus(self.inbox_sequences)
        tm = _make_teammate(bus, lambda name, tool_name, tool_input: "ok")
        with mock.patch.dict(novel_agent.__dict__, self.patches):
            tm._loop(name, "writer", "do work")
        return tm, bus

    def _use_fixed_idle_shutdown_inbox(self):
        """fixed teammate 不超时：work 一轮空 inbox，idle 第一轮收 shutdown_request 收尾。"""
        self.inbox_sequences = [[], [_SHUTDOWN_REQUEST]]

    def test_novel_context_is_a_request_only_first_user_message(self):
        self._use_fixed_idle_shutdown_inbox()

        tm, _ = self._run()

        request_messages = self.stream.calls[0]["messages"]
        self.assertEqual({"role": "user", "content": "ctx"}, request_messages[0])
        self.assertEqual("do work", request_messages[1]["content"])
        self.assertEqual(1, self.stream.calls[0]["protected_prefix_messages"])
        self.assertNotIn("ctx", self.stream.calls[0]["system"])
        self.assertNotIn("novel_context", self.prompt_build_calls[0]["runtime_context"])
        self.assertFalse(any(message.get("content") == "ctx" for message in tm.appended_history))

    def test_empty_novel_context_does_not_add_a_message(self):
        self._use_fixed_idle_shutdown_inbox()
        self.patches["_get_novel_context"] = lambda: ""

        self._run()

        self.assertEqual("do work", self.stream.calls[0]["messages"][0]["content"])
        self.assertEqual(0, self.stream.calls[0]["protected_prefix_messages"])

    def test_fixed_teammate_applies_rule_compaction_before_model_call(self):
        """fixed teammate + tier=2 → 规则压缩改写 messages，summary_called=False。"""
        self._use_fixed_idle_shutdown_inbox()
        self.patches["plan_context_compaction"] = lambda **k: (
            {"tier": 2, "projected_ratio": 0.81, "estimated_input_tokens": 120000, "context_window": 200000},
            {"input_estimate": 120000},
        )
        rule_calls = []

        def _rule(messages, **kwargs):
            rule_calls.append(kwargs)
            return types.SimpleNamespace(
                messages=[{"role": "user", "content": "[compacted]"}],
                changed=True,
                tier=2,
                stats={"graph_evidence_preserved": 1},
                error=None,
            )

        self.patches["rule_compact_messages"] = _rule

        self._run()

        self.assertEqual(1, len(self.stream.calls))
        self.assertEqual("ctx", self.stream.calls[0]["messages"][0]["content"])
        self.assertEqual("[compacted]", self.stream.calls[0]["messages"][1]["content"])
        self.assertEqual(2, rule_calls[0]["tier"])
        compactions = [p for e, _c, p in self.events if e == "context_compaction"]
        self.assertEqual(1, len(compactions))
        self.assertEqual(2, compactions[0]["tier"])
        self.assertFalse(compactions[0]["summary_called"])

    def test_fixed_teammate_uses_auto_compact_when_tier3_is_requested(self):
        """fixed teammate + tier=3 → auto_compact 摘要压缩，summary_called=True。"""
        self._use_fixed_idle_shutdown_inbox()
        self.patches["plan_context_compaction"] = lambda **k: (
            {"tier": 3, "projected_ratio": 0.97, "estimated_input_tokens": 180000, "context_window": 200000},
            {"input_estimate": 180000},
        )
        auto_calls = []

        def _auto(messages):
            auto_calls.append(len(messages))
            return [{"role": "user", "content": "<compressed_context>handoff</compressed_context>"}]

        self.patches["auto_compact"] = _auto

        self._run()

        self.assertEqual(1, len(self.stream.calls))
        self.assertEqual(
            "<compressed_context>handoff</compressed_context>",
            self.stream.calls[0]["messages"][1]["content"],
        )
        self.assertEqual("ctx", self.stream.calls[0]["messages"][0]["content"])
        self.assertEqual(1, len(auto_calls))
        compactions = [p for e, _c, p in self.events if e == "context_compaction"]
        self.assertEqual(1, len(compactions))
        self.assertEqual(3, compactions[0]["tier"])
        self.assertTrue(compactions[0]["summary_called"])

    def test_non_fixed_teammate_skips_compaction_even_when_plan_requests_tier(self):
        """非 fixed teammate 即使 plan 给出 tier 也不做任何压缩。"""
        self.patches["is_fixed_teammate"] = lambda name: False
        self.patches["plan_context_compaction"] = lambda **k: (
            {"tier": 2, "projected_ratio": 0.81, "estimated_input_tokens": 120000, "context_window": 200000},
            {"input_estimate": 120000},
        )
        rule_calls = []
        auto_calls = []
        self.patches["rule_compact_messages"] = lambda messages, **k: rule_calls.append(k) or types.SimpleNamespace(
            messages=list(messages), changed=False, tier=2, stats={}, error=None,
        )
        self.patches["auto_compact"] = lambda messages: auto_calls.append(1) or list(messages)
        # 非 fixed：idle 超时退出即可，inbox 耗尽后恒返回 []
        self.inbox_sequences = [[]]

        self._run()

        self.assertEqual(1, len(self.stream.calls))
        self.assertEqual("ctx", self.stream.calls[0]["messages"][0]["content"])
        self.assertEqual("do work", self.stream.calls[0]["messages"][1]["content"])
        self.assertEqual([], rule_calls)
        self.assertEqual([], auto_calls)
        self.assertFalse(any(e == "context_compaction" for e, _c, _p in self.events))


if __name__ == "__main__":
    unittest.main()
