import tempfile
import unittest
from pathlib import Path

from prompt_runtime import DYNAMIC_BOUNDARY
from prompt_runtime import PromptRuntime
from prompt_runtime import PromptRuntimeError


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
        self.assertLess(prompt.index("CORE"), prompt.index("RULES"))
        self.assertLess(prompt.index("RULES"), prompt.index("BODY"))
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

    def test_chapter_finalizer_prompt_can_be_loaded(self):
        self.write_section("novel_ledgers", "LEDGER RULES")
        self.write_section("novel_graph", "GRAPH RULES")
        self.write_agent(
            "chapter_finalizer",
            """---
name: chapter_finalizer
sections: [novel_ledgers, novel_graph]
dynamic: [runtime_context]
---
Return JSON only.
""",
        )
        runtime = self.make_runtime()

        prompt = runtime.build("chapter_finalizer", agent_name="chapter_finalizer", agent_role="finalizer")

        self.assertIn("LEDGER RULES", prompt)
        self.assertIn("GRAPH RULES", prompt)
        self.assertIn("Return JSON only.", prompt)
        self.assertIn("Role: finalizer", prompt)


if __name__ == "__main__":
    unittest.main()
