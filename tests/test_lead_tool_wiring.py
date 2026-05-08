import importlib
import json
import os
import unittest
from pathlib import Path


def _ask_graph_explorer_live_ready() -> bool:
    if os.getenv("RUN_ASK_GRAPH_EXPLORER_LIVE") != "1":
        return False
    if not os.getenv("MODEL_ID"):
        return False
    if not os.getenv("NEO4J_PASSWORD"):
        return False
    return bool(
        os.getenv("ANTHROPIC_API_KEY")
        or os.getenv("ANTHROPIC_AUTH_TOKEN")
        or os.getenv("ANTHROPIC_BASE_URL")
    )


class LeadToolWiringTests(unittest.TestCase):
    def test_lead_model_call_uses_narrowed_tool_variable(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "s_full.py").read_text(encoding="utf-8")

        self.assertIn("lead_tool_schemas = lead_tools()", source)
        self.assertIn('"tool_count": len(lead_tool_schemas)', source)
        self.assertIn("tools=lead_tool_schemas", source)
        self.assertNotIn("tools=TOOLS, max_tokens=8000,\n        )", source)

    def test_graph_explorer_profile_reuses_subagent_loop(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "s_full.py").read_text(encoding="utf-8")

        self.assertIn('"graph_explorer": {', source)
        self.assertIn('"prompt_name": "graph_explorer"', source)
        self.assertIn('"graph_read_cypher"', source)
        self.assertIn('return run_subagent(prompt, agent_type="graph_explorer")', source)

        profile_block = source.split('"graph_explorer": {', 1)[1].split("},", 1)[0]
        self.assertIn('"tool_names": ["graph_read_cypher"]', profile_block)
        self.assertNotIn('"get_graph_contract"', profile_block)
        self.assertNotIn('"get_graph_context"', profile_block)
        self.assertNotIn('"lookup_graph"', profile_block)
        self.assertNotIn('"read_file"', profile_block)

    def test_graph_explorer_tools_are_not_exposed_in_global_tools_list(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "s_full.py").read_text(encoding="utf-8")

        tools_block = source.split("TOOLS = [", 1)[1].split("def tool_schemas_by_name", 1)[0]
        self.assertIn('"name": "ask_graph_explorer"', tools_block)
        self.assertNotIn('"name": "graph_read_cypher"', tools_block)
        self.assertNotIn('"name": "get_graph_contract"', tools_block)
        self.assertNotIn('"name": "get_graph_context"', tools_block)
        self.assertNotIn('"name": "lookup_graph"', tools_block)

    def test_finalization_drafting_uses_graph_explorer_context(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "s_full.py").read_text(encoding="utf-8")

        draft_block = source.split("def run_draft_chapter_finalization", 1)[1].split("# === SECTION: todos", 1)[0]
        repl_block = source.split('if query.strip().startswith("/chapter_done"):', 1)[1].split('if query.strip().startswith("/finalize_apply"):', 1)[0]
        self.assertIn("run_chapter_finalization_graph_context", draft_block)
        self.assertIn("run_chapter_finalization_graph_context", repl_block)
        self.assertNotIn("run_get_graph_context", draft_block)
        self.assertNotIn("run_get_graph_context", repl_block)


@unittest.skipUnless(
    _ask_graph_explorer_live_ready(),
    "Set RUN_ASK_GRAPH_EXPLORER_LIVE=1 with MODEL_ID, NEO4J_PASSWORD, and Anthropic auth/base URL to run live smoke.",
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


if __name__ == "__main__":
    unittest.main()
