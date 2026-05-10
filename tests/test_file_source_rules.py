import tempfile
import unittest
from pathlib import Path

from file_source_rules import FileSourceRuleError
from file_source_rules import load_file_source_rules
from file_source_rules import validate_file_source_path


CANONICAL_RULES_TEXT = """Allowed file sources:
- `planning/outlines/global.md`: global story outline.
- `planning/outlines/volumes/<VOL-ID>.md`: volume outline, with IDs like `VOL-001`.
- `planning/outlines/chapters/<CH-ID>.md`: canonical chapter outline, with IDs like `CH-002`.
- `characters/base/<character_id>.md`: author-maintained base character cards.
- `ledgers/desire/<state>/<DES-ID>.md`: desire ledger entries.
- `ledgers/cost/<state>/<COST-ID>.md`: cost ledger entries.
- `ledgers/info_gap/<state>/<INFO-ID>.md`: information-gap ledger entries.
- `chapters/<chapter_file>.md`: chapter draft or final text.
- `planning/finalizations/<CH-ID>/finalization.json`: reviewed chapter finalization metadata.
- `planning/finalizations/<CH-ID>/ledger_actions.json`: reviewed ledger finalization draft.
- `planning/finalizations/<CH-ID>/card_actions.json`: reviewed character-card finalization draft.
- `planning/finalizations/<CH-ID>/graph_actions.json`: reviewed graph finalization draft.

Examples:
- Read the global outline with `read_file` path `planning/outlines/global.md`.
- Write a chapter draft with `write_file` path `chapters/chapter_2.md`.
"""


class FileSourceRulesTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)
        self.rules_path = self.root / "prompts" / "sections" / "read_file_sources.md"
        self.rules_path.parent.mkdir(parents=True, exist_ok=True)
        self.rules_path.write_text(CANONICAL_RULES_TEXT, encoding="utf-8")

    def test_loads_allowed_patterns_from_prompt_section(self):
        rules = load_file_source_rules(self.root)

        self.assertEqual(
            [
                "planning/outlines/global.md",
                "planning/outlines/volumes/<VOL-ID>.md",
                "planning/outlines/chapters/<CH-ID>.md",
                "characters/base/<character_id>.md",
                "ledgers/desire/<state>/<DES-ID>.md",
                "ledgers/cost/<state>/<COST-ID>.md",
                "ledgers/info_gap/<state>/<INFO-ID>.md",
                "chapters/<chapter_file>.md",
                "planning/finalizations/<CH-ID>/finalization.json",
                "planning/finalizations/<CH-ID>/ledger_actions.json",
                "planning/finalizations/<CH-ID>/card_actions.json",
                "planning/finalizations/<CH-ID>/graph_actions.json",
            ],
            [entry.pattern for entry in rules.entries],
        )

    def test_allows_paths_matching_declared_patterns(self):
        self.assertEqual(
            "planning/outlines/chapters/CH-002.md",
            validate_file_source_path(
                self.root,
                "read_file",
                "planning/outlines/chapters/CH-002.md",
            ).relative_path,
        )
        self.assertEqual(
            "ledgers/info_gap/locked/INFO-007.md",
            validate_file_source_path(
                self.root,
                "read_file",
                "ledgers/info_gap/locked/INFO-007.md",
            ).relative_path,
        )
        self.assertEqual(
            "chapters/chapter_2.md",
            validate_file_source_path(
                self.root,
                "write_file",
                "chapters/chapter_2.md",
            ).relative_path,
        )
        self.assertEqual(
            "planning/finalizations/CH-002/graph_actions.json",
            validate_file_source_path(
                self.root,
                "read_file",
                "planning/finalizations/CH-002/graph_actions.json",
            ).relative_path,
        )

    def test_rejects_paths_not_declared_in_prompt_section(self):
        with self.assertRaises(FileSourceRuleError) as ctx:
            validate_file_source_path(self.root, "read_file", "planning/chapter_2_plan.md")

        self.assertIn("not allowed by prompts/sections/read_file_sources.md", str(ctx.exception))

    def test_examples_do_not_become_allowed_patterns(self):
        self.rules_path.write_text(
            """Allowed file sources:
- `planning/outlines/global.md`: global story outline.

Examples:
- Read a chapter draft with `read_file` path `chapters/chapter_2.md`.
""",
            encoding="utf-8",
        )

        with self.assertRaises(FileSourceRuleError):
            validate_file_source_path(self.root, "read_file", "chapters/chapter_2.md")

    def test_validation_reads_updated_prompt_section_each_time(self):
        self.rules_path.write_text(
            """Allowed file sources:
- `planning/outlines/global.md`: global story outline.
""",
            encoding="utf-8",
        )
        with self.assertRaises(FileSourceRuleError):
            validate_file_source_path(self.root, "read_file", "chapters/chapter_2.md")

        self.rules_path.write_text(
            """Allowed file sources:
- `chapters/<chapter_file>.md`: chapter draft or final text.
""",
            encoding="utf-8",
        )

        self.assertEqual(
            "chapters/chapter_2.md",
            validate_file_source_path(self.root, "read_file", "chapters/chapter_2.md").relative_path,
        )

    def test_repository_prompt_section_has_only_canonical_rules_and_examples(self):
        repo_root = Path(__file__).resolve().parents[1]
        text = (repo_root / "prompts" / "sections" / "read_file_sources.md").read_text(encoding="utf-8")
        rules = load_file_source_rules(repo_root)

        self.assertNotIn("Read boundaries:", text)
        self.assertIn("Examples:", text)
        self.assertIn("read_file", text)
        self.assertIn("write_file", text)
        self.assertEqual(
            [
                "planning/outlines/global.md",
                "planning/outlines/volumes/<VOL-ID>.md",
                "planning/outlines/chapters/<CH-ID>.md",
                "characters/base/<character_id>.md",
                "ledgers/desire/<state>/<DES-ID>.md",
                "ledgers/cost/<state>/<COST-ID>.md",
                "ledgers/info_gap/<state>/<INFO-ID>.md",
                "chapters/<chapter_file>.md",
                "planning/finalizations/<CH-ID>/finalization.json",
                "planning/finalizations/<CH-ID>/ledger_actions.json",
                "planning/finalizations/<CH-ID>/card_actions.json",
                "planning/finalizations/<CH-ID>/graph_actions.json",
            ],
            [entry.pattern for entry in rules.entries],
        )


if __name__ == "__main__":
    unittest.main()
