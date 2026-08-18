import json
import tempfile
import unittest
from pathlib import Path

from my_novel_agent.prompt_runtime import DYNAMIC_BOUNDARY
from my_novel_agent.prompt_runtime import PromptRuntime
from my_novel_agent.prompt_runtime import PromptRuntimeError
from my_novel_agent.permissions import load_permissions
from my_novel_agent.teammate_policy import lead_tool_names
import my_novel_agent.prompt_runtime as _prompt_runtime_mod

# 迁移后 prompts 仅作为包内资源存在（src/my_novel_agent/prompts/）
_PACKAGE_PROMPTS_DIR = Path(_prompt_runtime_mod.__file__).resolve().parent / "prompts"


class PromptRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)
        (self.root / "prompts" / "agents").mkdir(parents=True, exist_ok=True)
        (self.root / "prompts" / "sections").mkdir(parents=True, exist_ok=True)

    def write_agent(self, name: str, text: str):
        (self.root / "prompts" / "agents" / f"{name}.md").write_text(text, encoding="utf-8")

    def write_section(self, name: str, text: str):
        (self.root / "prompts" / "sections" / f"{name}.md").write_text(text, encoding="utf-8")

    def make_runtime(self, tools=None, skills=None):
        tools = tools if tools is not None else []
        skills = skills if skills is not None else []
        return PromptRuntime(
            workdir=self.root,
            model="test-model",
            tools_provider=lambda: tools,
            skills_provider=lambda: skills,
        )

    def test_ordered_section_assembly(self):
        self.write_section("core", "CORE {{workdir}}")
        self.write_section("rules", "RULES")
        self.write_agent(
            "lead",
            """---
name: lead
sections: [core, rules]
dynamic: [runtime_context]
---
BODY {{agent_name}} {{agent_role}}
""",
        )
        runtime = self.make_runtime()

        prompt = runtime.build("lead", agent_name="lead", agent_role="planner", team_name="alpha")
        self.assertLess(prompt.index("BODY"), prompt.index("CORE"))
        self.assertLess(prompt.index("CORE"), prompt.index("RULES"))
        self.assertIn(DYNAMIC_BOUNDARY, prompt)
        self.assertIn("Role: planner", prompt)

    def test_dynamic_sections_include_tools_and_skills(self):
        self.write_section("core", "CORE")
        self.write_agent(
            "lead",
            """---
name: lead
sections: [core]
dynamic: [tools, skills, runtime_context]
---
BODY
""",
        )
        runtime = self.make_runtime(
            tools=[
                {
                    "name": "bash",
                    "description": "Run shell command.",
                    "input_schema": {"properties": {"command": {"type": "string"}}},
                }
            ],
            skills=[{"name": "ledger", "description": "Ledger helper"}],
        )

        prompt = runtime.build("lead", agent_name="lead", agent_role="lead", team_name="team-x")
        self.assertIn("bash(command): Run shell command.", prompt)
        self.assertIn("- ledger: Ledger helper", prompt)
        self.assertIn("Team: team-x", prompt)

    def test_tools_provider_can_use_runtime_context(self):
        self.write_section("core", "CORE")
        self.write_agent(
            "plan_agent",
            """---
name: plan_agent
sections: [core]
dynamic: [tools]
---
BODY
""",
        )
        runtime = PromptRuntime(
            workdir=self.root,
            model="test-model",
            tools_provider=lambda ctx: [
                {
                    "name": f"{ctx.get('agent_name', 'unknown')}_tool",
                    "description": "Context tool.",
                    "input_schema": {"properties": {}},
                }
            ],
            skills_provider=lambda: [],
        )

        prompt = runtime.build("plan_agent", agent_name="plan_agent")
        self.assertIn("plan_agent_tool()", prompt)

    def test_runtime_context_uses_current_model_provider(self):
        self.write_section("core", "CORE")
        self.write_agent(
            "lead",
            """---
name: lead
sections: [core]
dynamic: [runtime_context]
---
BODY
""",
        )
        state = {"model": "model-a"}
        runtime = PromptRuntime(
            workdir=self.root,
            model_provider=lambda: state["model"],
            tools_provider=lambda: [],
            skills_provider=lambda: [],
        )

        first = runtime.build("lead", agent_name="lead")
        self.assertIn("Model: model-a", first)

        state["model"] = "model-b"
        second = runtime.build("lead", agent_name="lead")
        self.assertIn("Model: model-b", second)

    def test_permissions_section_rendered_when_config_provided(self):
        self.write_section("core", "CORE")
        self.write_agent(
            "lead",
            """---
name: lead
sections: [core]
dynamic: [permissions]
---
BODY
""",
        )
        (self.root / "config").mkdir(parents=True, exist_ok=True)
        (self.root / "config" / "permissions.json").write_text(
            json.dumps({
                "global": {
                    "read_allow": [{"pattern": "chapters/*.md"}],
                    "read_deny": [],
                    "write_allow": [],
                    "write_deny": [],
                },
                "roles": {"lead": {"read_allow": [], "read_deny": [], "write_allow": [], "write_deny": []}},
            }),
            encoding="utf-8",
        )
        perms = load_permissions(self.root)
        runtime = PromptRuntime(
            workdir=self.root,
            model="test-model",
            tools_provider=lambda: [],
            skills_provider=lambda: [],
            permissions_config=perms,
        )

        prompt = runtime.build("lead", agent_name="lead")
        self.assertIn("Permissions for lead", prompt)
        # 应显示生效结果，不显示原始 allow/deny 分类
        self.assertNotIn("read_allow", prompt)
        self.assertNotIn("read_deny", prompt)
        # 应显示实际可读
        self.assertIn("可读", prompt)
        self.assertIn("chapters/*.md", prompt)

    def test_permissions_deny_overrides_allow_in_prompt(self):
        """deny 规则应覆盖 allow，在提示词中不显示为可读。"""
        self.write_section("core", "CORE")
        self.write_agent(
            "lead",
            """---
name: lead
sections: [core]
dynamic: [permissions]
---
BODY
""",
        )
        (self.root / "config").mkdir(parents=True, exist_ok=True)
        (self.root / "config" / "permissions.json").write_text(
            json.dumps({
                "global": {
                    "read_allow": [
                        {"pattern": "chapters/*.md"},
                        {"pattern": "planning/outlines/global.md"},
                    ],
                    "read_deny": [
                        {"pattern": "planning/outlines/global.md", "reason": "已在系统提示中"},
                    ],
                    "write_allow": [],
                    "write_deny": [],
                },
                "roles": {"lead": {"read_allow": [], "read_deny": [], "write_allow": [], "write_deny": []}},
            }),
            encoding="utf-8",
        )
        perms = load_permissions(self.root)
        runtime = PromptRuntime(
            workdir=self.root,
            model="test-model",
            tools_provider=lambda: [],
            skills_provider=lambda: [],
            permissions_config=perms,
        )

        prompt = runtime.build("lead", agent_name="lead")
        # global.md 在 allow 和 deny 中都出现，deny 胜出，不应出现在可读列表
        self.assertIn("chapters/*.md", prompt)
        # 不再渲染"不可读"section，deny 的 pattern 不应出现在提示词中
        self.assertNotIn("不可读", prompt)
        self.assertNotIn("planning/outlines/global.md", prompt)

    def test_permissions_dot_pattern_renders_as_all_paths(self):
        """write_allow: "." 应渲染为"全部路径"而非一个点。"""
        self.write_section("core", "CORE")
        self.write_agent(
            "plan_agent",
            """---
name: plan_agent
sections: [core]
dynamic: [permissions]
---
BODY
""",
        )
        (self.root / "config").mkdir(parents=True, exist_ok=True)
        (self.root / "config" / "permissions.json").write_text(
            json.dumps({
                "global": {"read_allow": [], "read_deny": [], "write_allow": [], "write_deny": []},
                "roles": {"plan_agent": {"write_allow": [{"pattern": "."}]}},
            }),
            encoding="utf-8",
        )
        perms = load_permissions(self.root)
        runtime = PromptRuntime(
            workdir=self.root,
            model="test-model",
            tools_provider=lambda: [],
            skills_provider=lambda: [],
            permissions_config=perms,
        )

        prompt = runtime.build("plan_agent", agent_name="plan_agent")
        self.assertIn("（全部路径）", prompt)
        self.assertNotIn("\n- .\n", prompt)  # 不应出现裸 "."

    def test_permissions_dot_with_deny_renders_exclusion(self):
        """write_allow: "." + write_deny 有内容 → 应渲染为"除...之外"。"""
        self.write_section("core", "CORE")
        self.write_agent(
            "plan_agent",
            """---
name: plan_agent
sections: [core]
dynamic: [permissions]
---
BODY
""",
        )
        (self.root / "config").mkdir(parents=True, exist_ok=True)
        (self.root / "config" / "permissions.json").write_text(
            json.dumps({
                "global": {"read_allow": [], "read_deny": [], "write_allow": [], "write_deny": []},
                "roles": {
                    "plan_agent": {
                        "write_allow": [{"pattern": "."}],
                        "write_deny": [
                            {"pattern": "config/", "reason": "配置文件禁止修改"},
                            {"pattern": ".env"},
                        ],
                    }
                },
            }),
            encoding="utf-8",
        )
        perms = load_permissions(self.root)
        runtime = PromptRuntime(
            workdir=self.root,
            model="test-model",
            tools_provider=lambda: [],
            skills_provider=lambda: [],
            permissions_config=perms,
        )

        prompt = runtime.build("plan_agent", agent_name="plan_agent")
        # 应显示"除...之外"的形式
        self.assertIn("除", prompt)
        self.assertIn("config/", prompt)
        self.assertIn(".env", prompt)
        # deny 部分仍应显示原因
        self.assertIn("配置文件禁止修改", prompt)

    def test_permissions_section_empty_when_config_missing(self):
        self.write_section("core", "CORE")
        self.write_agent(
            "lead",
            """---
name: lead
sections: [core]
dynamic: [permissions]
---
BODY
""",
        )
        runtime = PromptRuntime(
            workdir=self.root,
            model="test-model",
            tools_provider=lambda: [],
            skills_provider=lambda: [],
            # no permissions_config
        )

        prompt = runtime.build("lead", agent_name="lead")
        self.assertNotIn("Permissions for lead", prompt)

    def test_lead_prompt_tools_can_use_narrowed_allowlist(self):
        self.write_section("core", "CORE")
        self.write_agent(
            "lead",
            """---
name: lead
sections: [core]
dynamic: [tools]
---
BODY
""",
        )
        all_names = set(lead_tool_names()) | {"bash", "write_file", "update_graph", "spawn_teammate"}
        all_tools = [
            {
                "name": name,
                "description": f"{name} description.",
                "input_schema": {"properties": {}},
            }
            for name in sorted(all_names)
        ]

        def provider(ctx):
            if ctx.get("agent_name") == "lead":
                allowed = set(lead_tool_names())
                return [tool for tool in all_tools if tool["name"] in allowed]
            return all_tools

        runtime = PromptRuntime(
            workdir=self.root,
            model="test-model",
            tools_provider=provider,
            skills_provider=lambda: [],
        )

        prompt = runtime.build("lead", agent_name="lead")

        self.assertIn("TodoWrite()", prompt)
        self.assertIn("load_skill()", prompt)
        self.assertNotIn("bash()", prompt)
        self.assertNotIn("write_file()", prompt)
        self.assertNotIn("update_graph()", prompt)
        self.assertNotIn("spawn_teammate()", prompt)

    def test_unknown_placeholder_raises(self):
        self.write_section("core", "CORE {{unknown_token}}")
        self.write_agent(
            "lead",
            """---
name: lead
sections: [core]
dynamic: []
---
BODY
""",
        )
        runtime = self.make_runtime()

        with self.assertRaises(PromptRuntimeError):
            runtime.build("lead")

    def test_missing_agent_file_raises(self):
        runtime = self.make_runtime()
        with self.assertRaises(PromptRuntimeError):
            runtime.build("missing")

    def test_missing_section_raises(self):
        self.write_agent(
            "lead",
            """---
name: lead
sections: [does_not_exist]
dynamic: []
---
BODY
""",
        )
        runtime = self.make_runtime()
        with self.assertRaises(PromptRuntimeError):
            runtime.build("lead")

    def test_invalid_front_matter_raises(self):
        self.write_agent(
            "lead",
            """---
name: lead
sections: [core
dynamic: []
---
BODY
""",
        )
        runtime = self.make_runtime()
        with self.assertRaises(PromptRuntimeError):
            runtime.build("lead")

    def test_unknown_dynamic_section_raises(self):
        self.write_section("core", "CORE")
        self.write_agent(
            "lead",
            """---
name: lead
sections: [core]
dynamic: [mystery]
---
BODY
""",
        )
        runtime = self.make_runtime()
        with self.assertRaises(PromptRuntimeError):
            runtime.build("lead")

    def test_prompt_reload_reads_updated_files(self):
        self.write_section("core", "CORE_V1")
        self.write_agent(
            "lead",
            """---
name: lead
sections: [core]
dynamic: []
---
BODY
""",
        )
        runtime = self.make_runtime()

        first = runtime.build("lead")
        self.assertIn("CORE_V1", first)

        self.write_section("core", "CORE_V2")
        second = runtime.build("lead")
        self.assertIn("CORE_V2", second)
        self.assertNotIn("CORE_V1", second)

    def test_custom_agent_prompt_can_be_loaded(self):
        self.write_section("novel_ledgers", "LEDGER RULES")
        self.write_section("novel_graph", "GRAPH RULES")
        self.write_agent(
            "review_extractor",
            """---
name: review_extractor
sections: [novel_ledgers, novel_graph]
dynamic: [runtime_context]
---
Return JSON only.
""",
        )
        runtime = self.make_runtime()

        prompt = runtime.build("review_extractor", agent_name="review_extractor", agent_role="finalizer")

        self.assertIn("LEDGER RULES", prompt)
        self.assertIn("GRAPH RULES", prompt)
        self.assertIn("Return JSON only.", prompt)
        self.assertIn("Role: finalizer", prompt)

    def test_repository_lead_prompt_defines_coordination_contract(self):
        repo_root = Path(__file__).resolve().parents[1]
        runtime = PromptRuntime(
            workdir=repo_root,
            model="test-model",
            prompts_dir=_PACKAGE_PROMPTS_DIR,
            tools_provider=lambda ctx: [
                {"name": "task_create", "description": "Create tasks.", "input_schema": {"properties": {}}},
                {"name": "task_list", "description": "List tasks.", "input_schema": {"properties": {}}},
                {"name": "send_message", "description": "Send message.", "input_schema": {"properties": {}}},
                {"name": "idle", "description": "End turn.", "input_schema": {"properties": {}}},
            ],
            skills_provider=lambda: [],
        )

        prompt = runtime.build(
            "lead",
            agent_name="lead",
            agent_role="lead",
            runtime_context={"novel_context": "NOVEL_CONTEXT_MARKER"},
        )

        for marker in (
            "协调循环：路由 → 建链 → 交接 → 收敛",
            "一个 batch 只覆盖一个章节",
            'send_message(blocking=true, to="graph_agent")',
            "graph_actions.json 已写入并通过 dry-run",
            "已派发",
            "草案就绪",
            "已落盘",
        ):
            self.assertIn(marker, prompt)
        self.assertIn('"blocked_by_ref": [0]', prompt)
        self.assertIn('"blocked_by_ref": [1]', prompt)
        self.assertIn("`graph_agent` 负责图谱查询及 graph 草案", prompt)
        self.assertNotIn("`graph_agent` 负责图谱查询及终稿落盘", prompt)
        self.assertLess(prompt.index("协调循环：路由 → 建链 → 交接 → 收敛"), prompt.index("NOVEL_CONTEXT_MARKER"))
        self.assertLess(prompt.index("NOVEL_CONTEXT_MARKER"), prompt.index("=== DYNAMIC_BOUNDARY ==="))

    def test_repository_graph_agent_prompt_includes_hard_graph_guidance(self):
        repo_root = Path(__file__).resolve().parents[1]
        runtime = PromptRuntime(
            workdir=repo_root,
            model="test-model",
            prompts_dir=_PACKAGE_PROMPTS_DIR,
            tools_provider=lambda ctx: [
                {"name": "graph_read_cypher", "description": "Read-only cypher.", "input_schema": {"properties": {}}},
                {"name": "write_file", "description": "Write file.", "input_schema": {"properties": {}}},
            ],
            skills_provider=lambda: [],
        )

        graph_prompt = runtime.build(
            "graph_agent",
            agent_name="graph_agent",
            agent_role="graph_agent",
            runtime_context={
                "graph_project_id": "test-project",
                "novel_context": "NOVEL_CONTEXT_MARKER",
            },
        )
        plan_prompt = runtime.build("plan_agent", agent_name="plan_agent", agent_role="planner")

        for marker in (
            "查询服务",
            "终稿草案",
            "test-project",
            "graph-confirmed",
            "graph_read_cypher",
            "`project_id` 与 `$project_id`",
            "kind 级属性采样",
            "kind 级关系采样",
            "CALL db.labels()",
            "metadata 查询不是默认全量 schema 步骤",
            "不带 `actions` 参数的 `dryrun_graph_actions()`",
            '仅返回 `{"ok": true}`',
            "没有声称变更已经落盘",
        ):
            self.assertIn(marker, graph_prompt)
        self.assertNotIn("graph_contract_summary.KINDS", graph_prompt)
        self.assertNotIn("ask_graph_explorer", plan_prompt)
        self.assertLess(graph_prompt.index("查询服务"), graph_prompt.index("NOVEL_CONTEXT_MARKER"))
        self.assertLess(graph_prompt.index("NOVEL_CONTEXT_MARKER"), graph_prompt.index("=== DYNAMIC_BOUNDARY ==="))

    def test_repository_plan_prompt_defines_evidence_to_outline_workflow(self):
        repo_root = Path(__file__).resolve().parents[1]
        runtime = PromptRuntime(
            workdir=repo_root,
            model="test-model",
            prompts_dir=_PACKAGE_PROMPTS_DIR,
            tools_provider=lambda ctx: [
                {"name": "read_file", "description": "Read file.", "input_schema": {"properties": {}}},
                {"name": "write_file", "description": "Write file.", "input_schema": {"properties": {}}},
                {"name": "get_ledger_brief", "description": "Read ledgers.", "input_schema": {"properties": {}}},
                {"name": "send_message", "description": "Send message.", "input_schema": {"properties": {}}},
            ],
            skills_provider=lambda: [],
        )

        prompt = runtime.build(
            "plan_agent",
            agent_name="plan_agent",
            agent_role="planner",
            runtime_context={"novel_context": "NOVEL_CONTEXT_MARKER"},
        )

        for marker in (
            "既成事实与规划提案",
            'get_ledger_brief(current_chapter="CH-###")',
            "`questions` 与 `caller_context`",
            'send_message(blocking=true, to="graph_agent")',
            "planning/outlines/global.md",
            "planning/outlines/volumes/VOL-###.md",
            "planning/outlines/chapters/CH-###.md",
            "回读验收",
            "Ledger 推进",
        ):
            self.assertIn(marker, prompt)
        self.assertNotIn("## 写入规则（仅writer_agent）", prompt)
        self.assertNotIn("## 思维链", prompt)
        self.assertLess(prompt.index("既成事实与规划提案"), prompt.index("NOVEL_CONTEXT_MARKER"))
        self.assertLess(prompt.index("NOVEL_CONTEXT_MARKER"), prompt.index("=== DYNAMIC_BOUNDARY ==="))

    def test_repository_writer_prompt_defines_draft_trial_handoff_workflow(self):
        repo_root = Path(__file__).resolve().parents[1]
        runtime = PromptRuntime(
            workdir=repo_root,
            model="test-model",
            prompts_dir=_PACKAGE_PROMPTS_DIR,
            tools_provider=lambda ctx: [
                {"name": "read_file", "description": "Read file.", "input_schema": {"properties": {}}},
                {"name": "write_file", "description": "Write file.", "input_schema": {"properties": {}}},
                {"name": "get_ledger_brief", "description": "Read ledgers.", "input_schema": {"properties": {}}},
                {"name": "get_character_cards", "description": "Read cards.", "input_schema": {"properties": {}}},
                {"name": "send_message", "description": "Send message.", "input_schema": {"properties": {}}},
            ],
            skills_provider=lambda: [],
        )

        prompt = runtime.build(
            "writer_agent",
            agent_name="writer_agent",
            agent_role="writer",
            runtime_context={"novel_context": "NOVEL_CONTEXT_MARKER"},
        )

        for marker in (
            "范围闸门",
            "完整章节",
            "chapters/chapter_N.md",
            "`questions` 和 `caller_context`",
            "顶层索引 → 区间索引 → 必要章节原文",
            "planning/finalizations/finalization.json",
            "同一批中每个角色最多一个 update action",
            "没有 Trial Apply 段",
            "status: PASS",
            "需要 graph_agent 处理的事实变化",
        ):
            self.assertIn(marker, prompt)
        self.assertNotIn("使用 `update_ledgers` 进行账本变更", prompt)
        self.assertNotIn("## 思维链", prompt)
        self.assertNotIn("/finalize_apply CH-###", prompt)
        self.assertLess(prompt.index("范围闸门"), prompt.index("NOVEL_CONTEXT_MARKER"))
        self.assertLess(prompt.index("NOVEL_CONTEXT_MARKER"), prompt.index("=== DYNAMIC_BOUNDARY ==="))

    def test_read_file_sources_section_removed_from_all_agents(self):
        repo_root = Path(__file__).resolve().parents[1]
        runtime = PromptRuntime(
            workdir=repo_root,
            model="test-model",
            prompts_dir=_PACKAGE_PROMPTS_DIR,
            tools_provider=lambda ctx: [
                {"name": "read_file", "description": "Read file.", "input_schema": {"properties": {}}},
                {"name": "write_file", "description": "Write file.", "input_schema": {"properties": {}}},
            ],
            skills_provider=lambda: [],
        )

        for prompt_name in (
            "lead",
            "plan_agent",
            "writer_agent",
            "graph_agent",
            "teammate",
            "subagent_explore",
            "subagent_general",
        ):
            with self.subTest(prompt_name=prompt_name):
                prompt = runtime.build(prompt_name, agent_name=prompt_name)
                self.assertNotIn(
                    "允许的文件来源：", prompt,
                    f"{prompt_name}: old file sources header still present",
                )

    def test_repository_update_sections_define_finalization_extraction_guidance(self):
        repo_root = Path(__file__).resolve().parents[1]
        sections_dir = _PACKAGE_PROMPTS_DIR / "sections"
        runtime = PromptRuntime(
            workdir=repo_root,
            model="test-model",
            prompts_dir=_PACKAGE_PROMPTS_DIR,
            tools_provider=lambda ctx: [
                {"name": "read_file", "description": "Read file.", "input_schema": {"properties": {}}},
                {"name": "write_file", "description": "Write file.", "input_schema": {"properties": {}}},
                {
                    "name": "graph_read_cypher",
                    "description": "Read-only cypher.",
                    "input_schema": {"properties": {}},
                },
                {
                    "name": "get_ledger_brief",
                    "description": "Read ledger brief.",
                    "input_schema": {"properties": {}},
                },
                {
                    "name": "resolve_character_ids",
                    "description": "Resolve character ids.",
                    "input_schema": {"properties": {}},
                },
            ],
            skills_provider=lambda: [],
        )

        expected_markers = {
            "update_ledgers": ("文件形状", "old", "new", "Trial Apply", "硬边界"),
            "update_characters": ("稳定性门槛", "old_content", "new_content", "Trial Apply", "硬边界"),
            "update_graph": ("分层提取", "Action 拓扑", "old", "new", "主时间线", "草案自检"),
        }
        for section_name, markers in expected_markers.items():
            with self.subTest(section_name=section_name):
                section = (sections_dir / f"{section_name}.md").read_text(encoding="utf-8")
                self.assertGreater(len(section.strip()), 500)
                for marker in markers:
                    self.assertIn(marker, section)

        graph_prompt = runtime.build("graph_agent", agent_name="graph_agent", agent_role="graph_agent")
        self.assertIn("write_file", graph_prompt)
        self.assertIn("graph_read_cypher", graph_prompt)
        self.assertNotIn("write_ledger_finalization_draft", graph_prompt)
        self.assertNotIn("write_character_card_finalization_draft", graph_prompt)
        self.assertNotIn("write_graph_finalization_draft", graph_prompt)
        self.assertIn('"schema_version": 1', graph_prompt)
        self.assertIn("分层提取", graph_prompt)
        for marker in ("文本层", "时间线层", "事件层", "实体层", "状态层", "认知层", "操盘映射层"):
            self.assertIn(marker, graph_prompt)
        for marker in (
            "TL-MAIN",
            "calendar_date",
            "shift_story_date",
            "compare_story_time",
            "calculate",
            "valid_to_chapter",
            "upsert_node",
            "upsert_relationship",
            "replace_current_state",
            "record_belief",
            "record_info_gap",
            "link_ledger_ref",
        ):
            self.assertIn(marker, graph_prompt)

    def test_repository_subagent_delegation_section_inclusion_rules(self):
        repo_root = Path(__file__).resolve().parents[1]
        runtime = PromptRuntime(
            workdir=repo_root,
            model="test-model",
            prompts_dir=_PACKAGE_PROMPTS_DIR,
            tools_provider=lambda ctx: [{"name": "task", "description": "delegate", "input_schema": {"properties": {}}}],
            skills_provider=lambda: [],
        )

        section_marker = "`task` 是模型可见的委派工具"
        plan_prompt = runtime.build("plan_agent", agent_name="plan_agent", agent_role="planner")
        writer_prompt = runtime.build("writer_agent", agent_name="writer_agent", agent_role="writer")
        graph_prompt = runtime.build("graph_agent", agent_name="graph_agent", agent_role="graph_agent")
        teammate_prompt = runtime.build("teammate", agent_name="worker-1", agent_role="teammate")
        lead_prompt = runtime.build("lead", agent_name="lead", agent_role="lead")

        self.assertIn(section_marker, plan_prompt)
        self.assertIn(section_marker, writer_prompt)
        self.assertIn(section_marker, graph_prompt)
        self.assertIn(section_marker, teammate_prompt)
        self.assertNotIn(section_marker, lead_prompt)


