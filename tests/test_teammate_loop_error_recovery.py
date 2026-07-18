import ast
import copy
import json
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


class _FakeBus:
    def __init__(self, inbox_sequences: list):
        self._inbox_sequences = list(inbox_sequences)
        self.sent = []

    def read_inbox(self, name: str):
        if self._inbox_sequences:
            return self._inbox_sequences.pop(0)
        return []

    def send(self, sender: str, to: str, content: str, msg_type: str = "message", extra: dict = None, msg_id: str = None):
        self.sent.append({
            "from": sender,
            "to": to,
            "content": content,
            "type": msg_type,
            "extra": extra or {},
            "msg_id": msg_id,
        })
        return f"Sent {msg_type} to {to} [msg_id={msg_id or 'fake'}]"


class _FakeTeammateSelf:
    def __init__(self, bus, dispatch_impl):
        self.config = {"team_name": "default"}
        self.bus = bus
        self._dispatch_impl = dispatch_impl
        self.status_transitions = []
        self.appended_history = []
        self._restart_counts = {}

    def _prompt_name_for(self, name: str) -> str:
        return "teammate"

    def tools_for_agent(self, name: str) -> list:
        return [{"name": "bash"}]

    def _set_status(self, name: str, status: str):
        self.status_transitions.append((name, status))

    def _dispatch_tool(self, name: str, tool_name: str, tool_input: dict) -> str:
        return self._dispatch_impl(name, tool_name, tool_input)

    def _find_auto_claim_task(self, name: str):
        return None

    def _append_member_history(self, name: str, messages: list):
        self.appended_history.extend(messages)

    def _check_exit_guards(self, *args, **kwargs):
        return False


class _FakeTodo:
    def __init__(self, has_open_items: bool):
        self._has_open_items = has_open_items

    def has_open_items(self, agent_name: str = "unknown") -> bool:
        return self._has_open_items


def _load_teammate_loop_func(globals_dict: dict):
    root = Path(__file__).resolve().parents[1]
    source = (root / "s_full.py").read_text(encoding="utf-8")
    module = ast.parse(source, filename="s_full.py")
    teammate_cls = next(
        node for node in module.body if isinstance(node, ast.ClassDef) and node.name == "TeammateManager"
    )
    loop_node = next(
        node for node in teammate_cls.body if isinstance(node, ast.FunctionDef) and node.name == "_loop"
    )
    fragment = ast.Module(body=[loop_node], type_ignores=[])
    code = compile(fragment, filename="s_full.py", mode="exec")
    namespace = dict(globals_dict)
    exec(code, namespace)
    return namespace["_loop"]


