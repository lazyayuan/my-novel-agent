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


def _load_run_subagent_func(globals_dict: dict):
    root = Path(__file__).resolve().parents[1]
    source = (root / "s_full.py").read_text(encoding="utf-8")
    module = ast.parse(source, filename="s_full.py")
    run_subagent_node = next(
        node for node in module.body if isinstance(node, ast.FunctionDef) and node.name == "run_subagent"
    )
    fragment = ast.Module(body=[run_subagent_node], type_ignores=[])
    code = compile(fragment, filename="s_full.py", mode="exec")
    namespace = dict(globals_dict)
    exec(code, namespace)
    return namespace["run_subagent"]


class RunSubagentToolErrorRecoveryTests(unittest.TestCase):
    def _base_globals(self, client_obj, run_bash_impl, events: list):
        return {
            "_subagent_profile": lambda agent_type: {
                "agent_role": "Explore",
                "prompt_name": "subagent_explore",
                "tool_names": ["bash"],
            },
            "_subagent_effective_tool_names": lambda profile, _caller_name="": list(profile.get("tool_names", [])),
            "_subagent_tool_schema": lambda name: {"name": name},
            "is_fixed_teammate": lambda _name: False,
            "run_bash": run_bash_impl,
            "run_read": lambda path, limit=None: "",
            "run_write": lambda path, content: "",
            "run_edit": lambda path, old_string, new_string, replace_all=False: "",
            "run_graph_read_cypher": lambda cypher, params=None, limit=None: "",
            "build_agent_log_context": lambda *args, **kwargs: {"agent_name": "subagent-explore"},
            "PROMPTS": types.SimpleNamespace(build=lambda *args, **kwargs: "subagent system prompt"),
            "TEAM": types.SimpleNamespace(config={"team_name": "default"}),
            "log_event": lambda event, component, payload: events.append((event, component, payload)),
            "snapshot_usage": lambda resp: {},
            "client": client_obj,
            "MODEL": "test-model",
            "time": __import__("time"),
            "uuid": __import__("uuid"),
        }

    def test_tool_error_is_returned_to_model_and_loop_continues(self):
        responses = [
            _Response(
                "tool_use",
                [_ToolUseBlock("tool-1", "bash", {"command": "bad command"})],
            ),
            _Response("end_turn", [_TextBlock("修复后完成")]),
        ]
        client_obj = _FakeClient(responses)
        events = []

        def run_bash_impl(command: str):
            raise RuntimeError("boom")

        run_subagent = _load_run_subagent_func(self._base_globals(client_obj, run_bash_impl, events))
        result = run_subagent("请执行任务")

        self.assertEqual("修复后完成", result)
        self.assertEqual(2, len(client_obj.messages.calls))
        second_call_messages = client_obj.messages.calls[1]["messages"]
        tool_result_items = second_call_messages[-1]["content"]
        self.assertEqual(1, len(tool_result_items))
        self.assertEqual("tool_result", tool_result_items[0]["type"])
        self.assertEqual("tool-1", tool_result_items[0]["tool_use_id"])
        self.assertIn("Error: boom", tool_result_items[0]["content"])
        self.assertTrue(tool_result_items[0].get("is_error"))

        tool_end_errors = [
            payload
            for event_name, _component, payload in events
            if event_name == "tool_end" and payload.get("status") == "error"
        ]
        self.assertEqual(1, len(tool_end_errors))
        self.assertEqual("Error: boom", tool_end_errors[0]["output"])
        self.assertFalse(any(event_name == "agent_loop_error" for event_name, _c, _p in events))

    def test_subagent_raises_after_more_than_five_tool_errors(self):
        responses = [
            _Response(
                "tool_use",
                [_ToolUseBlock(f"tool-{idx}", "bash", {"command": f"cmd-{idx}"})],
            )
            for idx in range(1, 7)
        ]
        client_obj = _FakeClient(responses)
        events = []

        def run_bash_impl(command: str):
            raise RuntimeError("boom")

        run_subagent = _load_run_subagent_func(self._base_globals(client_obj, run_bash_impl, events))

        with self.assertRaises(RuntimeError):
            run_subagent("请执行任务")

        self.assertEqual(6, len(client_obj.messages.calls))
        tool_error_logs = [
            payload
            for event_name, _component, payload in events
            if event_name == "tool_end" and payload.get("status") == "error"
        ]
        self.assertEqual(6, len(tool_error_logs))
        self.assertTrue(any(event_name == "agent_loop_error" for event_name, _c, _p in events))
        shutdown_events = [
            payload
            for event_name, _component, payload in events
            if event_name == "agent_shutdown"
        ]
        self.assertTrue(shutdown_events)
        self.assertEqual("error", shutdown_events[-1]["reason"])

    def test_subagent_uses_current_model_id_when_available(self):
        model_state = {"id": "model-a"}

        def run_once(expected_model: str):
            client_obj = _FakeClient([_Response("end_turn", [_TextBlock("完成")])])
            events = []

            def run_bash_impl(command: str):
                return "ok"

            globals_dict = self._base_globals(client_obj, run_bash_impl, events)
            globals_dict["current_model_id"] = lambda: model_state["id"]
            run_subagent = _load_run_subagent_func(globals_dict)
            run_subagent("请执行任务")
            self.assertEqual(expected_model, client_obj.messages.calls[0]["model"])

        run_once("model-a")
        model_state["id"] = "model-b"
        run_once("model-b")

    def test_subagent_emits_token_summary_at_end(self):
        client_obj = _FakeClient([_Response("end_turn", [_TextBlock("完成")])])
        events = []
        summary_calls = []
        end_scope_calls = []

        def run_bash_impl(command: str):
            return "ok"

        globals_dict = self._base_globals(client_obj, run_bash_impl, events)
        globals_dict["begin_usage_scope"] = lambda _agent: {"agent": "subagent-explore"}
        globals_dict["emit_token_summary"] = (
            lambda agent, model_id, scope=None: summary_calls.append((agent, model_id, scope))
        )
        globals_dict["end_usage_scope"] = lambda scope: end_scope_calls.append(scope)
        run_subagent = _load_run_subagent_func(globals_dict)

        run_subagent("请执行任务")

        self.assertEqual(1, len(summary_calls))
        self.assertTrue(summary_calls[0][0].startswith("subagent-"))
        self.assertEqual(1, len(end_scope_calls))

    def test_subagent_stops_before_request_when_budget_would_be_exceeded(self):
        client_obj = _FakeClient([])
        events = []

        def run_bash_impl(command: str):
            return "ok"

        globals_dict = self._base_globals(client_obj, run_bash_impl, events)
        globals_dict["subagent_token_budget_for_profile"] = lambda _agent_role: 1200
        globals_dict["observe_context_estimate"] = (
            lambda *_args, **_kwargs: {"input_estimate": 500}
        )
        run_subagent = _load_run_subagent_func(globals_dict)

        result = run_subagent("请执行任务", agent_type="Explore")

        self.assertIn("budget exceeded", result.lower())
        self.assertEqual(0, len(client_obj.messages.calls))

    def test_subagent_clamps_max_tokens_to_remaining_budget(self):
        client_obj = _FakeClient([_Response("end_turn", [_TextBlock("完成")])])
        events = []

        def run_bash_impl(command: str):
            return "ok"

        globals_dict = self._base_globals(client_obj, run_bash_impl, events)
        globals_dict["subagent_token_budget_for_profile"] = lambda _agent_role: 6800
        globals_dict["observe_context_estimate"] = (
            lambda *_args, **_kwargs: {"input_estimate": 0}
        )
        run_subagent = _load_run_subagent_func(globals_dict)

        run_subagent("请执行任务", agent_type="Explore")

        self.assertEqual(1, len(client_obj.messages.calls))
        self.assertEqual(6800, client_obj.messages.calls[0]["max_tokens"])

    def test_fixed_teammate_delegated_write_uses_member_write_gate(self):
        responses = [
            _Response("tool_use", [_ToolUseBlock("tool-1", "write_file", {"path": "chapters/ch2.md", "content": "x"})]),
            _Response("end_turn", [_TextBlock("完成")]),
        ]
        client_obj = _FakeClient(responses)
        events = []
        write_gate_calls = []

        class _TeamStub:
            config = {"team_name": "default"}

            @staticmethod
            def _write_file_for_member(name: str, path: str, content: str) -> str:
                write_gate_calls.append((name, path, content))
                return f"gated write {name}::{path}"

            @staticmethod
            def _edit_file_for_member(name: str, path: str, old_string: str, new_string: str, replace_all: bool = False) -> str:
                return "gated edit"

        globals_dict = self._base_globals(client_obj, lambda _cmd: "ok", events)
        globals_dict["_subagent_profile"] = lambda _agent_type: {
            "agent_role": "general-purpose",
            "prompt_name": "subagent_general",
            "tool_names": ["read_file", "write_file", "edit_file"],
        }
        globals_dict["is_fixed_teammate"] = lambda name: name == "plan_agent"
        globals_dict["TEAM"] = _TeamStub()

        def _unexpected_write(path: str, content: str):
            raise AssertionError("run_write should not be called for fixed teammate delegated writes")

        globals_dict["run_write"] = _unexpected_write
        run_subagent = _load_run_subagent_func(globals_dict)

        result = run_subagent("请执行任务", agent_type="general-purpose", caller_name="plan_agent")

        self.assertEqual("完成", result)
        self.assertEqual([("plan_agent", "chapters/ch2.md", "x")], write_gate_calls)


if __name__ == "__main__":
    unittest.main()
