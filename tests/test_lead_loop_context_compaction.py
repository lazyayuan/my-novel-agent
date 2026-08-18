"""lead agent_loop 迁移到 AgentLoop 后的上下文压缩回归测试。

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
                 print_stream=True, agent="", protected_prefix_messages=0):
        if len(self.calls) >= len(self._responses):
            raise AssertionError("stream_messages_create 调用次数超出预设响应数")
        self.calls.append({
            "model": model,
            "system": system,
            "messages": copy.deepcopy(messages),
            "tools": tools,
            "max_tokens": max_tokens,
            "protected_prefix_messages": protected_prefix_messages,
        })
        return self._responses[len(self.calls) - 1]


def _plan_decision(tier, input_estimate):
    """构造 plan_context_compaction 的 (decision, estimate) 二元返回。"""
    return (
        types.SimpleNamespace(
            tier=tier,
            projected_ratio=0.8,
            estimated_input_tokens=input_estimate,
            context_window=200000,
        ),
        {"input_estimate": input_estimate},
    )


class LeadLoopContextCompactionTests(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.progress_calls = []
        self.observed_payloads = []
        self.prompt_build_calls = []
        self.tool_handlers = {"noop": lambda **_kw: "done"}
        self.stream = _FakeStream([_FakeResponse()])
        self.patch_overrides = {}

    def _base_patches(self):
        def _log_event(event, component, payload):
            self.events.append((event, component, payload))

        def _observe(agent, model_id, payload, max_tokens, scope=None):
            self.observed_payloads.append(copy.deepcopy(payload))
            return {"input_estimate": 1000, "payload_units": 1}

        def _build_prompt(*args, **kwargs):
            self.prompt_build_calls.append(copy.deepcopy(kwargs))
            novel_context = (kwargs.get("runtime_context") or {}).get("novel_context", "")
            return f"lead system prompt{novel_context}"

        patches = {
            "stream_messages_create": self.stream,
            "PROMPTS": types.SimpleNamespace(build=_build_prompt),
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
            "plan_context_compaction": lambda **kw: _plan_decision(0, 1000),
            "rule_compact_messages": lambda messages, **kw: types.SimpleNamespace(
                messages=list(messages), changed=False, tier=0, stats={}, error=None,
            ),
            "auto_compact": lambda messages: list(messages),
            "observe_context_estimate": _observe,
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
        patches.update(self.patch_overrides)
        return patches

    def _run(self, messages=None, turn_query=""):
        msgs = messages if messages is not None else [{"role": "user", "content": "hello"}]
        with mock.patch.dict(novel_agent.__dict__, self._base_patches()):
            novel_agent.agent_loop(msgs, turn_query)
        return msgs

    def _events(self, name):
        return [p for (e, _c, p) in self.events if e == name]

    def test_novel_context_is_a_request_only_first_user_message(self):
        """大纲退出 system，临时置顶请求，但不写入持久 history。"""
        messages = [{"role": "user", "content": "hello"}]

        self._run(messages)

        request_messages = self.stream.calls[0]["messages"]
        self.assertEqual({"role": "user", "content": "ctx"}, request_messages[0])
        self.assertEqual("hello", request_messages[1]["content"])
        self.assertEqual(1, self.stream.calls[0]["protected_prefix_messages"])
        self.assertNotIn("ctx", self.stream.calls[0]["system"])
        self.assertNotIn("novel_context", self.prompt_build_calls[0]["runtime_context"])
        self.assertEqual(request_messages, self.observed_payloads[0]["messages"])
        self.assertEqual("hello", messages[0]["content"])
        self.assertFalse(any(message.get("content") == "ctx" for message in messages))

    def test_empty_novel_context_does_not_add_a_message(self):
        self.patch_overrides["_get_novel_context"] = lambda: ""

        self._run()

        self.assertEqual("hello", self.stream.calls[0]["messages"][0]["content"])
        self.assertEqual(0, self.stream.calls[0]["protected_prefix_messages"])

    def test_novel_context_reloads_without_accumulating_across_model_rounds(self):
        self.stream = _FakeStream([
            _FakeResponse("tool_use", [_tool_use("noop")]),
            _FakeResponse("end_turn", [{"type": "text", "text": "完成"}]),
        ])
        self.patch_overrides["_get_novel_context"] = (
            lambda: f"ctx-{len(self.stream.calls) + 1}"
        )
        messages = [{"role": "user", "content": "hello"}]

        self._run(messages)

        self.assertEqual("ctx-1", self.stream.calls[0]["messages"][0]["content"])
        self.assertEqual("ctx-2", self.stream.calls[1]["messages"][0]["content"])
        for call in self.stream.calls:
            context_messages = [
                message for message in call["messages"]
                if str(message.get("content", "")).startswith("ctx-")
            ]
            self.assertEqual(1, len(context_messages))
        self.assertFalse(any(
            str(message.get("content", "")).startswith("ctx-")
            for message in messages
        ))

    def test_rule_compaction_applied_before_model_call(self):
        """tier=2 → 规则压缩先于模型调用，stream 与观测 payload 均为压缩后消息。"""
        self.stream = _FakeStream([_FakeResponse("end_turn", [{"type": "text", "text": "完成"}])])
        self.patch_overrides["plan_context_compaction"] = lambda **kw: _plan_decision(2, 120000)
        self.patch_overrides["rule_compact_messages"] = lambda messages, **kw: types.SimpleNamespace(
            messages=[{"role": "user", "content": "[compacted]"}],
            changed=True,
            tier=2,
            stats={
                "protected_messages": 1,
                "graph_evidence_preserved": 2,
                "coordination_state_preserved": 1,
                "story_source_compacted": 1,
                "read_file_compacted": 1,
                "assistant_compacted": 0,
            },
            error=None,
        )

        self._run()

        self.assertEqual("ctx", self.stream.calls[0]["messages"][0]["content"])
        self.assertEqual("[compacted]", self.stream.calls[0]["messages"][1]["content"])
        self.assertEqual("ctx", self.observed_payloads[0]["messages"][0]["content"])
        self.assertEqual("[compacted]", self.observed_payloads[0]["messages"][1]["content"])
        compaction = self._events("context_compaction")
        self.assertEqual(1, len(compaction))
        self.assertEqual(2, compaction[0]["tier"])
        self.assertFalse(compaction[0]["summary_called"])
        self.assertEqual(2, compaction[0]["graph_evidence_preserved"])
        self.assertTrue(
            any(args[1] == "上下文整理" and "Tier 2" in args[2] for args, _kwargs in self.progress_calls),
            self.progress_calls,
        )

    def test_auto_compact_used_when_tier3_is_requested(self):
        """tier=3 → 调用 auto_compact（summary_called=True），压缩后消息进请求。"""
        self.stream = _FakeStream([_FakeResponse("end_turn", [{"type": "text", "text": "完成"}])])
        auto_calls = []

        def auto_compact(messages):
            auto_calls.append(len(messages))
            return [{"role": "user", "content": "<compressed_context>handoff</compressed_context>"}]

        self.patch_overrides["plan_context_compaction"] = lambda **kw: _plan_decision(3, 180000)
        self.patch_overrides["auto_compact"] = auto_compact

        self._run()

        self.assertEqual(1, len(auto_calls))
        self.assertEqual(
            "<compressed_context>handoff</compressed_context>",
            self.stream.calls[0]["messages"][1]["content"],
        )
        self.assertEqual("ctx", self.stream.calls[0]["messages"][0]["content"])
        compaction = self._events("context_compaction")
        self.assertEqual(1, len(compaction))
        self.assertEqual(3, compaction[0]["tier"])
        self.assertTrue(compaction[0]["summary_called"])
        self.assertTrue(
            any(args[1] == "上下文压缩" and "Tier3" in args[2] for args, _kwargs in self.progress_calls),
            self.progress_calls,
        )

    def test_auto_tier3_circuit_opens_after_three_consecutive_failures(self):
        """tier3 连续 3 次 auto_compact 异常 → 熔断，第 4 轮不再压缩但照常请求。"""
        self.stream = _FakeStream([
            _FakeResponse("tool_use", [_tool_use("noop", {}, f"tool-{i}")]) for i in range(1, 4)
        ] + [_FakeResponse("end_turn", [{"type": "text", "text": "完成"}])])
        auto_calls = []

        def failing_auto_compact(messages):
            auto_calls.append("call")
            raise RuntimeError("summary failed")

        self.patch_overrides["plan_context_compaction"] = lambda **kw: _plan_decision(3, 190000)
        self.patch_overrides["auto_compact"] = failing_auto_compact

        self._run()

        self.assertEqual(3, len(auto_calls))
        compaction = self._events("context_compaction")
        self.assertEqual(3, len(compaction))
        self.assertTrue(compaction[-1]["circuit_open"])
        self.assertEqual(3, compaction[-1]["consecutive_failures"])
        # 第 4 轮（熔断后）不再尝试压缩，但 stream 照常发出
        self.assertEqual(4, len(self.stream.calls))


if __name__ == "__main__":
    unittest.main()
