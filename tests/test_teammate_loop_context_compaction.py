import ast
import copy
import json
import types
import unittest
from pathlib import Path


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

    def read_inbox(self, _name: str):
        if self._inbox_sequences:
            return self._inbox_sequences.pop(0)
        return []

    def send(self, sender: str, to: str, content: str, msg_type: str = "message", extra: dict = None, msg_id: str = None):
        self.sent.append({"from": sender, "to": to, "content": content, "type": msg_type})
        return f"Sent {msg_type} to {to} [msg_id={msg_id or 'fake'}]"


class _FakeTeammateSelf:
    def __init__(self, bus):
        self.config = {"team_name": "default"}
        self.bus = bus
        self.status_transitions = []
        self._restart_counts = {}
        self.appended_history = []

    def _prompt_name_for(self, _name: str) -> str:
        return "teammate"

    def tools_for_agent(self, _name: str) -> list:
        return [{"name": "read_file"}]

    def _set_status(self, name: str, status: str):
        self.status_transitions.append((name, status))

    def _dispatch_tool(self, _name: str, _tool_name: str, _tool_input: dict) -> str:
        return "ok"

    def _find_auto_claim_task(self, _name: str):
        return None

    def _append_member_history(self, name: str, messages: list):
        self.appended_history.extend(messages)

    def _check_exit_guards(self, *args, **kwargs):
        return False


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


class TeammateLoopContextCompactionTests(unittest.TestCase):
    def _base_globals(self, client_obj, events: list):
        return {
            "is_fixed_teammate": lambda _name: True,
            "build_agent_log_context": lambda *args, **kwargs: {"agent_name": "writer-1"},
            "log_event": lambda event, component, payload: events.append((event, component, payload)),
            "PROMPTS": types.SimpleNamespace(build=lambda *args, **kwargs: "teammate system prompt"),
            "client": client_obj,
            "MODEL": "test-model",
            "snapshot_usage": lambda _resp: {},
            "json": json,
            "time": __import__("time"),
            "uuid": __import__("uuid"),
            "traceback": __import__("traceback"),
            "_get_novel_context": lambda: "",
            "POLL_INTERVAL": 0,
            "IDLE_TIMEOUT": 0,
            "TODO": types.SimpleNamespace(has_open_items=lambda agent_name="unknown": False),
            "begin_usage_scope": lambda _agent: {"agent": "writer-1"},
            "end_usage_scope": lambda _scope: None,
            "emit_token_summary": lambda *_args, **_kwargs: None,
            "observe_context_estimate": lambda _agent, _model_id, payload, _max_tokens, scope=None: {"payload_units": 1},
            "observe_context_actual": lambda *_args, **_kwargs: {},
            "emit_progress": lambda *args, **kwargs: True,
            "max_output_tokens_for_model": lambda _mid: 4096,
            "stream_messages_create": lambda **kwargs: client_obj.messages.create(**{k: v for k, v in kwargs.items() if k != "print_stream" and k != "agent"}),
            "_resolve_stream_enabled": lambda _name: False,
            "TOOLS": [{"name": "read_file", "input_schema": {"properties": {}, "required": []}}],
            "TRACE": None,
        }

    def test_fixed_teammate_applies_rule_compaction_before_model_call(self):
        responses = [_Response("end_turn", [_TextBlock("完成")])]
        client_obj = _FakeClient(responses)
        events = []
        bus = _FakeBus([[], [{"type": "shutdown_request", "request_id": "req-1"}]])
        fake_self = _FakeTeammateSelf(bus)
        globals_dict = self._base_globals(client_obj, events)
        globals_dict["plan_context_compaction"] = lambda **_kwargs: (
            types.SimpleNamespace(
                tier=2,
                projected_ratio=0.81,
                estimated_input_tokens=120000,
                context_window=200000,
            ),
            {"input_estimate": 120000},
        )
        globals_dict["rule_compact_messages"] = lambda messages, **_kwargs: types.SimpleNamespace(
            messages=[{"role": "user", "content": "[compacted]"}],
            changed=True,
            tier=2,
            stats={"graph_evidence_preserved": 1},
            error=None,
        )

        loop_func = _load_teammate_loop_func(globals_dict)
        loop_func(fake_self, "writer-1", "writer", "do work", False)

        self.assertEqual("[compacted]", client_obj.messages.calls[0]["messages"][0]["content"])
        compaction_events = [payload for event, _component, payload in events if event == "context_compaction"]
        self.assertEqual(1, len(compaction_events))
        self.assertEqual(2, compaction_events[0]["tier"])
        self.assertFalse(compaction_events[0]["summary_called"])

    def test_fixed_teammate_uses_auto_compact_when_tier3_is_requested(self):
        responses = [_Response("end_turn", [_TextBlock("完成")])]
        client_obj = _FakeClient(responses)
        events = []
        bus = _FakeBus([[], [{"type": "shutdown_request", "request_id": "req-1"}]])
        fake_self = _FakeTeammateSelf(bus)
        globals_dict = self._base_globals(client_obj, events)
        globals_dict["auto_compact"] = lambda messages, **_kwargs: [
            {"role": "user", "content": "<compressed_context>handoff</compressed_context>"}
        ]
        globals_dict["plan_context_compaction"] = lambda **_kwargs: (
            types.SimpleNamespace(
                tier=3,
                projected_ratio=0.97,
                estimated_input_tokens=180000,
                context_window=200000,
            ),
            {"input_estimate": 180000},
        )
        globals_dict["rule_compact_messages"] = lambda messages, **_kwargs: types.SimpleNamespace(
            messages=list(messages),
            changed=False,
            tier=2,
            stats={},
            error=None,
        )

        loop_func = _load_teammate_loop_func(globals_dict)
        loop_func(fake_self, "writer-1", "writer", "do work", False)

        self.assertEqual(
            "<compressed_context>handoff</compressed_context>",
            client_obj.messages.calls[0]["messages"][0]["content"],
        )
        compaction_events = [payload for event, _component, payload in events if event == "context_compaction"]
        self.assertEqual(1, len(compaction_events))
        self.assertEqual(3, compaction_events[0]["tier"])
        self.assertTrue(compaction_events[0]["summary_called"])


if __name__ == "__main__":
    unittest.main()
