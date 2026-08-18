"""TeammateManager._loop work 段迁移到 AgentLoop.run() 后的错误恢复回归测试。

harness：直接 import my_novel_agent.novel_agent，用 mock.patch.dict 替换
stream_messages_create 等模块级依赖；以 object.__new__ 构造真实
TeammateManager 实例（跳过 __init__ 的文件 I/O），monkeypatch 实例依赖
（bus/dispatch/status/history/guards）；直接同步调用 tm._loop，
非 fixed teammate 的 idle phase 以短 POLL_INTERVAL/IDLE_TIMEOUT 超时退出。
fake 响应为骨架契约形态（属性对象 + dict 化 content 块 + dict 化 usage）。
"""
import json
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


def _tool_use(name="bash", tool_input=None, tool_id="tool-1"):
    return {"type": "tool_use", "id": tool_id, "name": name, "input": tool_input or {}}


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
    tm.tools_for_agent = lambda name: [{"name": "bash"}]
    tm._dispatch_tool = dispatch
    tm._find_auto_claim_task = lambda name: None
    tm._check_exit_guards = lambda *args, **kwargs: False
    tm._set_status = lambda name, status: tm.status_transitions.append((name, status))
    tm._append_member_history = lambda name, messages: tm.appended_history.extend(messages)
    return tm


def _boom(name, tool_name, tool_input):
    raise RuntimeError("boom")


class TeammateLoopToolErrorRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.stream = _FakeStream([_FakeResponse()])
        self.summaries = []
        self.end_scopes = []
        self.todo = types.SimpleNamespace(has_open_items=lambda agent_name="unknown": False)
        self.inbox_sequences = []
        self.dispatch = lambda name, tool_name, tool_input: "ok"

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
            "build_agent_log_context": lambda *a, **k: {"agent_name": "worker-1"},
            "log_event": _log_event,
            "_get_novel_context": lambda: "",
            "current_model_id": lambda: "test-model",
            "max_output_tokens_for_model": lambda model: 4096,
            "context_window_for_model": lambda model: 100000,
            "snapshot_usage": lambda resp: dict(getattr(resp, "usage", None) or {}),
            "observe_context_estimate": lambda *a, **k: {"payload_units": 1},
            "observe_context_actual": lambda *a, **k: {},
            "begin_usage_scope": lambda agent: {"agent": agent},
            "end_usage_scope": lambda scope: self.end_scopes.append(scope),
            "emit_token_summary": lambda agent, model_id, scope=None: self.summaries.append(
                (agent, model_id, scope)
            ),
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

    def _run(self, name="worker-1"):
        bus = _FakeBus(self.inbox_sequences)
        tm = _make_teammate(bus, self.dispatch)
        with mock.patch.dict(novel_agent.__dict__, self.patches):
            tm._loop(name, "writer", "do work")
        return tm, bus

    def _events(self, name):
        return [(e, c, p) for (e, c, p) in self.events if e == name]

    def test_teammate_tool_error_is_returned_and_work_continues(self):
        """单个工具异常 → 中文错误内容 + is_error 回给模型，work 继续到 end_turn。"""
        self.stream = _FakeStream([
            _FakeResponse("tool_use", [_tool_use("bash", {"command": "bad"}, tool_id="tool-1")]),
            _FakeResponse("end_turn", [{"type": "text", "text": "继续完成"}]),
        ])
        self.patches["stream_messages_create"] = self.stream
        call_count = {"n": 0}

        def _dispatch(name, tool_name, tool_input):
            call_count["n"] += 1
            if call_count["n"] == 1:
                raise RuntimeError("boom")
            return "ok"

        self.dispatch = _dispatch
        self.inbox_sequences = [[], []]

        tm, _bus = self._run()

        self.assertEqual(2, len(self.stream.calls))
        tool_result_msg = self.stream.calls[1]["messages"][-1]
        self.assertEqual("user", tool_result_msg["role"])
        tool_results = [b for b in tool_result_msg["content"] if b.get("type") == "tool_result"]
        self.assertEqual(1, len(tool_results))
        self.assertEqual("tool-1", tool_results[0]["tool_use_id"])
        self.assertIn("工具 bash 调用失败", tool_results[0]["content"])
        self.assertTrue(tool_results[0].get("is_error"))
        # 单次错误不触发 error_limit，work 正常结束后进 idle，最终 idle 超时退出
        shutdowns = [p for _e, _c, p in self._events("agent_shutdown")]
        self.assertFalse(any(p.get("reason") == "tool_error_limit_exceeded" for p in shutdowns))
        self.assertTrue(any(p.get("reason") == "idle_timeout" for p in shutdowns))
        # work 正常收尾进入 idle phase（而非错误超限直接 shutdown）
        self.assertIn(("worker-1", "idle"), tm.status_transitions)

    def test_teammate_shutdown_on_sixth_error_round_counts_per_round(self):
        """per_round 语义：一轮多个工具失败只计 1 次，第 6 个错误轮 → shutdown 全套副作用。"""
        responses = [
            _FakeResponse("tool_use", [
                _tool_use("bash", {"command": f"a{i}"}, tool_id=f"t{i}a"),
                _tool_use("bash", {"command": f"b{i}"}, tool_id=f"t{i}b"),
            ])
            for i in range(5)
        ]
        responses.append(_FakeResponse("tool_use", [_tool_use("bash", {"command": "c"}, tool_id="t5c")]))
        self.stream = _FakeStream(responses)
        self.patches["stream_messages_create"] = self.stream
        self.dispatch = _boom
        self.inbox_sequences = [[] for _ in range(6)]

        tm, bus = self._run()

        # 5 轮双失败 + 第 6 轮单失败 = 6 个错误轮（11 次工具失败）→ error_limit=6
        self.assertEqual(6, len(self.stream.calls))
        error_tool_logs = [p for _e, _c, p in self._events("tool_end") if p.get("status") == "error"]
        self.assertEqual(11, len(error_tool_logs))
        self.assertIn(("worker-1", "shutdown"), tm.status_transitions)
        self.assertEqual(1, len(self._events("agent_loop_error")))
        shutdowns = [p for _e, _c, p in self._events("agent_shutdown")]
        self.assertTrue(shutdowns)
        self.assertEqual("tool_error_limit_exceeded", shutdowns[-1]["reason"])
        self.assertEqual(5, shutdowns[-1]["max_tool_errors"])
        exit_msgs = [m for m in bus.sent if m["to"] == "lead_agent" and m["from"] == "worker-1"]
        self.assertTrue(exit_msgs, "工具错误超限退出应通知 lead")
        payload = json.loads(exit_msgs[-1]["content"])
        self.assertEqual("teammate_exit", payload["type"])
        self.assertEqual("tool_error_limit_exceeded", payload["reason"])
        self.assertEqual("work", payload["phase"])

    def test_teammate_gets_todo_reminder_after_five_tool_rounds_without_update(self):
        """连续 5 个工具轮未 TodoWrite 且有开放 todo → 第 6 轮消息混入 reminder 文本块。"""
        self.stream = _FakeStream([
            _FakeResponse("tool_use", [_tool_use("bash", {"command": f"step-{i}"}, tool_id=f"t{i}")])
            for i in range(1, 6)
        ] + [_FakeResponse("end_turn", [{"type": "text", "text": "完成"}])])
        self.patches["stream_messages_create"] = self.stream
        self.patches["TODO"] = types.SimpleNamespace(has_open_items=lambda agent_name="unknown": True)
        self.inbox_sequences = [[] for _ in range(6)]

        self._run()

        self.assertEqual(6, len(self.stream.calls))
        sixth_call_tail = self.stream.calls[5]["messages"][-1]["content"]
        self.assertTrue(
            any(
                b.get("type") == "text" and "Update your todos" in b.get("text", "")
                for b in sixth_call_tail
            ),
            sixth_call_tail,
        )
        reminders = self._events("todo_reminder")
        self.assertEqual(1, len(reminders))
        self.assertEqual(5, reminders[0][2]["rounds_without_todo"])

    def test_teammate_todo_reminder_repeats_every_five_rounds(self):
        """连续未更新 todo：提醒按 5 轮周期注入（rounds 5/10），而非第 5 轮后每轮都提醒。"""
        self.stream = _FakeStream([
            _FakeResponse("tool_use", [_tool_use("bash", {"command": f"step-{i}"}, tool_id=f"t{i}")])
            for i in range(1, 11)
        ] + [_FakeResponse("end_turn", [{"type": "text", "text": "完成"}])])
        self.patches["stream_messages_create"] = self.stream
        self.patches["TODO"] = types.SimpleNamespace(has_open_items=lambda agent_name="unknown": True)
        self.inbox_sequences = [[] for _ in range(11)]

        self._run()

        # 旧行为（>=5）会在 rounds 5-10 连续注入 6 次；新行为（%5==0）只在 5、10 注入 2 次
        reminders = self._events("todo_reminder")
        self.assertEqual(2, len(reminders))
        self.assertEqual([5, 10], [p["rounds_without_todo"] for _e, _c, p in reminders])

    def test_teammate_loop_uses_current_model_id_when_available(self):
        """stream 调用的 model 参数取自 current_model_id。"""
        self.patches["current_model_id"] = lambda: "custom-model"
        self.inbox_sequences = [[]]

        self._run()

        self.assertEqual("custom-model", self.stream.calls[0]["model"])

    def test_teammate_loop_emits_token_summary_when_work_segment_ends(self):
        """work 段 end_turn 后进 idle phase，reset_usage_scope 触发 emit_token_summary。"""
        self.inbox_sequences = [[]]

        self._run()

        self.assertGreaterEqual(len(self.summaries), 1)
        self.assertEqual("worker-1", self.summaries[0][0])
        self.assertGreaterEqual(len(self.end_scopes), 1)

    def test_teammate_shutdown_request_in_work_phase_stops_loop(self):
        """work 段 inbox 读到 shutdown_request → agent_shutdown + 立即 return。"""
        self.inbox_sequences = [[{"type": "shutdown_request", "request_id": "req-1"}]]

        tm, bus = self._run()

        # LoopExit 在 stream 调用前抛出，不应产生模型请求
        self.assertEqual(0, len(self.stream.calls))
        self.assertIn(("worker-1", "shutdown"), tm.status_transitions)
        shutdowns = [p for _e, _c, p in self._events("agent_shutdown")]
        self.assertEqual(1, len(shutdowns))
        self.assertEqual("shutdown_request", shutdowns[0]["reason"])
        self.assertEqual("work", shutdowns[0]["phase"])
        self.assertEqual("req-1", shutdowns[0]["request_id"])
        self.assertEqual([], bus.sent)


if __name__ == "__main__":
    unittest.main()
