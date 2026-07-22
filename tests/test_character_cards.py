import tempfile
import unittest
from pathlib import Path
from typing import List, Optional

from my_novel_agent.character_cards import get_character_cards
from my_novel_agent.character_cards import resolve_character_ids
from my_novel_agent.character_cards import update_character_cards
from my_novel_agent.character_cards import validate_character_card_updates


def sample_card_text(name: str, note: str = "baseline") -> str:
    return f"# {name}\n\n- note: {note}\n\n## Dark Vectors\n- authored freeform text"


def sample_card_with_identity(character_id: str, name: str, aliases: Optional[List[str]] = None) -> str:
    lines = [
        "---",
        f"id: {character_id}",
        f"name: {name}",
        "role: test",
    ]
    if aliases:
        lines.append("aliases:")
        for alias in aliases:
            lines.append(f"  - {alias}")
    lines.extend(
        [
            "---",
            "",
            f"# {name}",
            "",
            "## Dark Vectors",
            "- authored freeform text",
        ]
    )
    return "\n".join(lines)


class CharacterCardsTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)

    def write_card(self, character_id: str = "alice", content: Optional[str] = None):
        card_dir = self.root / "characters" / "base"
        card_dir.mkdir(parents=True, exist_ok=True)
        (card_dir / f"{character_id}.md").write_text(content or sample_card_text("Alice"), encoding="utf-8")

    def test_get_raw_card_markdown_for_single_id(self):
        payload = sample_card_text("Alice", note="single")
        self.write_card(content=payload)
        runtime = get_character_cards(self.root, character_ids=["alice"])
        self.assertEqual(payload, runtime)

    def test_get_raw_card_markdown_preserves_requested_order(self):
        alice = sample_card_text("Alice", note="A")
        bob = sample_card_text("Bob", note="B")
        self.write_card("alice", alice)
        self.write_card("bob", bob)
        runtime = get_character_cards(self.root, character_ids=["bob", "alice"])
        self.assertEqual(f"{bob}\n\n{alice}", runtime)

    def test_get_cards_requires_nonempty_ids(self):
        with self.assertRaises(ValueError):
            get_character_cards(self.root, character_ids=[])

    def test_get_cards_rejects_invalid_id(self):
        with self.assertRaises(ValueError):
            get_character_cards(self.root, character_ids=["../alice"])

    def test_get_cards_rejects_missing_card(self):
        self.write_card()
        with self.assertRaises(ValueError):
            get_character_cards(self.root, character_ids=["ghost"])

    def test_resolve_character_ids_by_front_matter_name(self):
        self.write_card("char_lin_muchen", sample_card_with_identity("char_lin_muchen", "林暮晨"))

        result = resolve_character_ids(self.root, names=[" 林暮晨 "])

        self.assertTrue(result["ok"], result)
        self.assertEqual("char_lin_muchen", result["matches"][0]["id"])
        self.assertEqual("name", result["matches"][0]["matched_on"])
        self.assertEqual([], result["unresolved"])
        self.assertEqual([], result["ambiguous"])

    def test_resolve_character_ids_by_alias(self):
        self.write_card("char_su_wanqing", sample_card_with_identity("char_su_wanqing", "苏晚晴", ["晚晴"]))

        result = resolve_character_ids(self.root, names=["晚晴"])

        self.assertTrue(result["ok"], result)
        self.assertEqual("char_su_wanqing", result["matches"][0]["id"])
        self.assertEqual("alias", result["matches"][0]["matched_on"])
        self.assertEqual("晚晴", result["matches"][0]["matched_value"])

    def test_resolve_character_ids_preserves_input_order(self):
        self.write_card("char_lin_muchen", sample_card_with_identity("char_lin_muchen", "林暮晨"))
        self.write_card("char_su_wanqing", sample_card_with_identity("char_su_wanqing", "苏晚晴"))

        result = resolve_character_ids(self.root, names=["苏晚晴", "林暮晨"])

        self.assertTrue(result["ok"], result)
        self.assertEqual(["char_su_wanqing", "char_lin_muchen"], [item["id"] for item in result["matches"]])

    def test_resolve_character_ids_reports_unresolved_names(self):
        self.write_card("char_lin_muchen", sample_card_with_identity("char_lin_muchen", "林暮晨"))

        result = resolve_character_ids(self.root, names=["不存在"])

        self.assertFalse(result["ok"], result)
        self.assertEqual([], result["matches"])
        self.assertEqual([{"input": "不存在"}], result["unresolved"])

    def test_resolve_character_ids_reports_ambiguous_aliases(self):
        self.write_card("char_first", sample_card_with_identity("char_first", "林一", ["小林"]))
        self.write_card("char_second", sample_card_with_identity("char_second", "林二", ["小林"]))

        result = resolve_character_ids(self.root, names=["小林"])

        self.assertFalse(result["ok"], result)
        self.assertEqual([], result["matches"])
        self.assertEqual("小林", result["ambiguous"][0]["input"])
        self.assertEqual(["char_first", "char_second"], [item["id"] for item in result["ambiguous"][0]["candidates"]])

    def test_resolve_character_ids_warns_for_invalid_card_without_crashing(self):
        self.write_card("broken", "# Missing front matter")
        self.write_card("char_lin_muchen", sample_card_with_identity("char_lin_muchen", "林暮晨"))

        result = resolve_character_ids(self.root, names=["林暮晨"])

        self.assertTrue(result["ok"], result)
        self.assertEqual("char_lin_muchen", result["matches"][0]["id"])
        self.assertTrue(result["warnings"], result)

    def test_validate_updates_dry_run_does_not_write_files(self):
        result = validate_character_card_updates(
            self.root,
            "CH-002",
            [
                {
                    "op": "add",
                    "id": "alice",
                    "content": sample_card_text("Alice", note="first introduction"),
                }
            ],
        )

        self.assertTrue(result["ok"], result)
        self.assertEqual(["add:alice"], result["planned"])
        self.assertEqual([], list((self.root / "characters").rglob("*.md")))

    def test_staged_update_add_and_update(self):
        initial = sample_card_text("Alice", note="initial")
        add_result = update_character_cards(
            self.root,
            "CH-002",
            [
                {
                    "op": "add",
                    "id": "alice",
                    "content": initial,
                }
            ],
        )
        self.assertTrue(add_result["ok"], add_result)

        update_result = update_character_cards(
            self.root,
            "CH-003",
            [
                {
                    "op": "update",
                    "id": "alice",
                    "old_content": "- note: initial",
                    "new_content": "- note: revised",
                }
            ],
        )
        self.assertTrue(update_result["ok"], update_result)
        card_path = self.root / "characters" / "base" / "alice.md"
        self.assertIn("- note: revised", card_path.read_text(encoding="utf-8"))

    def test_invalid_batch_has_no_mutation(self):
        result = update_character_cards(
            self.root,
            "CH-002",
            [
                {
                    "op": "add",
                    "id": "alice",
                    "content": sample_card_text("Alice"),
                },
                {
                    "op": "add",
                    "id": "bob",
                    "content": "   ",
                },
            ],
        )

        self.assertFalse(result["ok"])
        self.assertIn("content", result["errors"][0].lower())
        self.assertEqual([], list((self.root / "characters").rglob("*.md")))

    def test_reject_legacy_partial_update_shape_without_content(self):
        result = validate_character_card_updates(
            self.root,
            "CH-002",
            [{"op": "add", "id": "alice", "sections": {"voice": "- old shape"}}],
        )
        self.assertFalse(result["ok"])
        self.assertIn("content", result["errors"][0].lower())

    def test_update_with_old_content_new_content_succeeds(self):
        initial = sample_card_text("Alice", note="original note")
        self.write_card("alice", initial)

        result = update_character_cards(
            self.root,
            "CH-002",
            [
                {
                    "op": "update",
                    "id": "alice",
                    "old_content": "- note: original note",
                    "new_content": "- note: updated note",
                }
            ],
        )

        self.assertTrue(result["ok"], result)
        card_path = self.root / "characters" / "base" / "alice.md"
        card_text = card_path.read_text(encoding="utf-8")
        self.assertIn("- note: updated note", card_text)
        self.assertNotIn("- note: original note", card_text)
        # Verify partial replacement: rest of the file is preserved
        self.assertIn("# Alice", card_text)
        self.assertIn("Dark Vectors", card_text)

    def test_update_with_old_content_not_found_rejects(self):
        initial = sample_card_text("Alice", note="original note")
        self.write_card("alice", initial)

        result = update_character_cards(
            self.root,
            "CH-002",
            [
                {
                    "op": "update",
                    "id": "alice",
                    "old_content": "this text does not exist in the file",
                    "new_content": "- note: updated note",
                }
            ],
        )

        self.assertFalse(result["ok"])
        self.assertIn("conflict", result["errors"][0].lower())
        # File should be unchanged
        card_path = self.root / "characters" / "base" / "alice.md"
        self.assertIn("- note: original note", card_path.read_text(encoding="utf-8"))

    def test_update_requires_old_content(self):
        self.write_card("alice")

        result = validate_character_card_updates(
            self.root,
            "CH-002",
            [{"op": "update", "id": "alice", "new_content": "# Alice\n\nnew content"}],
        )

        self.assertFalse(result["ok"])
        self.assertIn("old_content", result["errors"][0].lower())

    def test_update_requires_new_content(self):
        self.write_card("alice")

        result = validate_character_card_updates(
            self.root,
            "CH-002",
            [{"op": "update", "id": "alice", "old_content": "# Alice\n\nold content"}],
        )

        self.assertFalse(result["ok"])
        self.assertIn("new_content", result["errors"][0].lower())

    def test_add_still_uses_content_field(self):
        result = update_character_cards(
            self.root,
            "CH-002",
            [{"op": "add", "id": "bob", "content": sample_card_text("Bob", note="new character")}],
        )

        self.assertTrue(result["ok"], result)
        card_path = self.root / "characters" / "base" / "bob.md"
        self.assertIn("- note: new character", card_path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
