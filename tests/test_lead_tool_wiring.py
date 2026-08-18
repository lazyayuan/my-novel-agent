"""lead 工具接线回归测试。

lead 循环已迁移到 AgentLoop.run（novel_agent.agent_loop 内 _model_call / _dispatch /
_on_round_end 三个闭包），旧版基于仓库根 novel_agent.py 源码文本的断言全部腐烂。
本文件改为对已安装的 my_novel_agent.novel_agent 做行为断言与内省：

- lead 循环行为：harness 与 tests/test_subagent_error_recovery.py 同构——
  mock.patch.dict(novel_agent.__dict__, {...}) 替换模块级依赖，fake 响应为骨架契约
  形态（属性对象 + dict 化 content 块 + dict usage）。
- 工具表 / schema / handler 接线：直接内省 novel_agent.TOOLS / TOOL_HANDLERS /
  lead_tools() 等真实对象。
- teammate 循环尚未迁移，其源码片段断言改用 inspect.getsource。
"""
import inspect
import types
import unittest
from unittest import mock

from my_novel_agent import novel_agent
from my_novel_agent.mcp_runtime import MCPRuntime
from my_novel_agent.teammate_policy import is_fixed_teammate, lead_tool_names


def _tool_schema(name: str) -> dict:
    return next(tool for tool in novel_agent.TOOLS if tool["name"] == name)


class _FakeResponse:
    """骨架契约响应：属性访问 + dict 块 + dict usage。"""

    def __init__(self, stop_reason="end_turn", content=None, usage=None):
        self.stop_reason = stop_reason
        self.content = content if content is not None else [{"type": "text", "text": "done"}]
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


