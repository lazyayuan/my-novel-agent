import ast
import copy
import types
import unittest
import uuid
from pathlib import Path


def _make_stream_func(client_obj):
    """Create a mock stream_messages_create that delegates to client.messages.create."""
    def stream_messages_create(*, model, system, messages, tools, max_tokens, print_stream=True, agent=""):
        if not print_stream:
            try:
                return client_obj.messages.create(model=model, system=system, messages=messages, tools=tools, max_tokens=max_tokens)
            except KeyboardInterrupt:
                return None
        try:
            return client_obj.messages.create(model=model, system=system, messages=messages, tools=tools, max_tokens=max_tokens)
        except KeyboardInterrupt:
            return None
    return stream_messages_create


class _ToolUseBlock:
    def __init__(self, block_id: str, name: str, tool_input: dict):
        self.type = "tool_use"
        self.id = block_id
        self.name = name
        self.input = tool_input


class _TextBlock:
    def __init__(self, text: str):
        self.type = "text"
        self.text = text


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
    from my_novel_agent.s_full import POLLING_QUERY_TOOLS, POLLING_PROGRESSIVE_TOOLS, should_inject_polling_guard
    namespace.setdefault("POLLING_QUERY_TOOLS", POLLING_QUERY_TOOLS)
    namespace.setdefault("POLLING_PROGRESSIVE_TOOLS", POLLING_PROGRESSIVE_TOOLS)
    namespace.setdefault("should_inject_polling_guard", should_inject_polling_guard)
    exec(code, namespace)
    return namespace["agent_loop"]


