import importlib
import json
import os
import shutil
import time
import unittest
from pathlib import Path


LIVE_SMOKE_ENV = "RUN_LIVE_SMOKE"


def _live_smoke_enabled() -> bool:
    return os.getenv(LIVE_SMOKE_ENV) == "1"


def _auth_or_base_url_ready() -> bool:
    return bool(
        os.getenv("ANTHROPIC_API_KEY")
        or os.getenv("ANTHROPIC_AUTH_TOKEN")
        or os.getenv("ANTHROPIC_BASE_URL")
    )


def _graph_live_ready() -> bool:
    if not _live_smoke_enabled():
        return False
    return bool(os.getenv("NEO4J_PASSWORD"))


def _ask_graph_explorer_live_ready() -> bool:
    if not _graph_live_ready():
        return False
    if not os.getenv("MODEL_ID"):
        return False
    return _auth_or_base_url_ready()


class LeadToolWiringTests(unittest.TestCase):
    def test_lead_model_call_uses_narrowed_tool_variable(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "s_full.py").read_text(encoding="utf-8")

        self.assertIn("lead_tool_schemas = lead_tools()", source)
        self.assertIn('"tool_count": len(lead_tool_schemas)', source)
        self.assertIn("tools=lead_tool_schemas", source)
        self.assertNotIn("tools=TOOLS, max_tokens=8000,\n        )", source)

    def test_generic_teammate_default_tools_include_task(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "s_full.py").read_text(encoding="utf-8")

        default_tools_block = source.split("def _default_tool_names(self) -> list:", 1)[1].split(
            "def _tool_schemas_by_name", 1
        )[0]
        self.assertIn('"task"', default_tools_block)
        self.assertIn('"ask_user"', default_tools_block)

    def test_teammate_dispatch_threads_caller_identity(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "s_full.py").read_text(encoding="utf-8")

        dispatch_block = source.split("def _dispatch_tool(self, name: str, tool_name: str, tool_input: dict) -> str:", 1)[1].split(
            "def _find_auto_claim_task", 1
        )[0]
        self.assertIn('if tool_name == "task":', dispatch_block)
        self.assertIn("caller_name=name", dispatch_block)
        self.assertIn('if tool_name == "ask_graph_explorer":', dispatch_block)
        self.assertIn('if tool_name == "ask_user":', dispatch_block)

    def test_graph_explorer_profile_reuses_subagent_loop(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "s_full.py").read_text(encoding="utf-8")

        self.assertIn('"graph_explorer": {', source)
        self.assertIn('"prompt_name": "graph_explorer"', source)
        self.assertIn('"graph_read_cypher"', source)
        self.assertIn('return run_subagent(prompt, agent_type="graph_explorer", caller_name=caller_name)', source)
        self.assertIn("caller_name: str = \"\"", source)

        profile_block = source.split('"graph_explorer": {', 1)[1].split("},", 1)[0]
        self.assertIn('"graph_read_cypher"', profile_block)
        self.assertIn('"ask_user"', profile_block)
        self.assertNotIn('"get_graph_contract"', profile_block)
        self.assertNotIn('"get_graph_context"', profile_block)
        self.assertNotIn('"lookup_graph"', profile_block)
        self.assertNotIn('"read_file"', profile_block)

    def test_non_graph_subagent_profiles_exclude_bash(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "s_full.py").read_text(encoding="utf-8")

        explore_block = source.split('"Explore": {', 1)[1].split("},", 1)[0]
        general_block = source.split('"general-purpose": {', 1)[1].split("},", 1)[0]
        self.assertNotIn('"bash"', explore_block)
        self.assertNotIn('"bash"', general_block)

    def test_graph_explorer_tools_are_not_exposed_in_global_tools_list(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "s_full.py").read_text(encoding="utf-8")

        tools_block = source.split("TOOLS = [", 1)[1].split("def tool_schemas_by_name", 1)[0]
        self.assertIn('"name": "ask_graph_explorer"', tools_block)
        self.assertIn('"name": "ask_user"', tools_block)
        self.assertNotIn('"name": "graph_read_cypher"', tools_block)
        self.assertNotIn('"name": "get_graph_contract"', tools_block)
        self.assertNotIn('"name": "get_graph_context"', tools_block)
        self.assertNotIn('"name": "lookup_graph"', tools_block)

    def test_mcp_tools_are_dynamic_role_scoped_tools(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "s_full.py").read_text(encoding="utf-8")

        self.assertIn("from mcp_runtime import MCPRuntime", source)
        self.assertIn("MCP_RUNTIME = MCPRuntime(WORKDIR)", source)
        self.assertIn("MCP_RUNTIME.initialize()", source)
        self.assertIn('MCP_RUNTIME.tools_for_agent("lead")', source)
        self.assertIn("MCP_RUNTIME.tools_for_agent(agent_name)", source)
        self.assertIn("MCP_RUNTIME.call_tool(", source)

        tools_block = source.split("TOOLS = [", 1)[1].split("def tool_schemas_by_name", 1)[0]
        self.assertNotIn('"name": "mcp__', tools_block)

    def test_resolve_character_ids_schema_is_registered(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "s_full.py").read_text(encoding="utf-8")

        resolve_block = source.split('{"name": "resolve_character_ids"', 1)[1].split(
            '{"name": "get_character_cards"', 1
        )[0]
        self.assertIn('"names"', resolve_block)
        self.assertIn('"required": ["names"]', resolve_block)

    def test_get_character_cards_schema_is_minimal(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "s_full.py").read_text(encoding="utf-8")

        card_block = source.split('{"name": "get_character_cards"', 1)[1].split(
            '{"name": "validate_character_card_updates"', 1
        )[0]
        self.assertIn('"character_ids"', card_block)
        self.assertIn('"required": ["character_ids"]', card_block)
        self.assertNotIn('"current_chapter"', card_block)
        self.assertNotIn('"current_volume"', card_block)
        self.assertNotIn('"chapter_outline"', card_block)
        self.assertNotIn('"ledger_brief"', card_block)
        self.assertNotIn('"graph_context"', card_block)
        self.assertNotIn('"dark_vector_activation"', card_block)
        self.assertNotIn('"include_dark_vectors"', card_block)

    def test_get_outline_brief_schema_has_parameter_descriptions(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "s_full.py").read_text(encoding="utf-8")

        outline_block = source.split('{"name": "get_outline_brief"', 1)[1].split(
            '{"name": "resolve_character_ids"', 1
        )[0]
        self.assertIn('"current_chapter": {"type": "string", "description":', outline_block)
        self.assertIn('"current_volume": {"type": "string", "description":', outline_block)
        self.assertIn('"recent_chapter_count": {"type": "integer", "description":', outline_block)
        self.assertIn('"default": 10', outline_block)
        self.assertIn('"minimum": 0', outline_block)

    def test_high_frequency_tools_have_parameter_descriptions(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "s_full.py").read_text(encoding="utf-8")
        tools_block = source.split("TOOLS = [", 1)[1].split("def tool_schemas_by_name", 1)[0]

        def tool_segment(name: str) -> str:
            seg = tools_block.split(f'{{"name": "{name}"', 1)[1]
            return '{"name": "' + seg.split('\n    {"name": "', 1)[0]

        def assert_param_description(name: str, param: str):
            seg = tool_segment(name)
            marker = f'"{param}": {{'
            start = seg.find(marker)
            self.assertNotEqual(-1, start, f"{name}.{param} missing")
            end = seg.find("}", start)
            self.assertNotEqual(-1, end, f"{name}.{param} object not closed")
            snippet = seg[start : end + 1]
            self.assertIn('"description":', snippet, f"{name}.{param} missing description")

        expected = {
            "read_file": ["path", "limit"],
            "write_file": ["path", "content"],
            "get_ledger_brief": ["current_chapter", "ledger_types", "include_locked", "max_items_per_type"],
            "resolve_character_ids": ["names"],
            "get_character_cards": ["character_ids"],
            "ask_graph_explorer": [
                "question",
                "current_chapter",
                "scene_id",
                "character_ids",
                "ledger_ids",
                "context",
                "source_paths",
                "max_rows",
            ],
            "ask_user": ["question", "context", "options"],
            "task_create": ["subject", "description", "owner"],
            "task_get": ["task_id"],
            "task_update": ["task_id", "status", "add_blocked_by", "remove_blocked_by"],
            "send_message": ["to", "content", "msg_type"],
            "shift_story_date": ["base_date", "offset_days", "day_part"],
            "compare_story_time": ["a", "b"],
            "calculate": ["expression"],
        }
        for tool_name, params in expected.items():
            for param in params:
                assert_param_description(tool_name, param)

    def test_file_tools_validate_paths_against_prompt_source_rules(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "s_full.py").read_text(encoding="utf-8")

        self.assertIn("from file_source_rules import validate_file_source_path", source)
        self.assertIn('validate_file_source_path(WORKDIR, "read_file", path)', source)
        self.assertIn('validate_file_source_path(WORKDIR, "write_file", path)', source)

    def test_chapter_done_creates_finalize_agent_task_instead_of_extractor(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "s_full.py").read_text(encoding="utf-8")

        finalization_block = source.split("def _handle_repl_finalization_commands", 1)[1].split("def _dispatch_repl_command", 1)[0]
        self.assertIn('if cmd.startswith("/chapter_done")', finalization_block)
        self.assertIn("create_chapter_finalization_task", finalization_block)
        self.assertNotIn("FINALIZATION.draft_chapter", finalization_block)
        self.assertNotIn("run_chapter_finalizer", finalization_block)
        self.assertNotIn("run_chapter_finalization_graph_context", finalization_block)

    def test_domain_finalization_draft_tools_are_registered(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "s_full.py").read_text(encoding="utf-8")
        tools_block = source.split("TOOLS = [", 1)[1].split("def tool_schemas_by_name", 1)[0]

        for name in (
            "write_ledger_finalization_draft",
            "write_character_card_finalization_draft",
            "write_graph_finalization_draft",
        ):
            self.assertIn(f'"name": "{name}"', tools_block)
            segment = tools_block.split(f'{{"name": "{name}"', 1)[1].split('\n    {"name": "', 1)[0]
            self.assertIn('"chapter_id"', segment)
            self.assertIn('"chapter_path"', segment)
            self.assertIn('"actions"', segment)
            self.assertIn('"required": ["chapter_id", "chapter_path", "actions"]', segment)
        self.assertNotIn('"name": "draft_chapter_finalization"', tools_block)


