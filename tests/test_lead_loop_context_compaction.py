import ast
import copy
import types
import unittest
from pathlib import Path


class _TextBlock:
    def __init__(self, text: str):
        self.type = "text"
        self.text = text


class _ToolUseBlock:
    def __init__(self, block_id: str, name: str, tool_input: dict):
        self.type = "tool_use"
        self.id = block_id
        self.name = name
        self.input = tool_input


class _Response:
    def __init__(self, stop_reason: str, content: list):
        self.stop_reason = stop_reason
        self.content = content
        self.usage = None


class _FakeMessages:
    def __init__(self, responses: list):
        self._responses = list(responses)
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(copy.deepcopy(kwargs))
        if not self._responses:
            raise AssertionError("No prepared response left for client.messages.create")
        return self._responses.pop(0)


class _FakeClient:
    def __init__(self, responses: list):
        self.messages = _FakeMessages(responses)


def _load_agent_loop_func(globals_dict: dict):
    root = Path(__file__).resolve().parents[1]
    source = (root / "s_full.py").read_text(encoding="utf-8")
    module = ast.parse(source, filename="s_full.py")
    loop_node = next(node for node in module.body if isinstance(node, ast.FunctionDef) and node.name == "agent_loop")
    fragment = ast.Module(body=[loop_node], type_ignores=[])
    code = compile(fragment, filename="s_full.py", mode="exec")
    namespace = dict(globals_dict)
    # Inject module-level polling guard symbols required by agent_loop
    from my_novel_agent.s_full import POLLING_QUERY_TOOLS, POLLING_PROGRESSIVE_TOOLS, should_inject_polling_guard
    namespace.setdefault("POLLING_QUERY_TOOLS", POLLING_QUERY_TOOLS)
    namespace.setdefault("POLLING_PROGRESSIVE_TOOLS", POLLING_PROGRESSIVE_TOOLS)
    namespace.setdefault("should_inject_polling_guard", should_inject_polling_guard)
    exec(code, namespace)
    return namespace["agent_loop"]


