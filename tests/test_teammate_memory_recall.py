"""teammate 记忆召回注入的编排接线测试。

harness 同 test_teammate_loop_error_recovery.py：object.__new__ 构造真实
TeammateManager，monkeypatch 模块级依赖与实例依赖，直接同步调用 tm._loop。
本测试聚焦：inbox 中来自 lead/user 的消息触发记忆召回并把记忆块注入
messages 尾部；队友间消息不触发；每 agent 捕获注入前 system/tools。
"""
import threading
import types
import unittest
from unittest import mock

from my_novel_agent import novel_agent


class _FakeResponse:
    def __init__(self, stop_reason="end_turn", content=None):
        self.stop_reason = stop_reason
        self.content = content if content is not None else [{"type": "text", "text": "完成"}]
        self.usage = {"input_tokens": 10, "output_tokens": 5}


class _FakeStream:
    """记录调用参数、按序返回预设响应的 stream_messages_create 替身。"""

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
            "messages": [dict(m) for m in messages],
            "tools": tools,
            "max_tokens": max_tokens,
        })
        return self._responses[len(self.calls) - 1]


class _FakeBus:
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


class _FakeMemoryRuntime:
    """满足 _prepare_turn_memory_block 接口的记忆运行时替身，记录 per-agent 调用。"""

    def __init__(self, memory_block="<novel_memory>\n记忆块\n</novel_memory>"):
        self.session_id = "sess-test"
        self.memory_block = memory_block
        self.prepare_calls = []  # (query, agent)
        self.round_end_calls = []  # (agent, system, tools)
        self.reset_calls = []

    def prepare_turn(self, query, agent="lead"):
        self.prepare_calls.append((query, agent))
        block = self.memory_block if self.memory_block else ""
        return {
            "ok": True,
            "memory_block": block,
            "used_contexts": ["mem.md"] if block else [],
            "result": {"memories": [{"file": "mem.md"}]},
        }

    def on_round_end(self, *, messages=None, system="", tools=None, agent="lead"):
        self.round_end_calls.append((agent, system, tools))
        return {"ok": False, "skipped": "noop"}

    def reset_cursor(self, messages, agent="lead"):
        self.reset_calls.append((agent, len(messages or [])))


def _make_teammate(bus, dispatch):
    tm = object.__new__(novel_agent.TeammateManager)
    tm.config = {"team_name": "default", "members": []}
    tm.bus = bus
    tm.task_mgr = None
    tm.threads = {}
    tm._restart_counts = {}
    tm.status_transitions = []
    tm.appended_history = []
    tm._prompt_name_for = lambda name: "writer_agent"
    tm.tools_for_agent = lambda name: [{"name": "bash"}]
    tm._dispatch_tool = dispatch
    tm._find_auto_claim_task = lambda name: None
    tm._check_exit_guards = lambda *args, **kwargs: False
    tm._set_status = lambda name, status: tm.status_transitions.append((name, status))
    tm._append_member_history = lambda name, messages: tm.appended_history.extend(messages)
    return tm