@unittest.skipUnless(
    _ask_graph_explorer_live_ready(),
    "Set RUN_LIVE_SMOKE=1 with MODEL_ID, NEO4J_PASSWORD, and Anthropic auth/base URL to run live smoke.",
)
class AskGraphExplorerLiveSmokeTests(unittest.TestCase):
    def test_run_ask_graph_explorer_live_roundtrip(self):
        s_full = importlib.import_module("s_full")


        answer = s_full.run_ask_graph_explorer(
            question=(
                "林暮晨和苏晚晴是什么关系？苏晚晴现在在做什么工作."
            ),
            current_chapter="CH-001",
            ledger_ids=["DES-001"], 
            max_rows=30,
        )

        self.assertIsInstance(answer, str)
        self.assertTrue(answer.strip(), answer)
        self.assertNotIn("Error:", answer)
        self.assertIn("DES-001", answer.upper(), answer)


@unittest.skipUnless(
    _ask_graph_explorer_live_ready(),
    "Set RUN_LIVE_SMOKE=1 with MODEL_ID, NEO4J_PASSWORD, and Anthropic auth/base URL to run live smoke.",
)
class PlanAgentLiveSmokeTests(unittest.TestCase):
    def test_plan_agent_live_roundtrip_with_graph_explorer(self):
        s_full = importlib.import_module("s_full")
        s_full.TEAM.ensure_fixed_teammates()

        chapter_id = "CH-002"
        outline_rel_path = f"planning/outlines/chapters/{chapter_id}.md"
        outline_path = Path(s_full.WORKDIR) / outline_rel_path
        outline_path.parent.mkdir(parents=True, exist_ok=True)
        outline_path.unlink(missing_ok=True)

        ask_calls = []
        lead_messages = []
        task_id = None
        original_ask = s_full.TOOL_HANDLERS["ask_graph_explorer"]

        def tracked_ask_graph_explorer(**kw):
            ask_calls.append(dict(kw))
            return original_ask(**kw)

        s_full.TOOL_HANDLERS["ask_graph_explorer"] = tracked_ask_graph_explorer
        try:
            task = json.loads(
                s_full.TASK_MGR.create(
                    subject=f"[live-smoke] plan outline for {chapter_id}",
                    description=(
                        "写第二章的章纲"
                    ),
                    owner="plan_agent",
                )
            )
            task_id = int(task["id"])

            deadline = time.time() + 2400
            while time.time() < deadline:
                time.sleep(2)
                lead_messages.extend(s_full.BUS.read_inbox("lead"))
                current_task = s_full.TASK_MGR.load_task(task_id)
                has_outline = outline_path.exists() and bool(outline_path.read_text(encoding="utf-8").strip())
                if current_task.get("status") == "completed" and ask_calls and has_outline:
                    break
            else:
                current_task = s_full.TASK_MGR.load_task(task_id)
                outline_preview = ""
                if outline_path.exists():
                    outline_preview = outline_path.read_text(encoding="utf-8")[:500]
                self.fail(
                    "plan_agent live smoke timeout. "
                    f"task={current_task}, ask_calls={len(ask_calls)}, "
                    f"outline_exists={outline_path.exists()}, outline_preview={outline_preview!r}, "
                    f"lead_messages={lead_messages[-5:]}"
                )

            final_task = s_full.TASK_MGR.load_task(task_id)
            outline_text = outline_path.read_text(encoding="utf-8")
            self.assertEqual("completed", final_task.get("status"), final_task)
            self.assertGreater(len(ask_calls), 0, "plan_agent did not call ask_graph_explorer")
            self.assertIn("DES-001", json.dumps(ask_calls, ensure_ascii=False), ask_calls)
            self.assertIn("# CH-998 Live Smoke Outline", outline_text, outline_text)
            self.assertIn("GraphCheck: DES-001", outline_text, outline_text)
            self.assertTrue(
                any(str(msg.get("from")) == "plan_agent" for msg in lead_messages),
                lead_messages,
            )
        finally:
            s_full.TOOL_HANDLERS["ask_graph_explorer"] = original_ask
            # if task_id is not None:
            #     try:
            #         s_full.TASK_MGR.update(task_id, status="deleted")
            #     except Exception:
            #         pass
            # outline_path.unlink(missing_ok=True)
            s_full.BUS.read_inbox("lead")


