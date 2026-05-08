import json
import tempfile
import unittest
from pathlib import Path

from chapter_finalization import ChapterFinalizationManager


def finalizer_payload(summary="Chapter summary", ledger_actions=None, card_actions=None, graph_actions=None):
    payload = {
        "summary": summary,
        "ledger_actions": ledger_actions if ledger_actions is not None else [],
        "graph_actions": graph_actions if graph_actions is not None else [],
        "warnings": [],
    }
    if card_actions is not None:
        payload["card_actions"] = card_actions
    return payload


def base_card_text(character_id: str, name: str = "Alice", role: str = "deuteragonist") -> str:
    return "\n".join([f"# {name} ({character_id})", "", f"- role: {role}", "", "Author maintained freeform markdown."])


class ChapterFinalizationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)
        self.ledger_root = self.root / "ledgers"
        (self.root / "chapters").mkdir(parents=True)
        self.manager = ChapterFinalizationManager(self.root, self.ledger_root, project_id="test-project")

    def write_chapter(self, number: int, text: str = "chapter text") -> Path:
        path = self.root / "chapters" / f"chapter_{number}.md"
        path.write_text(text, encoding="utf-8")
        return path

    def write_base_card(self, character_id: str = "alice"):
        card_path = self.root / "characters" / "base" / f"{character_id}.md"
        card_path.parent.mkdir(parents=True, exist_ok=True)
        card_path.write_text(base_card_text(character_id), encoding="utf-8")

    def ledger_add_action(self):
        return {
            "op": "add",
            "ledger": "desire",
            "title": "New Desire",
            "graph_refs": ["event:evt_002_001"],
            "note": "A new pull is created.",
        }

    def card_update_action(self):
        return {
            "op": "update",
            "id": "alice",
            "content": "# Alice\n\n- relationships: wary trust hardens into suspicion",
        }

    def graph_action(self):
        return {
            "op": "upsert_node",
            "node": {
                "kind": "Event",
                "id": "EVT-002-01",
                "title": "A new event",
                "chapter_id": "CH-002",
            },
        }

    def timeline_graph_actions(self):
        return [
            {
                "op": "upsert_node",
                "node": {
                    "kind": "TimePoint",
                    "id": "TP-002-01",
                    "label": "CH-002 opening",
                    "chapter_id": "CH-002",
                    "global_order": 2010,
                    "local_order": 1,
                    "certainty": "estimated",
                },
            },
            {
                "op": "upsert_relationship",
                "from_id": "TL-MAIN",
                "to_id": "TP-002-01",
                "type": "HAS_TIMEPOINT",
            },
            {
                "op": "upsert_relationship",
                "from_id": "EVT-002-01",
                "to_id": "TP-002-01",
                "type": "AT_TIME",
            },
        ]

    def test_ch001_is_legacy_baseline(self):
        self.write_chapter(1)

        rows = self.manager.chapter_status_rows()

        self.assertEqual("legacy_baseline", rows[0]["status"])
        self.assertIsNone(self.manager.first_unfinished_chapter())

    def test_guard_blocks_next_chapter_when_previous_chapter_needs_finalization(self):
        self.write_chapter(2)

        message = self.manager.guard_query("继续写下一章")

        self.assertIn("CH-002 is not finalized", message)
        self.assertIn("/chapter_done CH-002 chapters/chapter_2.md", message)

    def test_draft_chapter_writes_review_json_with_validation(self):
        self.write_chapter(2)

        plan = self.manager.draft_chapter(
            "CH-002",
            "chapters/chapter_2.md",
            lambda payload: finalizer_payload(
                ledger_actions=[self.ledger_add_action()],
                graph_actions=[self.graph_action()],
            ),
        )

        draft_path = self.root / "planning" / "finalizations" / "CH-002.json"
        self.assertTrue(draft_path.exists())
        self.assertEqual("draft", plan["status"])
        self.assertEqual([], plan["card_actions"])
        self.assertTrue(plan["validation"]["ledger"]["ok"])
        self.assertTrue(plan["validation"]["cards"]["ok"])
        self.assertTrue(plan["validation"]["graph"]["ok"])
        saved = json.loads(draft_path.read_text(encoding="utf-8"))
        self.assertEqual("CH-002", saved["chapter_id"])

    def test_draft_chapter_passes_provider_graph_context_to_finalizer(self):
        self.write_chapter(2)
        captured = {}

        def finalizer(payload):
            captured["graph_context"] = payload["graph_context"]
            return finalizer_payload()

        self.manager.draft_chapter(
            "CH-002",
            "chapters/chapter_2.md",
            finalizer,
            graph_context_provider=lambda chapter_id: f"explorer facts for {chapter_id}",
        )

        self.assertEqual("explorer facts for CH-002", captured["graph_context"])

    def test_draft_chapter_does_not_apply_mutations(self):
        self.write_chapter(2)
        self.write_base_card("alice")
        card_path = self.root / "characters" / "base" / "alice.md"
        before_text = card_path.read_text(encoding="utf-8")

        self.manager.draft_chapter(
            "CH-002",
            "chapters/chapter_2.md",
            lambda payload: finalizer_payload(
                ledger_actions=[self.ledger_add_action()],
                card_actions=[self.card_update_action()],
                graph_actions=[self.graph_action()],
            ),
        )

        after_text = card_path.read_text(encoding="utf-8")
        self.assertEqual(before_text, after_text)
        self.assertEqual([], list(self.ledger_root.rglob("*.md")))

    def test_draft_chapter_accepts_timeline_graph_actions(self):
        self.write_chapter(2)

        plan = self.manager.draft_chapter(
            "CH-002",
            "chapters/chapter_2.md",
            lambda payload: finalizer_payload(graph_actions=[self.graph_action(), *self.timeline_graph_actions()]),
        )

        self.assertEqual("draft", plan["status"])
        self.assertTrue(plan["validation"]["graph"]["ok"])
        self.assertIn("upsert_node:TP-002-01", plan["validation"]["graph"]["planned"])
        self.assertIn("upsert_relationship:TL-MAIN->TP-002-01", plan["validation"]["graph"]["planned"])

    def test_apply_treats_missing_card_actions_as_empty_for_backward_compatibility(self):
        self.write_chapter(2)
        self.manager.draft_chapter(
            "CH-002",
            "chapters/chapter_2.md",
            lambda payload: finalizer_payload(ledger_actions=[self.ledger_add_action()]),
        )
        draft_path = self.root / "planning" / "finalizations" / "CH-002.json"
        saved = json.loads(draft_path.read_text(encoding="utf-8"))
        saved.pop("card_actions", None)
        saved.pop("card_status", None)
        draft_path.write_text(json.dumps(saved, ensure_ascii=False, indent=2), encoding="utf-8")

        result = self.manager.apply_chapter("CH-002")

        self.assertTrue(result["ok"], result)
        self.assertEqual("skipped", result["plan"]["card_status"])

    def test_apply_refuses_stale_draft_when_chapter_file_changed(self):
        chapter_path = self.write_chapter(2)
        self.manager.draft_chapter(
            "CH-002",
            "chapters/chapter_2.md",
            lambda payload: finalizer_payload(ledger_actions=[self.ledger_add_action()]),
        )
        chapter_path.write_text("changed chapter text", encoding="utf-8")

        result = self.manager.apply_chapter("CH-002")

        self.assertFalse(result["ok"])
        self.assertEqual("stale", result["plan"]["status"])
        self.assertEqual([], list(self.ledger_root.rglob("*.md")))

    def test_apply_updates_ledgers_cards_and_graph(self):
        self.write_chapter(2)
        self.write_base_card("alice")
        self.manager.draft_chapter(
            "CH-002",
            "chapters/chapter_2.md",
            lambda payload: finalizer_payload(
                ledger_actions=[self.ledger_add_action()],
                card_actions=[self.card_update_action()],
                graph_actions=[self.graph_action()],
            ),
        )

        result = self.manager.apply_chapter(
            "CH-002",
            graph_apply=lambda actions: {"ok": True, "applied": ["upsert_node:EVT-002-01"], "errors": []},
        )

        self.assertTrue(result["ok"], result)
        self.assertEqual("finalized", result["plan"]["status"])
        self.assertEqual("applied", result["plan"]["ledger_status"])
        self.assertEqual("applied", result["plan"]["card_status"])
        self.assertEqual("applied", result["plan"]["graph_status"])
        self.assertTrue(list(self.ledger_root.rglob("DES-001.md")))
        updated_card = self.root / "characters" / "base" / "alice.md"
        self.assertIn("trust hardens into suspicion", updated_card.read_text(encoding="utf-8"))

    def test_card_validation_failure_blocks_apply(self):
        self.write_chapter(2)
        plan = self.manager.draft_chapter(
            "CH-002",
            "chapters/chapter_2.md",
            lambda payload: finalizer_payload(ledger_actions=[self.ledger_add_action()]),
        )
        draft_path = self.root / "planning" / "finalizations" / "CH-002.json"
        plan["card_actions"] = [{"op": "update", "id": "ghost", "content": "# ghost"}]
        draft_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")

        result = self.manager.apply_chapter("CH-002")

        self.assertFalse(result["ok"])
        self.assertEqual("draft_invalid", result["plan"]["status"])
        self.assertIn("missing card", result["errors"][0])
        self.assertEqual([], list(self.ledger_root.rglob("*.md")))

    def test_card_validation_rejects_missing_content(self):
        self.write_chapter(2)
        self.write_base_card("alice")
        plan = self.manager.draft_chapter(
            "CH-002",
            "chapters/chapter_2.md",
            lambda payload: finalizer_payload(ledger_actions=[self.ledger_add_action()]),
        )
        draft_path = self.root / "planning" / "finalizations" / "CH-002.json"
        plan["card_actions"] = [{"op": "update", "id": "alice", "sections": {"voice": "- old shape"}}]
        draft_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")

        result = self.manager.apply_chapter("CH-002")

        self.assertFalse(result["ok"])
        self.assertEqual("draft_invalid", result["plan"]["status"])
        self.assertIn("content", result["errors"][0].lower())

    def test_graph_failure_leaves_pending_and_retry_can_finalize(self):
        self.write_chapter(2)
        self.write_base_card("alice")
        self.manager.draft_chapter(
            "CH-002",
            "chapters/chapter_2.md",
            lambda payload: finalizer_payload(
                ledger_actions=[self.ledger_add_action()],
                card_actions=[self.card_update_action()],
                graph_actions=[self.graph_action()],
            ),
        )

        result = self.manager.apply_chapter(
            "CH-002",
            graph_apply=lambda actions: (_ for _ in ()).throw(RuntimeError("neo4j unavailable")),
        )

        self.assertTrue(result["ok"], result)
        self.assertEqual("graph_pending", result["plan"]["status"])
        self.assertEqual("applied", result["plan"]["ledger_status"])
        self.assertEqual("applied", result["plan"]["card_status"])
        self.assertEqual("pending", result["plan"]["graph_status"])
        self.assertIsNone(self.manager.guard_query("继续写下一章"))
        self.assertIn("Graph update pending", self.manager.graph_pending_notice("继续写下一章"))

        retry = self.manager.retry_graph(
            "CH-002",
            graph_apply=lambda actions: {"ok": True, "applied": ["upsert_node:EVT-002-01"], "errors": []},
        )

        self.assertTrue(retry["ok"], retry)
        self.assertEqual("finalized", retry["plan"]["status"])

    def test_skip_chapter_counts_as_complete(self):
        self.write_chapter(2)

        plan = self.manager.skip_chapter("CH-002", "manual seed already applied")

        self.assertEqual("skipped", plan["status"])
        self.assertEqual("skipped", plan["card_status"])
        self.assertIsNone(self.manager.guard_query("继续写下一章"))


if __name__ == "__main__":
    unittest.main()