class TeammateMemoryRecallTests(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.stream = _FakeStream([_FakeResponse()])
        self.memory = _FakeMemoryRuntime()
        self.inbox_sequences = []
        self.dispatch = lambda name, tool_name, tool_input: "ok"
        self.todo = types.SimpleNamespace(has_open_items=lambda agent_name="unknown": False)

        def _log_event(event, component, payload):
            self.events.append((event, component, payload))

        self.patches = {
            "stream_messages_create": self.stream,
            "PROMPTS": types.SimpleNamespace(build=lambda *a, **k: "teammate system prompt"),
            "TRACE": None,
            "PROGRESS": None,
            "MCP_RUNTIME": None,
            "TOOLS": [{"name": "bash", "input_schema": {"properties": {}, "required": []}}],
            "TODO": self.todo,
            "ACTIVE_GRAPH_PROJECT_ID": None,
            "POLL_INTERVAL": 0.001,
            "IDLE_TIMEOUT": 0.01,
            "is_fixed_teammate": lambda name: False,
            "build_agent_log_context": lambda *a, **k: {"agent_name": "writer_agent"},
            "log_event": _log_event,
            "_get_novel_context": lambda: "",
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
            "MEMORY_RUNTIME": self.memory,
            "_LAST_TEAM_SYSTEM_PROMPTS": {},
            "_LAST_TEAM_TOOLS": {},
        }

    def _run(self, name="writer_agent"):
        bus = _FakeBus(self.inbox_sequences)
        tm = _make_teammate(bus, self.dispatch)
        with mock.patch.dict(novel_agent.__dict__, self.patches):
            tm._loop(name, "writer", "do work")
        return tm, bus

    def test_lead_message_triggers_recall_and_injects_into_tail(self):
        """来自 lead 的任务消息 → 以消息文本召回，记忆块拼进尾部 user 消息。"""
        self.inbox_sequences = [
            [{"from": "lead_agent", "type": "message", "content": "请写下一章", "_msg_id": "m1"}],
            [],
            [],
        ]

        _tm, _bus = self._run()

        # 召回以 lead 消息文本为 query，agent 槽位正确
        self.assertEqual([("请写下一章", "writer_agent")], self.memory.prepare_calls)
        # 记忆块拼进尾部 user 消息（inbox 注入的那条）
        first_call = self.stream.calls[0]
        tail = first_call["messages"][-1]
        self.assertEqual("user", tail["role"])
        self.assertIn("<novel_memory>", tail["content"])
        self.assertIn("请写下一章", tail["content"])
        # system 不含记忆块
        self.assertEqual("teammate system prompt", first_call["system"])
        # 启动时重置了该 agent 记忆游标
        self.assertTrue(any(a == "writer_agent" for a, _ in self.memory.reset_calls))

    def test_teammate_message_does_not_trigger_recall(self):
        """来自 teammate 的消息不触发记忆召回。"""
        self.inbox_sequences = [
            [{"from": "plan_agent", "type": "message", "content": "章纲已写好", "_msg_id": "m1"}],
            [],
            [],
        ]

        _tm, _bus = self._run()

        self.assertEqual([], self.memory.prepare_calls)

    def test_user_direct_message_triggers_recall(self):
        """用户 /focus 直发消息 → 触发召回。"""
        self.inbox_sequences = [
            [{"from": "user", "type": "user_input", "content": "以后不要用第三人称", "_msg_id": "m1"}],
            [],
            [],
        ]

        _tm, _bus = self._run()

        self.assertEqual([("以后不要用第三人称", "writer_agent")], self.memory.prepare_calls)

    def test_system_and_tools_captured_per_agent(self):
        """每 agent 捕获注入前 system 与 tools 供提取复用。"""
        self.inbox_sequences = [
            [{"from": "lead_agent", "type": "message", "content": "任务", "_msg_id": "m1"}],
            [],
            [],
        ]

        _tm, _bus = self._run()

        self.assertEqual("teammate system prompt", self.patches["_LAST_TEAM_SYSTEM_PROMPTS"]["writer_agent"])
        self.assertEqual([{"name": "bash"}], self.patches["_LAST_TEAM_TOOLS"]["writer_agent"])

    def test_round_end_triggers_teammate_memory_extraction(self):
        """teammate 轮末调用 on_round_end 传入 per-agent system/tools。"""
        self.inbox_sequences = [
            [{"from": "lead_agent", "type": "message", "content": "任务", "_msg_id": "m1"}],
            [],
            [],
        ]

        _tm, _bus = self._run()

        self.assertTrue(self.memory.round_end_calls)
        agent, system, tools = self.memory.round_end_calls[0]
        self.assertEqual("writer_agent", agent)
        self.assertEqual("teammate system prompt", system)
        self.assertEqual([{"name": "bash"}], tools)


if __name__ == "__main__":
    unittest.main()
