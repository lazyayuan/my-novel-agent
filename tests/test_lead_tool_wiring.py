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

    def test_graph_explorer_profile_reuses_subagent_loop(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "s_full.py").read_text(encoding="utf-8")

        self.assertIn('"graph_explorer": {', source)
        self.assertIn('"prompt_name": "graph_explorer"', source)
        self.assertIn('"graph_read_cypher"', source)
        self.assertIn('"get_graph_contract"', source)
        self.assertIn('return run_subagent(prompt, agent_type="graph_explorer")', source)

    def test_graph_explorer_tools_are_not_exposed_in_global_tools_list(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "s_full.py").read_text(encoding="utf-8")

        tools_block = source.split("TOOLS = [", 1)[1].split("def tool_schemas_by_name", 1)[0]
        self.assertIn('"name": "ask_graph_explorer"', tools_block)
        self.assertNotIn('"name": "graph_read_cypher"', tools_block)
        self.assertNotIn('"name": "get_graph_contract"', tools_block)


if __name__ == "__main__":
    unittest.main()
