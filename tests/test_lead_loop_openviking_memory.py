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


class _FakeMemoryRuntime:
    def __init__(self, result: dict):
        self.result = dict(result)
        self.prepare_calls = []
        self.used_calls = []

    def prepare_turn(self, query: str):
        self.prepare_calls.append(query)
        return dict(self.result)

    def record_used(self, contexts):
        self.used_calls.append(list(contexts))
        return {"ok": True, "contexts": list(contexts)}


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


def _prepare_memory_block_impl(memory_runtime, turn_query_text: str) -> str:
    if memory_runtime is None or not turn_query_text:
        return ""
    memory_result = memory_runtime.prepare_turn(turn_query_text)
    if memory_result.get("ok"):
        search_result = dict(memory_result.get("result") or {})
        memory_block = str(memory_result.get("memory_block") or "")
        injected_contexts = list(search_result.get("memories") or memory_result.get("used_contexts") or [])
        if injected_contexts and hasattr(memory_runtime, "record_used"):
            memory_runtime.record_used(injected_contexts)
        return memory_block
    return ""


class LeadLoopOpenVikingMemoryTests(unittest.TestCase):
    def _base_globals(self, client_obj, memory_runtime):
        return {
            "_callable_or_default": lambda c, d: c if callable(c) else d,
            "_resolve_turn_query_text": lambda msgs, q: str(q or "").strip() or next(
                (str(m.get("content", "")).strip() for m in reversed(msgs) if m.get("role") == "user" and isinstance(m.get("content"), str) and m.get("content", "").strip()), ""
            ),
            "_prepare_turn_memory_block": lambda rt, qt: _prepare_memory_block_impl(rt, qt),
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
            "lead_tools": lambda: [{"name": "noop"}],
            "log_event": lambda *_args, **_kwargs: None,
            "client": client_obj,
            "MODEL": "test-model",
            "snapshot_usage": lambda _resp: {},
            "HOOKS": types.SimpleNamespace(run_hooks=lambda _event, _ctx: {"messages": []}),
            "TOOL_HANDLERS": {"noop": lambda **_kw: "done"},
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
                    tier=0,
                    projected_ratio=0.20,
                    estimated_input_tokens=1000,
                    context_window=200000,
                ),
                {"input_estimate": 1000},
            ),
            "rule_compact_messages": lambda messages, **_kwargs: types.SimpleNamespace(
                messages=list(messages),
                changed=False,
                tier=0,
                stats={},
                error=None,
            ),
            "emit_progress": lambda *_args, **_kwargs: True,
            "MEMORY_RUNTIME": memory_runtime,
        }

    def test_lead_loop_injects_openviking_memory_once_per_user_request(self):
        responses = [
            _Response("tool_use", [_ToolUseBlock("tool-1", "noop", {})]),
            _Response("end_turn", [_TextBlock("完成")]),
        ]
        client_obj = _FakeClient(responses)
        memory_runtime = _FakeMemoryRuntime(
            {
                "ok": True,
                "memory_block": "<openviking_memory>\n1. uri=viking://user/memories/x\n</openviking_memory>",
                "used_contexts": ["viking://user/memories/x"],
            }
        )

        loop_func = _load_agent_loop_func(self._base_globals(client_obj, memory_runtime))
        loop_func([{"role": "user", "content": "回忆一下主角的旧秘密"}])

        self.assertEqual(["回忆一下主角的旧秘密"], memory_runtime.prepare_calls)
        self.assertEqual([["viking://user/memories/x"]], memory_runtime.used_calls)
        self.assertEqual(2, len(client_obj.messages.calls))
        self.assertIn("<openviking_memory>", client_obj.messages.calls[0]["system"])
        self.assertIn("<openviking_memory>", client_obj.messages.calls[1]["system"])

    def test_lead_loop_skips_injection_when_memory_runtime_returns_empty(self):
        responses = [_Response("end_turn", [_TextBlock("完成")])]
        client_obj = _FakeClient(responses)
        memory_runtime = _FakeMemoryRuntime({"ok": False, "memory_block": "", "used_contexts": []})

        loop_func = _load_agent_loop_func(self._base_globals(client_obj, memory_runtime))
        loop_func([{"role": "user", "content": "hello"}])

        self.assertEqual(["hello"], memory_runtime.prepare_calls)
        self.assertEqual([], memory_runtime.used_calls)
        self.assertEqual("lead system prompt", client_obj.messages.calls[0]["system"])


if __name__ == "__main__":
    unittest.main()