@unittest.skipUnless(
    _ask_graph_explorer_live_ready(),
    "Set RUN_LIVE_SMOKE=1 with MODEL_ID, NEO4J_PASSWORD, and Anthropic auth/base URL to run live smoke.",
)
class WriterAgentLiveSmokeTests(unittest.TestCase):
    def test_writer_agent_live_roundtrip_writes_chapter(self):
        s_full = importlib.import_module("s_full")
        s_full.TEAM.ensure_fixed_teammates()

        chapter_id = "CH-002"
        run_id = f"{int(time.time())}_{os.getpid()}"
        output_rel_path = f"chapters/live_smoke_writer_agent_{run_id}.md"
        output_path = Path(s_full.WORKDIR) / output_rel_path
        outline_rel_path = f"planning/outlines/chapters/{chapter_id}.md"
        outline_path = Path(s_full.WORKDIR) / outline_rel_path

        outline_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        outline_original = outline_path.read_text(encoding="utf-8") if outline_path.exists() else None
        output_original = output_path.read_text(encoding="utf-8") if output_path.exists() else None

        # outline_path.write_text(
        #     "\n".join(
        #         [
        #             f"# {chapter_id} Live Smoke Outline",
        #             "",
        #             "- Purpose: verify writer_agent can read outline context and write a chapter draft.",
        #             "- Required draft marker: LiveSmoke: writer_agent",
        #             "- Required graph marker: GraphCheck: DES-001",
        #         ]
        #     ),
        #     encoding="utf-8",
        # )
        output_path.unlink(missing_ok=True)

        ask_calls = []
        write_calls = []
        lead_messages = []
        task_id = None
        original_ask = s_full.TOOL_HANDLERS["ask_graph_explorer"]
        original_write_for_member = s_full.TEAM._write_file_for_member

        def tracked_ask_graph_explorer(**kw):
            ask_calls.append(dict(kw))
            return original_ask(**kw)

        def tracked_write_file_for_member(name, path, content):
            write_calls.append({"name": name, "path": path, "content_preview": str(content)[:300]})
            return original_write_for_member(name, path, content)

        def wrote_expected_path(call: dict) -> bool:
            try:
                return Path(s_full.safe_path(call.get("path", ""))).resolve() == output_path.resolve()
            except Exception:
                return False

        s_full.TOOL_HANDLERS["ask_graph_explorer"] = tracked_ask_graph_explorer
        s_full.TEAM._write_file_for_member = tracked_write_file_for_member
        try:
            task = json.loads(
                s_full.TASK_MGR.create(
                    subject=f"[live-smoke] write draft for {chapter_id}",
                    description=(
                        "根据第二章章纲写第二章的内容"
                    ),
                    owner="writer_agent",
                )
            )
            task_id = int(task["id"])

            deadline = time.time() + 2400
            while time.time() < deadline:
                time.sleep(2)
                lead_messages.extend(s_full.BUS.read_inbox("lead"))
                current_task = s_full.TASK_MGR.load_task(task_id)
                has_draft = output_path.exists() and bool(output_path.read_text(encoding="utf-8").strip())
                draft_text = output_path.read_text(encoding="utf-8") if has_draft else ""
                has_markers = all(
                    marker in draft_text
                    for marker in (
                        f"# {chapter_id} Live Smoke Draft",
                        "LiveSmoke: writer_agent",
                        "GraphCheck: DES-001",
                    )
                )
                wrote_expected = any(
                    call.get("name") == "writer_agent" and wrote_expected_path(call)
                    for call in write_calls
                )
                if (
                    current_task.get("status") == "completed"
                    and ask_calls
                    and wrote_expected
                    and has_markers
                    and any(str(msg.get("from")) == "writer_agent" for msg in lead_messages)
                ):
                    break
            else:
                current_task = s_full.TASK_MGR.load_task(task_id)
                draft_preview = ""
                if output_path.exists():
                    draft_preview = output_path.read_text(encoding="utf-8")[:500]
                self.fail(
                    "writer_agent live smoke timeout. "
                    f"task={current_task}, ask_calls={len(ask_calls)}, "
                    f"write_calls={write_calls}, output_exists={output_path.exists()}, "
                    f"draft_preview={draft_preview!r}, lead_messages={lead_messages[-5:]}"
                )

            final_task = s_full.TASK_MGR.load_task(task_id)
            draft_text = output_path.read_text(encoding="utf-8")
            self.assertEqual("completed", final_task.get("status"), final_task)
            self.assertGreater(len(ask_calls), 0, "writer_agent did not call ask_graph_explorer")
            self.assertTrue(
                any(call.get("name") == "writer_agent" and wrote_expected_path(call) for call in write_calls),
                write_calls,
            )
            self.assertIn(f"# {chapter_id} Live Smoke Draft", draft_text, draft_text)
            self.assertIn("LiveSmoke: writer_agent", draft_text, draft_text)
            self.assertIn("GraphCheck: DES-001", draft_text, draft_text)
            self.assertTrue(
                any(str(msg.get("from")) == "writer_agent" for msg in lead_messages),
                lead_messages,
            )
        finally:
            s_full.TOOL_HANDLERS["ask_graph_explorer"] = original_ask
            s_full.TEAM._write_file_for_member = original_write_for_member
            if task_id is not None:
                try:
                    s_full.TASK_MGR.update(task_id, status="deleted")
                except Exception:
                    pass
            if outline_original is None:
                outline_path.unlink(missing_ok=True)
            else:
                outline_path.write_text(outline_original, encoding="utf-8")
            if output_original is None:
                output_path.unlink(missing_ok=True)
            else:
                output_path.write_text(output_original, encoding="utf-8")
            s_full.BUS.read_inbox("lead")