class TeammateLoopToolErrorRecoveryTests(unittest.TestCase):
    def _base_globals(self, client_obj, events: list):
        def _stream_messages_create(*, model, system, messages, tools, max_tokens, print_stream=True, agent=""):
            return client_obj.messages.create(model=model, system=system, messages=messages, tools=tools, max_tokens=max_tokens)
        return {
            "is_fixed_teammate": lambda _name: False,
            "build_agent_log_context": lambda *args, **kwargs: {"agent_name": "worker-1"},
            "log_event": lambda event, component, payload: events.append((event, component, payload)),
            "PROMPTS": types.SimpleNamespace(build=lambda *args, **kwargs: "teammate system prompt"),
            "client": client_obj,
            "MODEL": "test-model",
            "snapshot_usage": lambda _resp: {},
            "json": json,
            "time": __import__("time"),
            "uuid": __import__("uuid"),
            "traceback": __import__("traceback"),
            "run_with_timeout": lambda fn, **kwargs: fn(**kwargs),
            "POLL_INTERVAL": 0,
            "IDLE_TIMEOUT": 0,
            "TODO": _FakeTodo(False),
            "max_output_tokens_for_model": lambda _mid: 4096,
            "auto_compact": lambda msgs: msgs,
            "_get_novel_context": lambda: "",
            "TRACE": None,
            "stream_messages_create": _stream_messages_create,
            "_resolve_stream_enabled": lambda _name: False,
            "TOOLS": [{"name": "bash", "input_schema": {"properties": {}, "required": []}}],
        }

    def test_teammate_tool_error_is_returned_and_work_continues(self):
        responses = [
            _Response("tool_use", [_ToolUseBlock("tool-1", "bash", {"command": "bad"})]),
            _Response("end_turn", [_TextBlock("继续完成")]),
        ]
        client_obj = _FakeClient(responses)
        events = []
        call_count = {"n": 0}

        def dispatch_impl(_name, _tool_name, _tool_input):
            call_count["n"] += 1
            if call_count["n"] == 1:
                raise RuntimeError("boom")
            return "ok"

        bus = _FakeBus(
            [
                [],
                [],
                [{"type": "shutdown_request", "request_id": "req-1"}],
            ]
        )
        fake_self = _FakeTeammateSelf(bus, dispatch_impl)
        loop_func = _load_teammate_loop_func(self._base_globals(client_obj, events))

        loop_func(fake_self, "worker-1", "writer", "do work", False)

        self.assertEqual(2, len(client_obj.messages.calls))
        second_call_messages = client_obj.messages.calls[1]["messages"]
        tool_result_items = second_call_messages[-1]["content"]
        self.assertEqual(1, len(tool_result_items))
        self.assertEqual("tool_result", tool_result_items[0]["type"])
        self.assertEqual("tool-1", tool_result_items[0]["tool_use_id"])
        self.assertIn("Error: boom", tool_result_items[0]["content"])
        self.assertTrue(tool_result_items[0].get("is_error"))
        self.assertFalse(
            any(
                event_name == "agent_shutdown" and payload.get("reason") == "tool_error"
                for event_name, _component, payload in events
            )
        )

    def test_teammate_shutdown_after_more_than_five_tool_errors(self):
        responses = [
            _Response("tool_use", [_ToolUseBlock(f"tool-{idx}", "bash", {"command": f"cmd-{idx}"})])
            for idx in range(1, 7)
        ]
        client_obj = _FakeClient(responses)
        events = []

        def dispatch_impl(_name, _tool_name, _tool_input):
            raise RuntimeError("boom")

        bus = _FakeBus([[] for _ in range(10)])
        fake_self = _FakeTeammateSelf(bus, dispatch_impl)
        loop_func = _load_teammate_loop_func(self._base_globals(client_obj, events))

        loop_func(fake_self, "worker-1", "writer", "do work", False)

        self.assertEqual(6, len(client_obj.messages.calls))
        error_tool_logs = [
            payload
            for event_name, _component, payload in events
            if event_name == "tool_end" and payload.get("status") == "error"
        ]
        self.assertEqual(6, len(error_tool_logs))
        shutdown_events = [
            payload for event_name, _component, payload in events if event_name == "agent_shutdown"
        ]
        self.assertTrue(shutdown_events)
        self.assertEqual("tool_error_limit_exceeded", shutdown_events[-1]["reason"])
        lead_notifications = [m for m in bus.sent if m["to"] == "lead_agent" and m["from"] == "worker-1"]
        self.assertTrue(lead_notifications, "teammate should notify lead on fatal tool error exit")
        last_notification = json.loads(lead_notifications[-1]["content"])
        self.assertEqual(last_notification["type"], "teammate_exit")
        self.assertEqual(last_notification["reason"], "tool_error_limit_exceeded")

    def test_teammate_gets_todo_reminder_after_five_tool_rounds_without_update(self):
        responses = [
            _Response("tool_use", [_ToolUseBlock("tool-1", "bash", {"command": "step-1"})]),
            _Response("tool_use", [_ToolUseBlock("tool-2", "bash", {"command": "step-2"})]),
            _Response("tool_use", [_ToolUseBlock("tool-3", "bash", {"command": "step-3"})]),
            _Response("tool_use", [_ToolUseBlock("tool-4", "bash", {"command": "step-4"})]),
            _Response("tool_use", [_ToolUseBlock("tool-5", "bash", {"command": "step-5"})]),
            _Response("end_turn", [_TextBlock("完成")]),
        ]
        client_obj = _FakeClient(responses)
        events = []

        def dispatch_impl(_name, _tool_name, _tool_input):
            return "ok"

        bus = _FakeBus(
            [
                [],
                [],
                [],
                [],
                [],
                [],
                [{"type": "shutdown_request", "request_id": "req-1"}],
            ]
        )
        fake_self = _FakeTeammateSelf(bus, dispatch_impl)
        globals_dict = self._base_globals(client_obj, events)
        globals_dict["TODO"] = _FakeTodo(True)
        loop_func = _load_teammate_loop_func(globals_dict)

        loop_func(fake_self, "worker-1", "writer", "do work", False)

        self.assertEqual(6, len(client_obj.messages.calls))
        sixth_call_messages = client_obj.messages.calls[5]["messages"]
        reminder_payload = sixth_call_messages[-1]["content"]
        self.assertTrue(
            any(item.get("type") == "text" and "Update your todos" in item.get("text", "") for item in reminder_payload),
            reminder_payload,
        )
        self.assertTrue(any(event_name == "todo_reminder" for event_name, _component, _payload in events))

    def test_teammate_loop_uses_current_model_id_when_available(self):
        model_state = {"id": "model-a"}

        def run_once(expected_model: str):
            responses = [_Response("end_turn", [_TextBlock("完成")])]
            client_obj = _FakeClient(responses)
            events = []

            def dispatch_impl(_name, _tool_name, _tool_input):
                return "ok"

            bus = _FakeBus([[], [{"type": "shutdown_request", "request_id": "req-1"}]])
            fake_self = _FakeTeammateSelf(bus, dispatch_impl)
            globals_dict = self._base_globals(client_obj, events)
            globals_dict["current_model_id"] = lambda: model_state["id"]
            loop_func = _load_teammate_loop_func(globals_dict)

            loop_func(fake_self, "worker-1", "writer", "do work", False)

            self.assertEqual(expected_model, client_obj.messages.calls[0]["model"])

        run_once("model-a")
        model_state["id"] = "model-b"
        run_once("model-b")

    def test_teammate_loop_emits_token_summary_when_work_segment_ends(self):
        responses = [_Response("end_turn", [_TextBlock("完成")])]
        client_obj = _FakeClient(responses)
        events = []
        summary_calls = []
        end_scope_calls = []

        def dispatch_impl(_name, _tool_name, _tool_input):
            return "ok"

        bus = _FakeBus([[], [{"type": "shutdown_request", "request_id": "req-1"}]])
        fake_self = _FakeTeammateSelf(bus, dispatch_impl)
        globals_dict = self._base_globals(client_obj, events)
        globals_dict["begin_usage_scope"] = lambda _agent: {"agent": "worker-1"}
        globals_dict["emit_token_summary"] = (
            lambda agent, model_id, scope=None: summary_calls.append((agent, model_id, scope))
        )
        globals_dict["end_usage_scope"] = lambda scope: end_scope_calls.append(scope)
        loop_func = _load_teammate_loop_func(globals_dict)

        loop_func(fake_self, "worker-1", "writer", "do work", False)

        self.assertGreaterEqual(len(summary_calls), 1)
        self.assertEqual("worker-1", summary_calls[0][0])
        self.assertGreaterEqual(len(end_scope_calls), 1)


if __name__ == "__main__":
    unittest.main()