class LeadLoopToolErrorRecoveryTests(unittest.TestCase):
    def _base_globals(self, client_obj, events: list, tool_handlers: dict):
        return {
            "_callable_or_default": lambda c, d: c if callable(c) else d,
            "_resolve_turn_query_text": lambda msgs, q: str(q or ""),
            "_prepare_turn_memory_block": lambda _rt, _qt: "",
            "_resolve_stream_enabled": lambda _agent: False,
            "max_output_tokens_for_model": lambda _model: 4096,
            "_get_novel_context": lambda: "",
            "_render_todo_progress": lambda output: str(output),
            "safe_print_text": lambda text: None,
            "_tool_progress_snapshot": lambda name, output, status: (f"{name} done", str(output)[:120], status != "ok", str(output)),
            "estimate_tokens": lambda _messages: 0,
            "TOKEN_THRESHOLD": 100000,
            "auto_compact": lambda messages: list(messages),
            "BG": types.SimpleNamespace(drain=lambda: []),
            "BUS": types.SimpleNamespace(read_inbox=lambda _name: []),
            "PROMPTS": types.SimpleNamespace(build=lambda *args, **kwargs: "lead system prompt"),
            "TEAM": types.SimpleNamespace(config={"team_name": "default"}),
            "lead_tools": lambda: [{"name": "bash"}],
            "log_event": lambda event, component, payload: events.append((event, component, payload)),
            "client": client_obj,
            "stream_messages_create": _make_stream_func(client_obj),
            "MODEL": "test-model",
            "snapshot_usage": lambda _resp: {},
            "HOOKS": types.SimpleNamespace(run_hooks=lambda _event, _ctx: {"messages": []}),
            "TOOL_HANDLERS": tool_handlers,
            "TODO": types.SimpleNamespace(has_open_items=lambda agent_name="unknown": False),
            "TRACE": None,
            "uuid": uuid,
            "time": __import__("time"),
        }

    def test_lead_tool_error_is_returned_and_loop_continues(self):
        responses = [
            _Response("tool_use", [_ToolUseBlock("tool-1", "bash", {"command": "bad"})]),
            _Response("end_turn", [_TextBlock("完成")]),
        ]
        client_obj = _FakeClient(responses)
        events = []

        def bash_handler(**_kw):
            raise RuntimeError("boom")

        loop_func = _load_agent_loop_func(self._base_globals(client_obj, events, {"bash": bash_handler}))
        messages = [{"role": "user", "content": "hello"}]
        loop_func(messages)

        self.assertEqual(2, len(client_obj.messages.calls))
        second_call_messages = client_obj.messages.calls[1]["messages"]
        tool_result_items = second_call_messages[-1]["content"]
        self.assertEqual(1, len(tool_result_items))
        self.assertEqual("tool_result", tool_result_items[0]["type"])
        self.assertEqual("tool-1", tool_result_items[0]["tool_use_id"])
        self.assertIn("Error: boom", tool_result_items[0]["content"])
        self.assertTrue(tool_result_items[0].get("is_error"))

    def test_lead_loop_stops_after_more_than_five_tool_errors(self):
        responses = [
            _Response("tool_use", [_ToolUseBlock(f"tool-{idx}", "bash", {"command": f"bad-{idx}"})])
            for idx in range(1, 7)
        ] + [_Response("end_turn", [_TextBlock("should not be used")])]
        client_obj = _FakeClient(responses)
        events = []

        def bash_handler(**_kw):
            raise RuntimeError("boom")

        loop_func = _load_agent_loop_func(self._base_globals(client_obj, events, {"bash": bash_handler}))
        messages = [{"role": "user", "content": "hello"}]
        loop_func(messages)

        self.assertEqual(6, len(client_obj.messages.calls))
        turn_complete_events = [
            payload for event_name, _component, payload in events if event_name == "turn_complete"
        ]
        self.assertTrue(turn_complete_events)
        self.assertEqual("tool_error_limit_exceeded", turn_complete_events[-1]["stop_reason"])

    def test_lead_loop_uses_current_model_id_when_available(self):
        events = []
        model_state = {"id": "model-a"}

        def run_once(expected_model: str):
            client_obj = _FakeClient([_Response("end_turn", [_TextBlock("完成")])])
            globals_dict = self._base_globals(client_obj, events, {"bash": lambda **_kw: "ok"})
            globals_dict["current_model_id"] = lambda: model_state["id"]
            loop_func = _load_agent_loop_func(globals_dict)
            loop_func([{"role": "user", "content": "hello"}])
            self.assertEqual(expected_model, client_obj.messages.calls[0]["model"])

        run_once("model-a")
        model_state["id"] = "model-b"
        run_once("model-b")

    def test_lead_loop_emits_token_summary_at_task_end(self):
        responses = [_Response("end_turn", [_TextBlock("完成")])]
        client_obj = _FakeClient(responses)
        events = []
        summary_calls = []
        end_scope_calls = []

        globals_dict = self._base_globals(client_obj, events, {"bash": lambda **_kw: "ok"})
        globals_dict["begin_usage_scope"] = lambda _agent: {"agent": "lead"}
        globals_dict["emit_token_summary"] = (
            lambda agent, model_id, scope=None: summary_calls.append((agent, model_id, scope))
        )
        globals_dict["end_usage_scope"] = lambda scope: end_scope_calls.append(scope)
        loop_func = _load_agent_loop_func(globals_dict)
        loop_func([{"role": "user", "content": "hello"}])

        self.assertEqual(1, len(summary_calls))
        self.assertEqual("lead", summary_calls[0][0])
        self.assertEqual(1, len(end_scope_calls))

    def test_lead_loop_interrupt_returns_none_from_llm(self):
        """stream_messages_create 返回 None → 中断，messages 不追加 assistant message。"""
        client_obj = _FakeClient([])  # No responses needed
        events = []
        globals_dict = self._base_globals(client_obj, events, {"bash": lambda **_kw: "ok"})

        # Make stream_messages_create return None (simulates Ctrl+C during LLM call)
        def interrupted_stream(*, model, system, messages, tools, max_tokens, print_stream=True, agent=""):
            return None
        globals_dict["stream_messages_create"] = interrupted_stream

        loop_func = _load_agent_loop_func(globals_dict)
        messages = [{"role": "user", "content": "hello"}]
        loop_func(messages)

        # Should have user message only, no assistant message appended
        self.assertEqual(1, len(messages))
        self.assertEqual("user", messages[0]["role"])

        # Should have turn_interrupted event
        interrupted_events = [p for e, _, p in events if e == "turn_interrupted"]
        self.assertEqual(1, len(interrupted_events))

    def test_lead_loop_interrupt_preserves_partial_tool_results(self):
        """工具执行期间中断 → 已完成的工具结果被保留到 messages。"""
        # First response has 2 tool calls; we'll interrupt after the first tool
        call_count = {"n": 0}

        class _SlowFakeMessages:
            def __init__(self):
                self.calls = []

            def create(self, **kwargs):
                self.calls.append(copy.deepcopy(kwargs))
                call_count["n"] += 1
                if call_count["n"] == 1:
                    return _Response("tool_use", [
                        _ToolUseBlock("tool-1", "bash", {"command": "ok"}),
                        _ToolUseBlock("tool-2", "bash", {"command": "ok"}),
                    ])
                return _Response("end_turn", [_TextBlock("done")])

        class _SlowFakeClient:
            def __init__(self):
                self.messages = _SlowFakeMessages()

        client_obj = _SlowFakeClient()
        events = []
        tool_call_count = {"n": 0}

        def bash_handler(**_kw):
            tool_call_count["n"] += 1
            if tool_call_count["n"] == 1:
                return "first tool done"
            raise KeyboardInterrupt  # Simulate interrupt during second tool

        globals_dict = self._base_globals(client_obj, events, {"bash": bash_handler})
        globals_dict["stream_messages_create"] = _make_stream_func(client_obj)

        loop_func = _load_agent_loop_func(globals_dict)
        messages = [{"role": "user", "content": "hello"}]
        loop_func(messages)

        # messages should have: user, assistant (tool_use), user (partial tool results)
        self.assertEqual(3, len(messages))
        # The partial results should contain the first tool's result
        tool_results = messages[2]["content"]
        self.assertTrue(any(r.get("tool_use_id") == "tool-1" for r in tool_results))

        # Should have turn_interrupted event
        interrupted_events = [p for e, _, p in events if e == "turn_interrupted"]
        self.assertEqual(1, len(interrupted_events))

    def test_lead_loop_interrupt_calls_close_usage_scope(self):
        """中断时 close_usage_scope 被调用。"""
        client_obj = _FakeClient([])
        events = []
        summary_calls = []
        end_scope_calls = []

        globals_dict = self._base_globals(client_obj, events, {"bash": lambda **_kw: "ok"})
        globals_dict["begin_usage_scope"] = lambda _agent: {"agent": "lead"}
        globals_dict["emit_token_summary"] = (
            lambda agent, model_id, scope=None: summary_calls.append((agent, model_id, scope))
        )
        globals_dict["end_usage_scope"] = lambda scope: end_scope_calls.append(scope)

        def interrupted_stream(*, model, system, messages, tools, max_tokens, print_stream=True, agent=""):
            return None
        globals_dict["stream_messages_create"] = interrupted_stream

        loop_func = _load_agent_loop_func(globals_dict)
        messages = [{"role": "user", "content": "hello"}]
        loop_func(messages)

        # close_usage_scope should have been called
        self.assertEqual(1, len(summary_calls))
        self.assertEqual(1, len(end_scope_calls))


if __name__ == "__main__":
    unittest.main()
