import unittest
from pathlib import Path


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
        self.assertIn('if tool_name == "ask_user":', dispatch_block)

    def test_graph_agent_is_fixed_teammate_not_subagent_profile(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "s_full.py").read_text(encoding="utf-8")

        # graph_agent should be a fixed teammate, not a subagent profile
        self.assertNotIn('"graph_explorer": {', source)
        self.assertNotIn('"prompt_name": "graph_explorer"', source)
        self.assertNotIn("GRAPH_EXPLORER.query(prompt)", source)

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
        self.assertIn('"name": "ask_user"', tools_block)
        self.assertIn('"name": "graph_read_cypher"', tools_block)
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
            "get_ledger_brief": ["current_chapter", "ledger_types", "include_locked"],
            "resolve_character_ids": ["names"],
            "get_character_cards": ["character_ids"],
            "ask_user": ["question", "context", "options"],
            "task_create": ["subject", "context", "owner", "chapter_id"],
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

    def test_task_create_schema_requires_chapter_id(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "s_full.py").read_text(encoding="utf-8")

        tools_block = source.split("TOOLS = [", 1)[1].split("def tool_schemas_by_name", 1)[0]
        task_create_block = tools_block.split('{"name": "task_create"', 1)[1].split(
            '\n    {"name": "', 1
        )[0]
        self.assertIn('"chapter_id"', task_create_block)
        self.assertIn('"required": ["subject", "context", "chapter_id"]', task_create_block)

    def test_task_create_handler_uses_guard_function(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "s_full.py").read_text(encoding="utf-8")

        self.assertIn("def _task_create_with_guard(**kw):", source)
        self.assertIn('"task_create":      _task_create_with_guard', source)
        self.assertNotIn('"task_create":      lambda', source)

    def test_chapter_done_creates_graph_agent_task_instead_of_finalize_agent(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "s_full.py").read_text(encoding="utf-8")

        finalization_block = source.split("def _handle_repl_finalization_commands", 1)[1].split("def _dispatch_repl_command", 1)[0]
        self.assertIn('if cmd.startswith("/chapter_done")', finalization_block)
        self.assertIn("create_chapter_finalization_task", finalization_block)
        self.assertNotIn("FINALIZATION.draft_chapter", finalization_block)
        self.assertNotIn("run_chapter_finalizer", finalization_block)
        self.assertNotIn("run_chapter_finalization_graph_context", finalization_block)
        self.assertNotIn('"finalize_agent"', finalization_block)
        self.assertIn('"graph_agent"', finalization_block)



if __name__ == "__main__":
    unittest.main()
