import json
import hashlib
import tempfile
import unittest
from pathlib import Path

import chapter_finalization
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
            "old_content": "- role: deuteragonist",
            "new_content": "- role: deuteragonist\n- relationships: wary trust hardens into suspicion",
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
                    "timeline_id": "TL-MAIN",
                    "calendar_date": "2003-04-02",
                    "day_part": "morning",
                    "precision": "day_part",
                    "display": "2003年4月2日早上",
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

    def write_domain_json(self, chapter_id: str, domain: str, actions: list, chapter_path: str = None):
        """Write a domain JSON file directly (simulates agent writing draft)."""
        from chapter_finalization import CANONICAL_DOMAIN_DRAFTS
        spec_map = {s["label"]: s for s in CANONICAL_DOMAIN_DRAFTS}
        spec = spec_map.get(domain)
        if not spec:
            # Try by field name
            for s in CANONICAL_DOMAIN_DRAFTS:
                if s["field"] == domain or s["label"] == domain:
                    spec = s
                    break
        if not spec:
            raise ValueError(f"Unknown domain: {domain}")
        draft_dir = self.manager.draft_dir(chapter_id)
        draft_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "chapter_id": chapter_id,
            "domain": spec["label"],
            "actions": actions,
        }
        if chapter_path:
            payload["chapter_path"] = chapter_path
        (draft_dir / spec["filename"]).write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )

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

    def test_chapter_reference_validates_without_writing_draft(self):
        self.write_chapter(2, "final chapter text")

        self.assertTrue(hasattr(self.manager, "chapter_reference"))
        reference = self.manager.chapter_reference("CH-002", "chapters/chapter_2.md")

        self.assertEqual("CH-002", reference["chapter_id"])
        self.assertEqual("chapters/chapter_2.md", reference["chapter_path"])
        self.assertEqual(
            hashlib.sha256("final chapter text".encode("utf-8")).hexdigest(),
            reference["chapter_hash"],
        )
        self.assertFalse((self.root / "planning" / "finalizations" / "CH-002").exists())

    def test_build_finalization_task_request_targets_graph_agent(self):
        self.assertTrue(hasattr(chapter_finalization, "build_finalization_task_request"))

        request = chapter_finalization.build_finalization_task_request("CH-002", "chapters/chapter_2.md")

        self.assertEqual("graph_agent", request["owner"])
        self.assertIn("CH-002", request["subject"])
        self.assertIn("chapters/chapter_2.md", request["context"])
        self.assertIn("write_file", request["context"])
        self.assertNotIn("write_ledger_finalization_draft", request["context"])
        self.assertNotIn("write_character_card_finalization_draft", request["context"])
        self.assertNotIn("write_graph_finalization_draft", request["context"])
        self.assertIn("/finalize_apply CH-002", request["context"])

    def test_load_plan_reads_domain_json_files(self):
        """_load_plan builds a plan from three independent domain JSON files."""
        self.write_chapter(2)
        self.write_base_card("alice")
        self.write_domain_json("CH-002", "ledger", [self.ledger_add_action()], "chapters/chapter_2.md")
        self.write_domain_json("CH-002", "cards", [self.card_update_action()])
        self.write_domain_json("CH-002", "graph", [self.graph_action()])

        plan = self.manager._load_plan("CH-002")

        self.assertEqual("CH-002", plan["chapter_id"])
        self.assertEqual([self.ledger_add_action()], plan["ledger_actions"])
        self.assertEqual([self.card_update_action()], plan["card_actions"])
        self.assertEqual([self.graph_action()], plan["graph_actions"])
        self.assertEqual("chapters/chapter_2.md", plan["chapter_path"])
        self.assertIsNotNone(plan["chapter_hash"])
        self.assertEqual("draft", plan["status"])
        self.assertTrue(plan["validation"]["ledger"]["ok"])
        self.assertTrue(plan["validation"]["cards"]["ok"])
        self.assertTrue(plan["validation"]["graph"]["ok"])

    def test_load_plan_partial_domain_files(self):
        """_load_plan works with only some domain files present."""
        self.write_chapter(2)
        self.write_domain_json("CH-002", "graph", [self.graph_action()], "chapters/chapter_2.md")

        plan = self.manager._load_plan("CH-002")

        self.assertEqual([], plan["ledger_actions"])
        self.assertEqual([], plan["card_actions"])
        self.assertEqual([self.graph_action()], plan["graph_actions"])

    def test_apply_with_domain_json_files(self):
        """apply_chapter reads from domain JSON files and applies actions."""
        self.write_chapter(2)
        self.write_base_card("alice")
        self.write_domain_json("CH-002", "ledger", [self.ledger_add_action()], "chapters/chapter_2.md")
        self.write_domain_json("CH-002", "cards", [self.card_update_action()])
        self.write_domain_json("CH-002", "graph", [self.graph_action()])

        result = self.manager.apply_chapter(
            "CH-002",
            graph_apply=lambda actions: {"ok": True, "applied": [action["op"] for action in actions], "errors": []},
        )

        self.assertTrue(result["ok"], result)
        self.assertEqual("finalized", result["plan"]["status"])
        self.assertEqual("applied", result["plan"]["ledger_status"])
        self.assertEqual("applied", result["plan"]["card_status"])
        self.assertEqual("applied", result["plan"]["graph_status"])
        self.assertTrue(list(self.ledger_root.rglob("DES-001.md")))
        updated_card = self.root / "characters" / "base" / "alice.md"
        self.assertIn("trust hardens into suspicion", updated_card.read_text(encoding="utf-8"))

    def test_apply_reloads_domain_action_files(self):
        """apply_chapter reloads domain JSON files, picking up any edits."""
        self.write_chapter(2)
        self.write_base_card("alice")
        self.write_domain_json("CH-002", "ledger", [self.ledger_add_action()], "chapters/chapter_2.md")
        self.write_domain_json("CH-002", "cards", [self.card_update_action()])
        self.write_domain_json("CH-002", "graph", [self.graph_action()])
        # Edit graph actions file to add timeline actions
        graph_actions_path = self.root / "planning" / "finalizations" / "CH-002" / "graph_actions.json"
        edited_graph_actions = {
            "chapter_id": "CH-002",
            "domain": "graph",
            "actions": [self.graph_action(), *self.timeline_graph_actions()],
        }
        graph_actions_path.write_text(json.dumps(edited_graph_actions, ensure_ascii=False, indent=2), encoding="utf-8")

        result = self.manager.apply_chapter(
            "CH-002",
            graph_apply=lambda actions: {"ok": True, "applied": [action["op"] for action in actions], "errors": []},
        )

        self.assertTrue(result["ok"], result)
        self.assertEqual("finalized", result["plan"]["status"])
        self.assertIn("TP-002-01", json.dumps(result["plan"]["graph_actions"], ensure_ascii=False))

    def test_apply_treats_missing_card_actions_as_empty(self):
        """apply treats missing card_actions domain file as empty."""
        self.write_chapter(2)
        self.write_domain_json("CH-002", "ledger", [self.ledger_add_action()], "chapters/chapter_2.md")

        result = self.manager.apply_chapter("CH-002")

        self.assertTrue(result["ok"], result)
        self.assertEqual("skipped", result["plan"]["card_status"])

    def test_apply_refuses_stale_draft_when_chapter_file_changed(self):
        chapter_path = self.write_chapter(2)
        self.write_domain_json("CH-002", "ledger", [self.ledger_add_action()], "chapters/chapter_2.md")
        # First apply succeeds and writes chapter_hash to finalization.json
        result1 = self.manager.apply_chapter("CH-002")
        self.assertTrue(result1["ok"], result1)
        # Now change the chapter file
        chapter_path.write_text("changed chapter text", encoding="utf-8")

        # Second apply should detect stale because chapter_hash in finalization.json
        # doesn't match the new file hash
        result2 = self.manager.apply_chapter("CH-002")

        self.assertFalse(result2["ok"])
        self.assertEqual("stale", result2["plan"]["status"])

    def test_card_validation_failure_blocks_apply(self):
        self.write_chapter(2)
        self.write_domain_json("CH-002", "ledger", [self.ledger_add_action()], "chapters/chapter_2.md")
        self.write_domain_json("CH-002", "cards", [{"op": "update", "id": "ghost", "old_content": "# ghost old", "new_content": "# ghost new"}])

        result = self.manager.apply_chapter("CH-002")

        self.assertFalse(result["ok"])
        self.assertEqual("draft_invalid", result["plan"]["status"])
        self.assertIn("missing card", result["errors"][0])
        self.assertEqual([], list(self.ledger_root.rglob("*.md")))

    def test_card_validation_rejects_missing_content(self):
        self.write_chapter(2)
        self.write_base_card("alice")
        self.write_domain_json("CH-002", "ledger", [self.ledger_add_action()], "chapters/chapter_2.md")
        self.write_domain_json("CH-002", "cards", [{"op": "update", "id": "alice", "sections": {"voice": "- old shape"}}])

        result = self.manager.apply_chapter("CH-002")

        self.assertFalse(result["ok"])
        self.assertEqual("draft_invalid", result["plan"]["status"])
        self.assertIn("content", result["errors"][0].lower())

    def test_graph_failure_leaves_pending_and_retry_can_finalize(self):
        self.write_chapter(2)
        self.write_base_card("alice")
        self.write_domain_json("CH-002", "ledger", [self.ledger_add_action()], "chapters/chapter_2.md")
        self.write_domain_json("CH-002", "cards", [self.card_update_action()])
        self.write_domain_json("CH-002", "graph", [self.graph_action()])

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

    def test_domain_json_with_timeline_graph_actions(self):
        """Domain JSON can contain timeline graph actions."""
        self.write_chapter(2)
        self.write_domain_json("CH-002", "graph", [self.graph_action(), *self.timeline_graph_actions()], "chapters/chapter_2.md")

        plan = self.manager._load_plan("CH-002")

        self.assertEqual("draft", plan["status"])
        self.assertTrue(plan["validation"]["graph"]["ok"])
        self.assertIn("upsert_node:TP-002-01", plan["validation"]["graph"]["planned"])
        self.assertIn("upsert_relationship:TL-MAIN->TP-002-01", plan["validation"]["graph"]["planned"])


if __name__ == "__main__":
    unittest.main()