class LeadLoopBehaviorTests(unittest.TestCase):
    """lead 循环迁移到 AgentLoop.run 后的工具接线行为测试。"""

    def setUp(self):
        self.events = []

        def _log_event(event, component, payload):
            self.events.append((event, component, payload))

        self.stream = _FakeStream([_FakeResponse()])
        self.patches = {
            "stream_messages_create": self.stream,
            "PROMPTS": types.SimpleNamespace(build=lambda *a, **k: "lead system prompt"),
            "TEAM": types.SimpleNamespace(config={"team_name": "default"}),
            "BG": types.SimpleNamespace(drain=lambda: []),
            "BUS": types.SimpleNamespace(read_inbox=lambda agent: []),
            "HOOKS": types.SimpleNamespace(
                run_hooks=lambda *a, **k: {"blocked": False, "messages": []}
            ),
            "TODO": types.SimpleNamespace(has_open_items=lambda **k: False),
            "TRACE": None,
            "MCP_RUNTIME": None,
            "MEMORY_RUNTIME": None,
            "PROGRESS": None,
            "rule_compact_messages": None,
            "log_event": _log_event,
            "current_model_id": lambda: "test-model",
            "max_output_tokens_for_model": lambda model: 16000,
            "context_window_for_model": lambda model: 100000,
            "plan_context_compaction": lambda **kw: ({"tier": 0}, {}),
            "observe_context_estimate": lambda *a, **k: {"input_estimate": 10, "payload_units": 1},
            "observe_context_actual": lambda *a, **k: None,
            "emit_token_summary": lambda *a, **k: None,
            "emit_progress": lambda *a, **k: False,
            "begin_usage_scope": lambda agent: {"agent": agent},
            "end_usage_scope": lambda scope: None,
            "snapshot_usage": lambda resp: dict(getattr(resp, "usage", None) or {}),
            "summarize_log_value": lambda value: {"preview": str(value)[:50]},
            "tool_output_log_fields": lambda name, output, status: {"output": str(output)[:100]},
            "_resolve_stream_enabled": lambda agent: False,
            "should_inject_polling_guard": lambda window, threshold=3: False,
        }

    def _run(self, messages=None):
        messages = messages if messages is not None else [{"role": "user", "content": "请推进第三章"}]
        with mock.patch.dict(novel_agent.__dict__, self.patches):
            novel_agent.agent_loop(messages)
        return messages

    def _events(self, name):
        return [(e, c, p) for (e, c, p) in self.events if e == name]

    def test_lead_model_call_passes_lead_tools_return_value_to_stream(self):
        """lead 模型调用的 tools 直接取 lead_tools() 返回值（非全局 TOOLS）。"""
        sentinel = [{"name": "sentinel_tool", "input_schema": {"type": "object", "properties": {}}}]
        self.patches["lead_tools"] = lambda: sentinel

        self._run()

        self.assertEqual(1, len(self.stream.calls))
        self.assertIs(sentinel, self.stream.calls[0]["tools"])
        self.assertEqual("test-model", self.stream.calls[0]["model"])
        model_requests = self._events("model_request")
        self.assertEqual(1, len(model_requests))
        self.assertEqual(len(sentinel), model_requests[0][2]["tool_count"])
        turn_complete = self._events("turn_complete")
        self.assertEqual(1, len(turn_complete))
        self.assertEqual("end_turn", turn_complete[0][2]["stop_reason"])

    def test_lead_idle_tool_ends_turn_without_second_request(self):
        """lead 调用 idle 立即结束 turn：turn_complete 标记 idle，且不发第二轮请求。"""
        # 用真实 lead_tools()，顺带验证 lead 工具表真的含 idle schema
        self.patches["lead_tools"] = novel_agent.lead_tools
        self.stream = _FakeStream([
            _FakeResponse("tool_use", [_tool_use("idle", {}, tool_id="t-idle")]),
        ])
        self.patches["stream_messages_create"] = self.stream

        messages = self._run()

        self.assertEqual(1, len(self.stream.calls))
        self.assertIn("idle", {t["name"] for t in self.stream.calls[0]["tools"]})
        turn_complete = self._events("turn_complete")
        self.assertEqual(1, len(turn_complete))
        self.assertEqual({"stop_reason": "idle", "via_tool": "idle"}, turn_complete[0][2])
        # idle 结果落盘到 messages（control_stop 路径），之后没有新请求
        last = messages[-1]
        self.assertEqual("user", last["role"])
        tool_results = [b for b in last["content"] if b.get("type") == "tool_result"]
        self.assertEqual(1, len(tool_results))
        self.assertIn("Lead entered idle", tool_results[0]["content"])


