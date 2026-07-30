"""lead agent_loop 迁移到 AgentLoop 后的 OpenViking 记忆注入回归测试。

harness：直接 import my_novel_agent.s_full，用 mock.patch.dict 替换
stream_messages_create 等模块级依赖；_prepare_turn_memory_block 与
_resolve_turn_query_text 走真实模块函数，fake runtime 满足其接口
（prepare_turn 返回 ok/result/memory_block/used_contexts，session_id
属性，可选 record_used）。
"""
import copy
import types
import unittest
from unittest import mock

from my_novel_agent import s_full


class _FakeResponse:
    """骨架契约响应：属性访问 + dict 块 + dict usage。"""

    def __init__(self, stop_reason="end_turn", content=None, usage=None):
        self.stop_reason = stop_reason
        self.content = content if content is not None else [{"type": "text", "text": "done"}]
        self.usage = usage or {"input_tokens": 10, "output_tokens": 5}


def _tool_use(name="noop", tool_input=None, tool_id="tool-1"):
    return {"type": "tool_use", "id": tool_id, "name": name, "input": tool_input or {}}


class _FakeStream:
    """记录调用参数、按序返回预设响应的 stream_messages_create 替身。

    响应耗尽后再次调用直接失败，便于抓住"多请求了一轮"的回归。
    """

    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = []

    def __call__(self, *, model, system, messages, tools, max_tokens,
                 print_stream=True, agent=""):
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


class _FakeMemoryRuntime:
    """满足真实 _prepare_turn_memory_block 接口的记忆运行时替身。"""

    def __init__(self, result: dict):
        self.result = dict(result)
        self.session_id = "sess-test"
        self.prepare_calls = []
        self.used_calls = []

    def prepare_turn(self, query: str):
        self.prepare_calls.append(query)
        return dict(self.result)

    def record_used(self, contexts):
        self.used_calls.append(list(contexts))
        return {"ok": True, "contexts": list(contexts)}


class LeadLoopOpenVikingMemoryTests(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.memory_runtime = None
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
            "TOOL_HANDLERS": {"noop": lambda **_kw: "done"},
            "MCP_RUNTIME": None,
            "MEMORY_RUNTIME": self.memory_runtime,
            "log_event": _log_event,
            "emit_progress": lambda *a, **k: None,
            "plan_context_compaction": lambda **kw: (
                types.SimpleNamespace(tier=0, projected_ratio=0.2, estimated_input_tokens=1000, context_window=200000),
                {"input_estimate": 1000},
            ),
            "rule_compact_messages": lambda messages, **kw: types.SimpleNamespace(
                messages=list(messages), changed=False, tier=0, stats={}, error=None,
            ),
            "auto_compact": lambda messages: list(messages),
            "observe_context_estimate": lambda *a, **k: {"input_estimate": 1000, "payload_units": 1},
            "observe_context_actual": lambda *a, **k: None,
            "begin_usage_scope": lambda agent: {"agent": agent},
            "end_usage_scope": lambda scope: None,
            "emit_token_summary": lambda *a, **k: None,
            "snapshot_usage": lambda resp: dict(getattr(resp, "usage", None) or {}),
            "current_model_id": lambda: "test-model",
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
            "safe_print_text": lambda text: None,
            "_render_todo_progress": lambda out: str(out),
            "run_with_timeout": lambda fn, **kw: fn(**kw),
        }

    def _run(self, messages, turn_query=""):
        with mock.patch.dict(s_full.__dict__, self._base_patches()):
            s_full.agent_loop(messages, turn_query)
        return messages

    def test_memory_block_appended_to_system_of_every_round(self):
        """非空 memory_block → 本轮每一轮 stream 的 system 尾部都带记忆块。"""
        memory_block = "<openviking_memory>\n1. uri=viking://user/memories/x\n</openviking_memory>"
        self.memory_runtime = _FakeMemoryRuntime({
            "ok": True,
            "result": {"memories": [{"uri": "viking://user/memories/x"}]},
            "memory_block": memory_block,
            "used_contexts": ["viking://user/memories/x"],
        })
        self.stream = _FakeStream([
            _FakeResponse("tool_use", [_tool_use("noop", {}, "tool-1")]),
            _FakeResponse("end_turn", [{"type": "text", "text": "完成"}]),
        ])

        self._run([{"role": "user", "content": "回忆一下主角的旧秘密"}])

        # 查询文本由 _resolve_turn_query_text 从末条 user 消息回退取得；每轮只查一次
        self.assertEqual(["回忆一下主角的旧秘密"], self.memory_runtime.prepare_calls)
        self.assertEqual([["viking://user/memories/x"]], self.memory_runtime.used_calls)
        self.assertEqual(2, len(self.stream.calls))
        expected_system = "lead system prompt\n\n" + memory_block
        self.assertEqual(expected_system, self.stream.calls[0]["system"])
        self.assertEqual(expected_system, self.stream.calls[1]["system"])

    def test_empty_memory_result_keeps_plain_system(self):
        """prepare_turn 返回 ok=False → system 为纯 prompt，不注入记忆块。"""
        self.memory_runtime = _FakeMemoryRuntime({"ok": False, "memory_block": "", "used_contexts": []})
        self.stream = _FakeStream([_FakeResponse("end_turn", [{"type": "text", "text": "完成"}])])

        self._run([{"role": "user", "content": "hello"}])

        self.assertEqual(["hello"], self.memory_runtime.prepare_calls)
        self.assertEqual([], self.memory_runtime.used_calls)
        self.assertEqual(1, len(self.stream.calls))
        self.assertEqual("lead system prompt", self.stream.calls[0]["system"])


if __name__ == "__main__":
    unittest.main()