class PermissionsDynamicSectionTests(unittest.TestCase):
    def _write_min_repo(self, root):
        (root / "prompts" / "agents").mkdir(parents=True, exist_ok=True)
        (root / "prompts" / "sections").mkdir(parents=True, exist_ok=True)
        (root / "prompts" / "sections" / "core.md").write_text("core", encoding="utf-8")
        (root / "prompts" / "agents" / "tester.md").write_text(
            "---\nname: tester\nsections: [core]\ndynamic: [permissions]\n---\nbody",
            encoding="utf-8",
        )

    def test_permissions_section_rendered_when_config_provided(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            self._write_min_repo(root)
            cfg_dir = root / "config"
            cfg_dir.mkdir()
            (cfg_dir / "permissions.json").write_text(
                json.dumps({
                    "global": {"read_allow": [{"pattern": "chapters/*.md"}], "read_deny": [], "write_allow": [], "write_deny": []},
                    "roles": {"tester": {"write_allow": [{"pattern": "chapters/"}]}},
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            cfg = load_permissions(root)
            rt = PromptRuntime(
                workdir=root,
                tools_provider=lambda ctx: [],
                skills_provider=lambda: [],
                permissions_config=cfg,
            )
            text = rt.build("tester", agent_name="tester")
            self.assertIn("# Permissions for tester", text)
            self.assertIn("chapters/*.md", text)
            self.assertIn("chapters/", text)

    def test_permissions_section_empty_when_config_not_provided(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            self._write_min_repo(root)
            rt = PromptRuntime(
                workdir=root,
                tools_provider=lambda ctx: [],
                skills_provider=lambda: [],
            )
            text = rt.build("tester", agent_name="tester")
            self.assertNotIn("# Permissions for", text)


class AgentFrontmatterMigrationTests(unittest.TestCase):
    def test_all_agents_drop_read_file_sources_and_add_permissions_dynamic(self):
        repo_root = Path(__file__).resolve().parents[1]
        agents_dir = repo_root / "prompts" / "agents"
        for agent_file in agents_dir.glob("*.md"):
            text = agent_file.read_text(encoding="utf-8")
            # front matter 在 --- 之间
            fm = text.split("---")[1]
            self.assertNotIn("read_file_sources", fm, f"{agent_file.name} still references read_file_sources section")
            self.assertIn("permissions", fm, f"{agent_file.name} missing permissions dynamic section")

    def test_read_file_sources_section_file_deleted(self):
        repo_root = Path(__file__).resolve().parents[1]
        self.assertFalse((repo_root / "prompts" / "sections" / "read_file_sources.md").exists())


if __name__ == "__main__":
    unittest.main()
