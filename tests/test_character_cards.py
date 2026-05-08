import tempfile
import unittest
from pathlib import Path

from character_cards import get_character_cards
from character_cards import update_character_cards
from character_cards import validate_character_card_updates


def sample_card_text(name: str, note: str = "baseline") -> str:
    return f"# {name}\n\n- note: {note}\n\n## Dark Vectors\n- authored freeform text"


class CharacterCardsTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)

    def write_card(self, character_id: str = "alice", content: str | None = None):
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
        revised = "# Alice Revised\n\nfreeform author rewrite"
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
                    "content": revised,
                }
            ],
        )
        self.assertTrue(update_result["ok"], update_result)
        card_path = self.root / "characters" / "base" / "alice.md"
        self.assertEqual(revised, card_path.read_text(encoding="utf-8"))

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


if __name__ == "__main__":
    unittest.main()
