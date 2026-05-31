import tempfile
import unittest
from pathlib import Path

from teammate_policy import can_auto_claim_task
from teammate_policy import can_claim_task
from teammate_policy import can_update_task
from teammate_policy import can_write_path
from teammate_policy import fixed_teammate_tool_names
from teammate_policy import lead_tool_names


class TeammatePolicyTests(unittest.TestCase):
    def test_lead_tools_keep_coordination_capabilities(self):
        lead_tools = lead_tool_names()

        self.assertIn("TodoWrite", lead_tools)
        self.assertIn("ask_user", lead_tools)
        self.assertIn("load_skill", lead_tools)
        self.assertIn("task_create", lead_tools)
        self.assertIn("task_list", lead_tools)
        self.assertIn("send_message", lead_tools)
        self.assertIn("read_inbox", lead_tools)
        self.assertIn("plan_approval", lead_tools)
        self.assertIn("ask_graph_explorer", lead_tools)
        self.assertIn("resolve_character_ids", lead_tools)
        self.assertIn("shift_story_date", lead_tools)
        self.assertIn("compare_story_time", lead_tools)
        self.assertIn("calculate", lead_tools)

    def test_lead_tools_exclude_direct_execution_and_mutation(self):
        lead_tools = lead_tool_names()
        excluded = {
            "bash",
            "write_file",
            "edit_file",
            "task",
            "background_run",
            "check_background",
            "claim_task",
            "idle",
            "spawn_teammate",
            "update_ledgers",
            "validate_character_card_updates",
            "update_character_cards",
            "init_graph_schema",
            "update_graph",
            "draft_chapter_finalization",
            "write_ledger_finalization_draft",
            "write_character_card_finalization_draft",
            "write_graph_finalization_draft",
            "graph_read_cypher",
            "get_graph_context",
            "lookup_graph",
        }

        self.assertTrue(excluded.isdisjoint(lead_tools))
        self.assertNotIn("task", lead_tools)

    def test_fixed_teammate_tools_exclude_bash(self):
        plan_tools = fixed_teammate_tool_names("plan_agent")
        writer_tools = fixed_teammate_tool_names("writer_agent")
        finalize_tools = fixed_teammate_tool_names("finalize_agent")

        self.assertNotIn("bash", plan_tools)
        self.assertNotIn("bash", writer_tools)
        self.assertNotIn("bash", finalize_tools)
        self.assertIn("ask_graph_explorer", plan_tools)
        self.assertIn("ask_graph_explorer", writer_tools)
        self.assertIn("ask_graph_explorer", finalize_tools)
        self.assertIn("resolve_character_ids", plan_tools)
        self.assertIn("resolve_character_ids", writer_tools)
        self.assertIn("resolve_character_ids", finalize_tools)
        self.assertIn("TodoWrite", plan_tools)
        self.assertIn("TodoWrite", writer_tools)
        self.assertIn("TodoWrite", finalize_tools)
        self.assertIn("ask_user", plan_tools)
        self.assertIn("ask_user", writer_tools)
        self.assertIn("ask_user", finalize_tools)
        for tool_name in ("shift_story_date", "compare_story_time", "calculate"):
            self.assertIn(tool_name, plan_tools)
            self.assertIn(tool_name, writer_tools)
            self.assertIn(tool_name, finalize_tools)
        self.assertNotIn("graph_read_cypher", plan_tools)
        self.assertNotIn("graph_read_cypher", writer_tools)
        self.assertNotIn("graph_read_cypher", finalize_tools)
        self.assertNotIn("get_graph_context", plan_tools)
        self.assertNotIn("get_graph_context", writer_tools)
        self.assertNotIn("get_graph_context", finalize_tools)
        self.assertNotIn("lookup_graph", plan_tools)
        self.assertNotIn("lookup_graph", writer_tools)
        self.assertNotIn("lookup_graph", finalize_tools)
        self.assertIn("write_file", plan_tools)
        self.assertIn("write_file", writer_tools)
        self.assertNotIn("write_file", finalize_tools)
        self.assertIn("task", plan_tools)
        self.assertIn("task", writer_tools)
        self.assertIn("task", finalize_tools)
        self.assertNotIn("draft_chapter_finalization", finalize_tools)
        self.assertIn("write_ledger_finalization_draft", finalize_tools)
        self.assertIn("write_character_card_finalization_draft", finalize_tools)
        self.assertIn("write_graph_finalization_draft", finalize_tools)

    def test_owned_task_auto_claim_behavior(self):
        writer_owned = {"status": "pending", "owner": "writer_agent", "blockedBy": []}
        plan_owned = {"status": "pending", "owner": "plan_agent", "blockedBy": []}

        self.assertTrue(can_auto_claim_task("writer_agent", writer_owned))
        self.assertFalse(can_auto_claim_task("writer_agent", plan_owned))

    def test_fixed_teammates_do_not_auto_claim_ownerless_tasks(self):
        ownerless = {"status": "pending", "owner": None, "blockedBy": []}

        self.assertFalse(can_auto_claim_task("plan_agent", ownerless))
        self.assertFalse(can_auto_claim_task("writer_agent", ownerless))
        self.assertFalse(can_auto_claim_task("finalize_agent", ownerless))

    def test_owner_scoped_task_update(self):
        finalize_owned = {"status": "in_progress", "owner": "finalize_agent", "blockedBy": []}

        self.assertTrue(can_update_task("finalize_agent", finalize_owned))
        self.assertFalse(can_update_task("writer_agent", finalize_owned))

    def test_fixed_claim_permissions_are_owner_aware(self):
        ownerless = {"status": "pending", "owner": None, "blockedBy": []}
        plan_owned = {"status": "pending", "owner": "plan_agent", "blockedBy": []}

        self.assertFalse(can_claim_task("writer_agent", ownerless))
        self.assertTrue(can_claim_task("plan_agent", plan_owned))
        self.assertFalse(can_claim_task("writer_agent", plan_owned))
        self.assertTrue(can_claim_task("generic_teammate", ownerless))

    def test_role_specific_write_path_restrictions(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            plan_ok = (root / "planning" / "outlines" / "chapters" / "CH-002.md")
            plan_bad = (root / "chapters" / "chapter_2.md")
            writer_ok = (root / "chapters" / "chapter_2.md")
            writer_bad = (root / "planning" / "outlines" / "chapters" / "CH-002.md")

            self.assertTrue(can_write_path("plan_agent", plan_ok, root))
            # plan_agent write_roots=["."], can write anywhere in workspace
            self.assertTrue(can_write_path("plan_agent", plan_bad, root))
            self.assertTrue(can_write_path("writer_agent", writer_ok, root))
            self.assertFalse(can_write_path("writer_agent", writer_bad, root))
            self.assertFalse(can_write_path("finalize_agent", writer_ok, root))


if __name__ == "__main__":
    unittest.main()
