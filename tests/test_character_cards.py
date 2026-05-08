import tempfile
import unittest
from pathlib import Path

from character_cards import get_character_cards
from character_cards import load_character_card
from character_cards import update_character_cards
from character_cards import validate_character_card_updates


def sample_sections(dark_vector: str = "self-protective sarcasm") -> dict:
    return {
        "voice": "- short, clipped sentences\n- avoids ornate metaphors",
        "decision_rules": "- protect younger sister first\n- never reveal true panic in public",
        "dark_vectors": f"- {dark_vector}\n- transactional kindness under threat",
        "relationships": "- to PROTAGONIST: respect mixed with resentment",
        "forbidden_voice": "- no omniscient narrator language\n- no melodramatic declarations",
        "evolution_history": "- CH-001: baseline card created",
    }


def render_card(front_matter: dict, sections: dict) -> str:
    lines = ["---"]
    for key, value in front_matter.items():
        lines.append(f"{key}: {value}")
    lines.append("---")
    lines.append("")
    for key, heading in (
        ("voice", "Voice"),
        ("decision_rules", "Decision Rules"),
        ("dark_vectors", "Dark Vectors"),
        ("relationships", "Relationships"),
        ("forbidden_voice", "Forbidden Voice"),
        ("evolution_history", "Evolution History"),
    ):
        if key not in sections:
            continue
        body = sections[key]
        lines.append(f"## {heading}")
        lines.append(body)
        lines.append("")
    return "\n".join(lines)


class CharacterCardsTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)

    def write_card(self, character_id: str = "alice", sections: dict | None = None):
        card_dir = self.root / "characters" / "base"
        card_dir.mkdir(parents=True, exist_ok=True)
        payload = render_card(
            {"id": character_id, "name": "Alice", "role": "deuteragonist"},
            sections or sample_sections(),
        )
        (card_dir / f"{character_id}.md").write_text(payload, encoding="utf-8")

    def test_load_valid_base_card(self):
        self.write_card()

        card = load_character_card(self.root, "alice")

        self.assertEqual("alice", card.character_id)
        self.assertEqual("Alice", card.front_matter["name"])
        self.assertIn("protect younger sister", card.sections["decision_rules"])

    def test_reject_incomplete_base_card(self):
        bad_sections = sample_sections()
        bad_sections.pop("forbidden_voice")
        self.write_card(sections=bad_sections)

        with self.assertRaises(ValueError):
            load_character_card(self.root, "alice")

    def test_render_runtime_cards_with_context(self):
        self.write_card()
        runtime = get_character_cards(
            self.root,
            chapter_id="CH-002",
            character_ids=["alice"],
            chapter_outline="CH-002 task: force Alice to choose between debt and loyalty.",
            ledger_brief="DES-001 pressure is rising.",
            graph_context="- alice believes PROTAGONIST betrayed her.",
            dark_vector_activation={"alice": ["self-protective sarcasm"]},
        )

        self.assertIn("# Runtime Character Cards: CH-002", runtime)
        self.assertIn("DES-001 pressure is rising.", runtime)
        self.assertIn("Activated triggers:", runtime)
        self.assertIn("self-protective sarcasm", runtime)
        self.assertIn("never violate established facts or cognition locks", runtime)

    def test_runtime_cards_do_not_invent_or_fetch_missing_graph_context(self):
        self.write_card()

        runtime = get_character_cards(
            self.root,
            chapter_id="CH-002",
            character_ids=["alice"],
        )

        self.assertIn("### Graph Context", runtime)
        self.assertIn("- No graph context provided.", runtime)

    def test_dark_vector_activation_must_exist_in_base_card(self):
        self.write_card()
        with self.assertRaises(ValueError):
            get_character_cards(
                self.root,
                chapter_id="CH-002",
                character_ids=["alice"],
                dark_vector_activation={"alice": ["unknown trigger"]},
            )

    def test_validate_updates_dry_run_does_not_write_files(self):
        result = validate_character_card_updates(
            self.root,
            "CH-002",
            [
                {
                    "op": "add",
                    "id": "alice",
                    "name": "Alice",
                    "role": "deuteragonist",
                    "sections": sample_sections(),
                    "evolution_note": "first introduction",
                }
            ],
        )

        self.assertTrue(result["ok"], result)
        self.assertEqual(["add:alice"], result["planned"])
        self.assertEqual([], list((self.root / "characters").rglob("*.md")))

    def test_staged_update_add_and_update(self):
        add_result = update_character_cards(
            self.root,
            "CH-002",
            [
                {
                    "op": "add",
                    "id": "alice",
                    "name": "Alice",
                    "role": "deuteragonist",
                    "sections": sample_sections(),
                    "evolution_note": "first introduction",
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
                    "sections": {"voice": "- clipped and dry\n- occasional biting irony"},
                    "evolution_note": "voice hardens after betrayal",
                }
            ],
        )
        self.assertTrue(update_result["ok"], update_result)
        card = load_character_card(self.root, "alice")
        self.assertIn("voice hardens after betrayal", card.sections["evolution_history"])
        self.assertIn("occasional biting irony", card.sections["voice"])

    def test_invalid_batch_has_no_mutation(self):
        result = update_character_cards(
            self.root,
            "CH-002",
            [
                {
                    "op": "add",
                    "id": "alice",
                    "name": "Alice",
                    "role": "deuteragonist",
                    "sections": sample_sections(),
                },
                {
                    "op": "add",
                    "id": "bob",
                    "name": "Bob",
                    "sections": sample_sections(),
                },
            ],
        )

        self.assertFalse(result["ok"])
        self.assertIn("missing identity fields", result["errors"][0])
        self.assertEqual([], list((self.root / "characters").rglob("*.md")))


if __name__ == "__main__":
    unittest.main()
