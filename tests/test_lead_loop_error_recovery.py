import ast
import copy
import types
import unittest
from pathlib import Path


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
    exec(code, namespace)
    return namespace["agent_loop"]


class LeadLoopToolErrorRecoveryTests(unittest.TestCase):
    def _base_globals(self, client_obj, events: list, tool_handlers: dict):
        return {
            "microcompact": lambda _messages: None,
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
            "MODEL": "test-model",
            "snapshot_usage": lambda _resp: {},
            "HOOKS": types.SimpleNamespace(run_hooks=lambda _event, _ctx: {"messages": []}),
            "TOOL_HANDLERS": tool_handlers,
            "TODO": types.SimpleNamespace(has_open_items=lambda: False),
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


if __name__ == "__main__":
    unittest.main()