class LeadLoopContextCompactionTests(unittest.TestCase):
    def test_lead_loop_applies_rule_compaction_before_model_call(self):
        events = []
        progress_calls = []
        observed_payloads = []
        responses = [_Response("end_turn", [_TextBlock("完成")])]
        client_obj = _FakeClient(responses)

        globals_dict = {
            "_callable_or_default": lambda c, d: c if callable(c) else d,
            "_resolve_turn_query_text": lambda msgs, q: str(q or ""),
            "_prepare_turn_memory_block": lambda _rt, _qt: "",
            "_resolve_stream_enabled": lambda _agent: False,
            "max_output_tokens_for_model": lambda _model: 4096,
            "_get_novel_context": lambda: "",
            "_render_todo_progress": lambda output: str(output),
            "safe_print_text": lambda text: None,
            "_tool_progress_snapshot": lambda name, output, status: (f"{name} done", str(output)[:120], status != "ok", str(output)),
            "stream_messages_create": lambda **kwargs: client_obj.messages.create(**{k: v for k, v in kwargs.items() if k != "print_stream"}),
            "uuid": __import__("uuid"),
            "estimate_tokens": lambda _messages: 0,
            "TOKEN_THRESHOLD": 100000,
            "auto_compact": lambda messages: list(messages),
            "BG": types.SimpleNamespace(drain=lambda: []),
            "BUS": types.SimpleNamespace(read_inbox=lambda _name: []),
            "PROMPTS": types.SimpleNamespace(build=lambda *args, **kwargs: "lead system prompt"),
            "TEAM": types.SimpleNamespace(config={"team_name": "default"}),
            "lead_tools": lambda: [{"name": "read_file"}],
            "log_event": lambda event, component, payload: events.append((event, component, payload)),
            "client": client_obj,
            "MODEL": "test-model",
            "snapshot_usage": lambda _resp: {},
            "HOOKS": types.SimpleNamespace(run_hooks=lambda _event, _ctx: {"messages": []}),
            "TOOL_HANDLERS": {},
            "TODO": types.SimpleNamespace(has_open_items=lambda agent_name="unknown": False),
            "TRACE": None,
            "time": __import__("time"),
            "begin_usage_scope": lambda _agent: {"agent": "lead"},
            "end_usage_scope": lambda _scope: None,
            "emit_token_summary": lambda *_args, **_kwargs: None,
            "observe_context_estimate": lambda _agent, _model_id, payload, _max_tokens, scope=None: (
                observed_payloads.append(copy.deepcopy(payload)) or {"payload_units": 1}
            ),
            "observe_context_actual": lambda *_args, **_kwargs: {},
            "plan_context_compaction": lambda **_kwargs: (
                types.SimpleNamespace(
                    tier=2,
                    projected_ratio=0.81,
                    estimated_input_tokens=120000,
                    context_window=200000,
                ),
                {"input_estimate": 120000},
            ),
            "rule_compact_messages": lambda messages, **_kwargs: types.SimpleNamespace(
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
            ),
            "emit_progress": lambda *args, **kwargs: progress_calls.append((args, kwargs)) or True,
        }

        loop_func = _load_agent_loop_func(globals_dict)
        loop_func([{"role": "user", "content": "hello"}])

        self.assertEqual("[compacted]", client_obj.messages.calls[0]["messages"][0]["content"])
        self.assertEqual("[compacted]", observed_payloads[0]["messages"][0]["content"])
        compaction_events = [payload for event, _component, payload in events if event == "context_compaction"]
        self.assertEqual(1, len(compaction_events))
        self.assertEqual(2, compaction_events[0]["tier"])
        self.assertFalse(compaction_events[0]["summary_called"])
        self.assertTrue(
            any(args[1] == "上下文整理" and "Tier 2" in args[2] for args, _kwargs in progress_calls),
            progress_calls,
        )

    def test_lead_loop_uses_auto_compact_when_tier3_is_requested(self):
        events = []
        progress_calls = []
        responses = [_Response("end_turn", [_TextBlock("完成")])]
        client_obj = _FakeClient(responses)

        globals_dict = {
            "_callable_or_default": lambda c, d: c if callable(c) else d,
            "_resolve_turn_query_text": lambda msgs, q: str(q or ""),
            "_prepare_turn_memory_block": lambda _rt, _qt: "",
            "_resolve_stream_enabled": lambda _agent: False,
            "max_output_tokens_for_model": lambda _model: 4096,
            "_get_novel_context": lambda: "",
            "_render_todo_progress": lambda output: str(output),
            "safe_print_text": lambda text: None,
            "_tool_progress_snapshot": lambda name, output, status: (f"{name} done", str(output)[:120], status != "ok", str(output)),
            "stream_messages_create": lambda **kwargs: client_obj.messages.create(**{k: v for k, v in kwargs.items() if k != "print_stream"}),
            "uuid": __import__("uuid"),
            "estimate_tokens": lambda _messages: 0,
            "TOKEN_THRESHOLD": 100000,
            "auto_compact": lambda messages, **_kwargs: [{"role": "user", "content": "<compressed_context>handoff</compressed_context>"}],
            "BG": types.SimpleNamespace(drain=lambda: []),
            "BUS": types.SimpleNamespace(read_inbox=lambda _name: []),
            "PROMPTS": types.SimpleNamespace(build=lambda *args, **kwargs: "lead system prompt"),
            "TEAM": types.SimpleNamespace(config={"team_name": "default"}),
            "lead_tools": lambda: [{"name": "read_file"}],
            "log_event": lambda event, component, payload: events.append((event, component, payload)),
            "client": client_obj,
            "MODEL": "test-model",
            "snapshot_usage": lambda _resp: {},
            "HOOKS": types.SimpleNamespace(run_hooks=lambda _event, _ctx: {"messages": []}),
            "TOOL_HANDLERS": {},
            "TODO": types.SimpleNamespace(has_open_items=lambda agent_name="unknown": False),
            "TRACE": None,
            "time": __import__("time"),
            "begin_usage_scope": lambda _agent: {"agent": "lead"},
            "end_usage_scope": lambda _scope: None,
            "emit_token_summary": lambda *_args, **_kwargs: None,
            "observe_context_estimate": lambda _agent, _model_id, payload, _max_tokens, scope=None: {"payload_units": 1},
            "observe_context_actual": lambda *_args, **_kwargs: {},
            "plan_context_compaction": lambda **_kwargs: (
                types.SimpleNamespace(
                    tier=3,
                    projected_ratio=0.97,
                    estimated_input_tokens=180000,
                    context_window=200000,
                ),
                {"input_estimate": 180000},
            ),
            "rule_compact_messages": lambda messages, **_kwargs: types.SimpleNamespace(
                messages=list(messages),
                changed=False,
                tier=2,
                stats={},
                error=None,
            ),
            "emit_progress": lambda *args, **kwargs: progress_calls.append((args, kwargs)) or True,
        }

        loop_func = _load_agent_loop_func(globals_dict)
        loop_func([{"role": "user", "content": "hello"}])

        self.assertEqual(
            "<compressed_context>handoff</compressed_context>",
            client_obj.messages.calls[0]["messages"][0]["content"],
        )
        compaction_events = [payload for event, _component, payload in events if event == "context_compaction"]
        self.assertEqual(1, len(compaction_events))
        self.assertEqual(3, compaction_events[0]["tier"])
        self.assertTrue(compaction_events[0]["summary_called"])
        self.assertTrue(
            any(args[1] == "上下文压缩" and "Tier3" in args[2] for args, _kwargs in progress_calls),
            progress_calls,
        )

    def test_lead_loop_disables_auto_tier3_after_three_failures(self):
        events = []
        auto_calls = []
        responses = [
            _Response("tool_use", [_ToolUseBlock("tool-1", "noop", {})]),
            _Response("tool_use", [_ToolUseBlock("tool-2", "noop", {})]),
            _Response("tool_use", [_ToolUseBlock("tool-3", "noop", {})]),
            _Response("end_turn", [_TextBlock("完成")]),
        ]
        client_obj = _FakeClient(responses)

        def failing_auto_compact(_messages, **_kwargs):
            auto_calls.append("call")
            raise RuntimeError("summary failed")

        globals_dict = {
            "_callable_or_default": lambda c, d: c if callable(c) else d,
            "_resolve_turn_query_text": lambda msgs, q: str(q or ""),
            "_prepare_turn_memory_block": lambda _rt, _qt: "",
            "_resolve_stream_enabled": lambda _agent: False,
            "max_output_tokens_for_model": lambda _model: 4096,
            "_get_novel_context": lambda: "",
            "_render_todo_progress": lambda output: str(output),
            "safe_print_text": lambda text: None,
            "_tool_progress_snapshot": lambda name, output, status: (f"{name} done", str(output)[:120], status != "ok", str(output)),
            "stream_messages_create": lambda **kwargs: client_obj.messages.create(**{k: v for k, v in kwargs.items() if k != "print_stream"}),
            "uuid": __import__("uuid"),
            "estimate_tokens": lambda _messages: 0,
            "TOKEN_THRESHOLD": 100000,
            "auto_compact": failing_auto_compact,
            "BG": types.SimpleNamespace(drain=lambda: []),
            "BUS": types.SimpleNamespace(read_inbox=lambda _name: []),
            "PROMPTS": types.SimpleNamespace(build=lambda *args, **kwargs: "lead system prompt"),
            "TEAM": types.SimpleNamespace(config={"team_name": "default"}),
            "lead_tools": lambda: [{"name": "noop"}],
            "log_event": lambda event, component, payload: events.append((event, component, payload)),
            "client": client_obj,
            "MODEL": "test-model",
            "snapshot_usage": lambda _resp: {},
            "HOOKS": types.SimpleNamespace(run_hooks=lambda _event, _ctx: {"messages": []}),
            "TOOL_HANDLERS": {},
            "TODO": types.SimpleNamespace(has_open_items=lambda agent_name="unknown": False),
            "TRACE": None,
            "time": __import__("time"),
            "begin_usage_scope": lambda _agent: {"agent": "lead"},
            "end_usage_scope": lambda _scope: None,
            "emit_token_summary": lambda *_args, **_kwargs: None,
            "observe_context_estimate": lambda _agent, _model_id, payload, _max_tokens, scope=None: {"payload_units": 1},
            "observe_context_actual": lambda *_args, **_kwargs: {},
            "plan_context_compaction": lambda **_kwargs: (
                types.SimpleNamespace(
                    tier=3,
                    projected_ratio=0.98,
                    estimated_input_tokens=190000,
                    context_window=200000,
                ),
                {"input_estimate": 190000},
            ),
            "rule_compact_messages": lambda messages, **_kwargs: types.SimpleNamespace(
                messages=list(messages),
                changed=False,
                tier=2,
                stats={},
                error=None,
            ),
            "emit_progress": lambda *args, **kwargs: True,
        }

        loop_func = _load_agent_loop_func(globals_dict)
        loop_func([{"role": "user", "content": "hello"}])

        self.assertEqual(3, len(auto_calls))
        compaction_events = [payload for event, _component, payload in events if event == "context_compaction"]
        self.assertTrue(compaction_events)
        self.assertTrue(compaction_events[-1]["circuit_open"])
        self.assertEqual(4, len(client_obj.messages.calls))


if __name__ == "__main__":
    unittest.main()