class LeadToolWiringTests(unittest.TestCase):
    """lead 工具表 / schema / handler 接线：对导入的 novel_agent 做行为与内省断言。"""

    def test_lead_tool_names_include_idle_and_restart(self):
        names = lead_tool_names()
        self.assertIn("idle", names)
        self.assertIn("shutdown_request", names)
        self.assertIn("restart_teammate", names)

    def test_lead_tool_table_is_narrowed_and_includes_idle(self):
        """lead 工具表是 TOOLS 的真子集：含 idle，无直写与原始 Cypher。"""
        with mock.patch.dict(novel_agent.__dict__, {"MCP_RUNTIME": None}):
            tools = novel_agent.lead_tools()
        names = {t["name"] for t in tools}
        self.assertIn("idle", names)
        self.assertIn("shutdown_request", names)
        self.assertIn("restart_teammate", names)
        self.assertNotIn("write_file", names)
        self.assertNotIn("graph_read_cypher", names)
        self.assertLess(names, {t["name"] for t in novel_agent.TOOLS})

    def test_generic_teammate_default_tools_include_task(self):
        """通用队友默认工具表含 task/ask_user（teammate 循环未迁移，直接调方法）。"""
        names = novel_agent.TeammateManager._default_tool_names(object())
        self.assertIn("task", names)
        self.assertIn("ask_user", names)

    def test_teammate_dispatch_threads_caller_identity(self):
        """teammate 派发 task/ask_user 时透传调用方身份（源码片段仍存在）。"""
        source = inspect.getsource(novel_agent.TeammateManager._dispatch_tool)
        self.assertIn('if tool_name == "task":', source)
        self.assertIn("caller_name=name", source)
        self.assertIn('if tool_name == "ask_user":', source)

    def test_graph_agent_is_fixed_teammate_not_subagent_profile(self):
        """graph_agent 是固定队友，不是子代理 profile。"""
        self.assertTrue(is_fixed_teammate("graph_agent"))
        # 未知 agent_type 回退到 Explore，不存在 graph_explorer 专属 profile
        self.assertEqual("subagent_explore", novel_agent._subagent_profile("graph_explorer")["prompt_name"])
        self.assertFalse(hasattr(novel_agent, "GRAPH_EXPLORER"))

    def test_non_graph_subagent_profiles_exclude_bash(self):
        for agent_type in ("Explore", "general-purpose"):
            profile = novel_agent._subagent_profile(agent_type)
            self.assertNotIn("bash", profile["tool_names"], agent_type)

    def test_graph_explorer_tools_are_not_exposed_in_global_tools_list(self):
        names = {t["name"] for t in novel_agent.TOOLS}
        self.assertIn("ask_user", names)
        self.assertIn("graph_read_cypher", names)
        for banned in ("get_graph_contract", "get_graph_context", "lookup_graph"):
            self.assertNotIn(banned, names)

    def test_mcp_tools_are_dynamic_role_scoped_tools(self):
        """MCP 工具按角色动态注入，不静态挂在 TOOLS 上。"""
        self.assertIsInstance(novel_agent.MCP_RUNTIME, MCPRuntime)
        for tool in novel_agent.TOOLS:
            self.assertFalse(tool["name"].startswith("mcp__"), tool["name"])
        # lead_tools() 按 "lead" 角色动态扩展 MCP 工具
        calls = []

        class _FakeMCP:
            def tools_for_agent(self, agent_name):
                calls.append(agent_name)
                return [{"name": f"mcp__fake__{agent_name}", "input_schema": {}}]

        with mock.patch.dict(novel_agent.__dict__, {"MCP_RUNTIME": _FakeMCP()}):
            tools = novel_agent.lead_tools()
        self.assertIn("mcp__fake__lead", {t["name"] for t in tools})
        self.assertIn("lead", calls)
        # lead / teammate 派发都接线了 MCP call_tool
        self.assertIn("MCP_RUNTIME.call_tool(", inspect.getsource(novel_agent.agent_loop))
        self.assertIn("MCP_RUNTIME.call_tool(", inspect.getsource(novel_agent.TeammateManager._dispatch_tool))

    def test_resolve_character_ids_schema_is_registered(self):
        schema = _tool_schema("resolve_character_ids")
        self.assertIn("names", schema["input_schema"]["properties"])
        self.assertEqual(["names"], schema["input_schema"]["required"])

    def test_get_character_cards_schema_is_minimal(self):
        schema = _tool_schema("get_character_cards")
        props = schema["input_schema"]["properties"]
        self.assertIn("character_ids", props)
        self.assertEqual(["character_ids"], schema["input_schema"]["required"])
        for banned in (
            "current_chapter", "current_volume", "chapter_outline", "ledger_brief",
            "graph_context", "dark_vector_activation", "include_dark_vectors",
        ):
            self.assertNotIn(banned, props)

    def test_high_frequency_tools_have_parameter_descriptions(self):
        expected = {
            "read_file": ["path", "limit"],
            "write_file": ["path", "content"],
            "get_ledger_brief": ["current_chapter", "ledger_types", "include_locked"],
            "resolve_character_ids": ["names"],
            "get_character_cards": ["character_ids"],
            "ask_user": ["question", "context", "options"],
            "task_create": ["chapter_id", "tasks"],
            "task_get": ["task_id"],
            "task_update": ["task_id", "status", "add_blocked_by", "remove_blocked_by"],
            "send_message": ["to", "content", "msg_type"],
            "shift_story_date": ["base_date", "offset_days", "day_part"],
            "compare_story_time": ["a", "b"],
            "calculate": ["expression"],
        }
        for tool_name, params in expected.items():
            props = _tool_schema(tool_name)["input_schema"]["properties"]
            for param in params:
                self.assertIn(param, props, f"{tool_name}.{param} missing")
                self.assertIn("description", props[param], f"{tool_name}.{param} missing description")
        # task_create 批量条目字段（嵌套在 tasks.items 下）同样需要描述
        item_props = _tool_schema("task_create")["input_schema"]["properties"]["tasks"]["items"]["properties"]
        for param in ("subject", "context", "owner", "blocked_by_ref"):
            self.assertIn("description", item_props[param], f"task_create.tasks.{param} missing description")

    def test_file_tools_validate_paths_against_prompt_source_rules(self):
        """read/write 工具走 check_permission 闸门：拒绝时返回错误且不落盘。"""
        calls = []

        def fake_check_permission(config, role, action, target, workdir):
            calls.append((role, action))
            return types.SimpleNamespace(allowed=False, reason="denied-by-test")

        with mock.patch.dict(novel_agent.__dict__, {"check_permission": fake_check_permission}):
            read_out = novel_agent.run_read("chapters/chapter_1.md", role="lead")
            write_out = novel_agent.run_write("chapters/chapter_1.md", "x", role="lead")

        self.assertIn("denied-by-test", read_out)
        self.assertIn("denied-by-test", write_out)
        self.assertIn(("lead", "read"), calls)
        self.assertIn(("lead", "write"), calls)

    def test_task_create_schema_requires_chapter_id(self):
        schema = _tool_schema("task_create")
        self.assertEqual(["chapter_id", "tasks"], schema["input_schema"]["required"])
        item_props = schema["input_schema"]["properties"]["tasks"]["items"]["properties"]
        self.assertIn("blocked_by_ref", item_props)

    def test_task_create_handler_uses_guard_function(self):
        self.assertIs(novel_agent.TOOL_HANDLERS["task_create"], novel_agent._task_create_with_guard)

    def test_finalize_apply_only_no_chapter_done(self):
        """REPL finalization 命令只保留 /finalize_apply，旧命令一律不处理。"""
        for legacy in ("/chapter_done", "/finalize_retry_graph", "/finalize_skip"):
            self.assertIsNone(novel_agent._handle_repl_finalization_commands(legacy, "", []), legacy)

        applied = []
        cleared = []

        def fake_apply_all(domain, ledger_apply=None, card_apply=None, graph_apply=None):
            applied.append((domain, graph_apply))
            return {"ok": True, "applied": [], "errors": []}

        fake_fin = types.SimpleNamespace(
            has_pending_actions=lambda: True,
            load_plan=lambda: {"chapter_id": "CH-001"},
            apply_all=fake_apply_all,
            clear_all=lambda: cleared.append(True),
        )
        quiet = {"FINALIZATION": fake_fin, "safe_print_text": lambda text: None, "log_event": lambda *a: None}
        with mock.patch.dict(novel_agent.__dict__, quiet):
            result = novel_agent._handle_repl_finalization_commands("/finalize_apply", "", [])

        self.assertEqual("continue", result)
        self.assertEqual(["ledger", "cards", "graph"], [domain for domain, _ in applied])
        self.assertTrue(all(graph_apply is novel_agent.apply_graph_actions for _, graph_apply in applied))
        self.assertEqual([True], cleared)

        # 无待落盘内容时提示并结束
        quiet["FINALIZATION"] = types.SimpleNamespace(has_pending_actions=lambda: False)
        with mock.patch.dict(novel_agent.__dict__, quiet):
            self.assertEqual("continue", novel_agent._handle_repl_finalization_commands("/finalize_apply", "", []))


if __name__ == "__main__":
    unittest.main()