@unittest.skipUnless(
    _ask_graph_explorer_live_ready(),
    "Set RUN_LIVE_SMOKE=1 with MODEL_ID, NEO4J_PASSWORD, and Anthropic auth/base URL to run live smoke.",
)
class FinalizeAgentLiveSmokeTests(unittest.TestCase):
    def test_finalize_agent_live_roundtrip_writes_finalization_drafts(self):
        s_full = importlib.import_module("s_full")
        s_full.TEAM.ensure_fixed_teammates()

        chapter_id = "chapter_2"
        chapter_rel_path = "chapters/chapter_2.md"
        chapter_path = Path(s_full.WORKDIR) / chapter_rel_path
        draft_dir = Path(s_full.WORKDIR) / "planning" / "finalizations" / chapter_id
        run_id = f"{int(time.time())}_{os.getpid()}"
        backup_dir = draft_dir.parent / f"{chapter_id}.backup.{run_id}"

        chapter_path.parent.mkdir(parents=True, exist_ok=True)
        draft_dir.parent.mkdir(parents=True, exist_ok=True)
        chapter_original = chapter_path.read_text(encoding="utf-8") if chapter_path.exists() else None
        draft_backed_up = False

        if draft_dir.exists():
            if backup_dir.exists():
                if backup_dir.is_dir():
                    shutil.rmtree(backup_dir)
                else:
                    backup_dir.unlink(missing_ok=True)
            draft_dir.rename(backup_dir)
            draft_backed_up = True

        # chapter_path.write_text(
        #     "\n".join(
        #         [
        #             "# CH-002 Live Smoke Chapter",
        #             "",
        #             "林暮晨在咖啡店门口停下，决定是否推门进入。",
        #             "苏晚晴注意到他犹豫的目光，但保持职业边界。",
        #             "请据此生成终稿审阅草案。",
        #         ]
        #     ),
        #     encoding="utf-8",
        # )

        ask_calls = []
        ledger_calls = []
        card_calls = []
        graph_calls = []
        lead_messages = []
        task_id = None

        original_ask = s_full.TOOL_HANDLERS["ask_graph_explorer"]
        original_write_ledger = s_full.TOOL_HANDLERS["write_ledger_finalization_draft"]
        original_write_cards = s_full.TOOL_HANDLERS["write_character_card_finalization_draft"]
        original_write_graph = s_full.TOOL_HANDLERS["write_graph_finalization_draft"]

        def tracked_ask_graph_explorer(**kw):
            ask_calls.append(dict(kw))
            return original_ask(**kw)

        def tracked_write_ledger(**kw):
            ledger_calls.append(dict(kw))
            return original_write_ledger(**kw)

        def tracked_write_cards(**kw):
            card_calls.append(dict(kw))
            return original_write_cards(**kw)

        def tracked_write_graph(**kw):
            graph_calls.append(dict(kw))
            return original_write_graph(**kw)

        s_full.TOOL_HANDLERS["ask_graph_explorer"] = tracked_ask_graph_explorer
        s_full.TOOL_HANDLERS["write_ledger_finalization_draft"] = tracked_write_ledger
        s_full.TOOL_HANDLERS["write_character_card_finalization_draft"] = tracked_write_cards
        s_full.TOOL_HANDLERS["write_graph_finalization_draft"] = tracked_write_graph

        try:
            task = json.loads(
                s_full.TASK_MGR.create(
                    subject=f"[live-smoke] finalize draft for {chapter_id}",
                    description=(
                        "请完成该章节的终稿审阅草案：\n"
                        f"- chapter_id 必须使用 {chapter_id}\n"
                        f"- chapter_path 必须使用 {chapter_rel_path}\n"
                        "- 先读取章节并调用 ask_graph_explorer 校对图谱事实\n"
                        "- 依次调用 write_ledger_finalization_draft、"
                        "write_character_card_finalization_draft、write_graph_finalization_draft\n"
                        "- 完成后通知 lead，并把任务更新为 completed"
                    ),
                    owner="finalize_agent",
                )
            )
            task_id = int(task["id"])

            expected_files = [
                draft_dir / "finalization.json",
                draft_dir / "ledger_actions.json",
                draft_dir / "card_actions.json",
                draft_dir / "graph_actions.json",
            ]

            deadline = time.time() + 2400
            while time.time() < deadline:
                time.sleep(2)
                lead_messages.extend(s_full.BUS.read_inbox("lead"))
                current_task = s_full.TASK_MGR.load_task(task_id)
                all_drafts_ready = all(path.exists() for path in expected_files)
                if (
                    current_task.get("status") == "completed"
                    and all_drafts_ready
                    and ledger_calls
                    and card_calls
                    and graph_calls
                ):
                    break
            else:
                current_task = s_full.TASK_MGR.load_task(task_id)
                draft_preview = ""
                finalization_path = draft_dir / "finalization.json"
                if finalization_path.exists():
                    draft_preview = finalization_path.read_text(encoding="utf-8")[:500]
                self.fail(
                    "finalize_agent live smoke timeout. "
                    f"task={current_task}, ask_calls={len(ask_calls)}, "
                    f"ledger_calls={len(ledger_calls)}, card_calls={len(card_calls)}, graph_calls={len(graph_calls)}, "
                    f"draft_dir_exists={draft_dir.exists()}, draft_preview={draft_preview!r}, "
                    f"lead_messages={lead_messages[-5:]}"
                )

            final_task = s_full.TASK_MGR.load_task(task_id)
            self.assertEqual("completed", final_task.get("status"), final_task)
            self.assertGreater(len(ask_calls), 0, "finalize_agent did not call ask_graph_explorer")
            self.assertGreater(len(ledger_calls), 0, "finalize_agent did not call write_ledger_finalization_draft")
            self.assertGreater(len(card_calls), 0, "finalize_agent did not call write_character_card_finalization_draft")
            self.assertGreater(len(graph_calls), 0, "finalize_agent did not call write_graph_finalization_draft")

            finalization = json.loads((draft_dir / "finalization.json").read_text(encoding="utf-8"))
            ledger_draft = json.loads((draft_dir / "ledger_actions.json").read_text(encoding="utf-8"))
            card_draft = json.loads((draft_dir / "card_actions.json").read_text(encoding="utf-8"))
            graph_draft = json.loads((draft_dir / "graph_actions.json").read_text(encoding="utf-8"))

            self.assertEqual(chapter_id, finalization.get("chapter_id"))
            self.assertEqual(chapter_rel_path, finalization.get("chapter_path"))
            self.assertEqual(chapter_id, ledger_draft.get("chapter_id"))
            self.assertEqual("ledger", ledger_draft.get("domain"))
            self.assertEqual(chapter_id, card_draft.get("chapter_id"))
            self.assertEqual("cards", card_draft.get("domain"))
            self.assertEqual(chapter_id, graph_draft.get("chapter_id"))
            self.assertEqual("graph", graph_draft.get("domain"))
            self.assertTrue(
                any(str(msg.get("from")) == "finalize_agent" for msg in lead_messages),
                lead_messages,
            )
        finally:
            s_full.TOOL_HANDLERS["ask_graph_explorer"] = original_ask
            s_full.TOOL_HANDLERS["write_ledger_finalization_draft"] = original_write_ledger
            s_full.TOOL_HANDLERS["write_character_card_finalization_draft"] = original_write_cards
            s_full.TOOL_HANDLERS["write_graph_finalization_draft"] = original_write_graph
            if task_id is not None:
                try:
                    s_full.TASK_MGR.update(task_id, status="deleted")
                except Exception:
                    pass
            if chapter_original is None:
                chapter_path.unlink(missing_ok=True)
            else:
                chapter_path.write_text(chapter_original, encoding="utf-8")
            if draft_dir.exists():
                shutil.rmtree(draft_dir)
            if draft_backed_up and backup_dir.exists():
                backup_dir.rename(draft_dir)
            s_full.BUS.read_inbox("lead")


if __name__ == "__main__":
    unittest.main()
