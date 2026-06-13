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
        self.assertIn("finalize_agent", message)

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

        draft_dir = self.root / "planning" / "finalizations" / "CH-002"
        draft_path = draft_dir / "finalization.json"
        self.assertTrue(draft_path.exists())
        self.assertTrue((draft_dir / "ledger_actions.json").exists())
        self.assertTrue((draft_dir / "card_actions.json").exists())
        self.assertTrue((draft_dir / "graph_actions.json").exists())
        self.assertEqual("draft", plan["status"])
        self.assertEqual([], plan["card_actions"])
        self.assertTrue(plan["validation"]["ledger"]["ok"])
        self.assertTrue(plan["validation"]["cards"]["ok"])
        self.assertTrue(plan["validation"]["graph"]["ok"])
        saved = json.loads(draft_path.read_text(encoding="utf-8"))
        self.assertEqual("CH-002", saved["chapter_id"])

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

    def test_write_domain_drafts_create_review_folder_without_extractor(self):
        self.write_chapter(2)
        self.write_base_card("alice")

        ledger_plan = self.manager.write_domain_draft(
            "ledger",
            "CH-002",
            "chapters/chapter_2.md",
            [self.ledger_add_action()],
            summary="Chapter two creates new pressure.",
        )
        self.manager.write_domain_draft(
            "cards",
            "CH-002",
            "chapters/chapter_2.md",
            [self.card_update_action()],
        )
        plan = self.manager.write_domain_draft(
            "graph",
            "CH-002",
            "chapters/chapter_2.md",
            [self.graph_action()],
        )

        draft_dir = self.root / "planning" / "finalizations" / "CH-002"
        self.assertEqual(draft_dir, ledger_plan["draft_dir"])
        self.assertEqual(draft_dir, plan["draft_dir"])
        self.assertTrue((draft_dir / "finalization.json").exists())
        ledger_file = json.loads((draft_dir / "ledger_actions.json").read_text(encoding="utf-8"))
        card_file = json.loads((draft_dir / "card_actions.json").read_text(encoding="utf-8"))
        graph_file = json.loads((draft_dir / "graph_actions.json").read_text(encoding="utf-8"))
        self.assertEqual([self.ledger_add_action()], ledger_file["actions"])
        self.assertEqual([self.card_update_action()], card_file["actions"])
        self.assertEqual([self.graph_action()], graph_file["actions"])
        self.assertEqual("draft", plan["status"])
        self.assertTrue(plan["validation"]["ledger"]["ok"])
        self.assertTrue(plan["validation"]["cards"]["ok"])
        self.assertTrue(plan["validation"]["graph"]["ok"])

    def test_apply_reloads_domain_action_files_as_review_source(self):
        self.write_chapter(2)
        self.write_base_card("alice")
        self.manager.write_domain_draft(
            "ledger",
            "CH-002",
            "chapters/chapter_2.md",
            [self.ledger_add_action()],
        )
        self.manager.write_domain_draft(
            "cards",
            "CH-002",
            "chapters/chapter_2.md",
            [self.card_update_action()],
        )
        self.manager.write_domain_draft(
            "graph",
            "CH-002",
            "chapters/chapter_2.md",
            [self.graph_action()],
        )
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
        draft_path = self.root / "planning" / "finalizations" / "CH-002" / "finalization.json"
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
        draft_path = self.root / "planning" / "finalizations" / "CH-002" / "card_actions.json"
        draft_path.write_text(
            json.dumps(
                {"chapter_id": plan["chapter_id"], "domain": "cards", "actions": [{"op": "update", "id": "ghost", "old_content": "# ghost old", "new_content": "# ghost new"}]},
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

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
        draft_path = self.root / "planning" / "finalizations" / "CH-002" / "card_actions.json"
        draft_path.write_text(
            json.dumps(
                {
                    "chapter_id": plan["chapter_id"],
                    "domain": "cards",
                    "actions": [{"op": "update", "id": "alice", "sections": {"voice": "- old shape"}}],
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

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

    def test_write_ledger_domain_draft_auto_injects_old_for_update(self):
        """write_domain_draft wraps ledger update actions into old/new structure."""
        from novel_ledgers import update_ledgers

        self.write_chapter(2)
        # Create a ledger first
        add_result = update_ledgers(
            self.ledger_root,
            "CH-001",
            [
                {
                    "op": "add",
                    "ledger": "desire",
                    "title": "Original Title",
                    "graph_refs": ["event:seed"],
                    "note": "seed note",
                    "usage": ["use A"],
                    "taboo": ["taboo A"],
                }
            ],
        )
        self.assertTrue(add_result["ok"], add_result)
        ledger_id = next(iter(add_result["created_ids"].values()))

        # Write ledger domain draft with flat update format (AI provides this)
        self.manager.write_domain_draft(
            "ledger",
            "CH-002",
            "chapters/chapter_2.md",
            [
                {
                    "op": "update",
                    "id": ledger_id,
                    "note": "CH-002: updated note",
                    "graph_refs": ["event:new_ref"],
                }
            ],
        )

        # Verify the saved draft has old/new structure
        draft_path = self.root / "planning" / "finalizations" / "CH-002" / "ledger_actions.json"
        saved = json.loads(draft_path.read_text(encoding="utf-8"))
        update_action = saved["actions"][0]
        self.assertIn("old", update_action)
        self.assertIn("new", update_action)
        # old contains disk values
        self.assertEqual("Original Title", update_action["old"]["title"])
        self.assertEqual("seed note", update_action["old"]["note"])
        self.assertEqual(["event:seed"], update_action["old"]["graph_refs"])
        self.assertEqual(["use A"], update_action["old"]["usage"])
        # new contains AI-provided fields
        self.assertEqual("CH-002: updated note", update_action["new"]["note"])
        self.assertEqual(["event:new_ref"], update_action["new"]["graph_refs"])

    def test_write_ledger_domain_draft_add_actions_not_wrapped(self):
        """add actions should not be wrapped with old/new."""
        self.write_chapter(2)

        self.manager.write_domain_draft(
            "ledger",
            "CH-002",
            "chapters/chapter_2.md",
            [self.ledger_add_action()],
        )

        draft_path = self.root / "planning" / "finalizations" / "CH-002" / "ledger_actions.json"
        saved = json.loads(draft_path.read_text(encoding="utf-8"))
        add_action = saved["actions"][0]
        self.assertNotIn("old", add_action)
        self.assertNotIn("new", add_action)
        self.assertEqual("add", add_action["op"])


class GraphOldNewInjectionTests(unittest.TestCase):
    """Tests for graph domain write_domain_draft auto old/new injection."""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)
        self.ledger_root = self.root / "ledgers"
        (self.root / "chapters").mkdir(parents=True)

    def write_chapter(self, number: int, text: str = "chapter text") -> Path:
        path = self.root / "chapters" / f"chapter_{number}.md"
        path.write_text(text, encoding="utf-8")
        return path

    def test_graph_upsert_node_is_converted_to_old_new(self):
        def fake_reader(kind, node_id):
            return {
                "kind": kind,
                "id": node_id,
                "project_id": "test-project",
                "uid": f"test-project:{node_id}",
                "title": "Old Title",
                "chapter_id": "CH-001",
            }

        manager = ChapterFinalizationManager(
            self.root, self.ledger_root, project_id="test-project", graph_node_reader=fake_reader,
        )
        self.write_chapter(2)

        manager.write_domain_draft(
            "graph",
            "CH-002",
            "chapters/chapter_2.md",
            [
                {
                    "op": "upsert_node",
                    "node": {
                        "kind": "Event",
                        "id": "EVT-002-01",
                        "title": "New Title",
                        "chapter_id": "CH-002",
                    },
                }
            ],
        )

        draft_path = self.root / "planning" / "finalizations" / "CH-002" / "graph_actions.json"
        saved = json.loads(draft_path.read_text(encoding="utf-8"))
        action = saved["actions"][0]
        self.assertEqual({"kind": "Event", "id": "EVT-002-01"}, action["node"])
        self.assertIn("old", action)
        self.assertIn("new", action)
        self.assertEqual("Old Title", action["old"]["title"])
        self.assertEqual("CH-001", action["old"]["chapter_id"])
        self.assertEqual("New Title", action["new"]["title"])
        self.assertEqual("CH-002", action["new"]["chapter_id"])
        self.assertNotIn("uid", action["old"])
        self.assertNotIn("project_id", action["old"])
        self.assertNotIn("kind", action["old"])
        self.assertNotIn("id", action["old"])

    def test_graph_non_upsert_node_actions_unaffected(self):
        def fake_reader(kind, node_id):
            return {"kind": kind, "id": node_id, "title": "X"}

        manager = ChapterFinalizationManager(
            self.root, self.ledger_root, project_id="test-project", graph_node_reader=fake_reader,
        )
        self.write_chapter(2)

        rel_action = {
            "op": "upsert_relationship",
            "from_id": "CH-002",
            "to_id": "SCN-002-01",
            "type": "HAS_SCENE",
        }
        manager.write_domain_draft("graph", "CH-002", "chapters/chapter_2.md", [rel_action])

        draft_path = self.root / "planning" / "finalizations" / "CH-002" / "graph_actions.json"
        saved = json.loads(draft_path.read_text(encoding="utf-8"))
        self.assertEqual(rel_action, saved["actions"][0])
        self.assertNotIn("old", saved["actions"][0])
        self.assertNotIn("new", saved["actions"][0])

    def test_graph_injection_skipped_when_reader_not_configured(self):
        manager = ChapterFinalizationManager(
            self.root, self.ledger_root, project_id="test-project",
        )
        self.write_chapter(2)

        action = {
            "op": "upsert_node",
            "node": {"kind": "Event", "id": "EVT-002-01", "title": "Whatever"},
        }
        manager.write_domain_draft("graph", "CH-002", "chapters/chapter_2.md", [action])

        draft_path = self.root / "planning" / "finalizations" / "CH-002" / "graph_actions.json"
        saved = json.loads(draft_path.read_text(encoding="utf-8"))
        self.assertEqual(action, saved["actions"][0])
        self.assertNotIn("old", saved["actions"][0])
        self.assertNotIn("new", saved["actions"][0])

    def test_graph_reader_failure_marks_old_injection_failed(self):
        def failing_reader(kind, node_id):
            raise RuntimeError("neo4j down")

        manager = ChapterFinalizationManager(
            self.root, self.ledger_root, project_id="test-project", graph_node_reader=failing_reader,
        )
        self.write_chapter(2)

        manager.write_domain_draft(
            "graph",
            "CH-002",
            "chapters/chapter_2.md",
            [{"op": "upsert_node", "node": {"kind": "Event", "id": "EVT-002-01", "title": "X"}}],
        )

        draft_path = self.root / "planning" / "finalizations" / "CH-002" / "graph_actions.json"
        saved = json.loads(draft_path.read_text(encoding="utf-8"))
        action = saved["actions"][0]
        self.assertTrue(action.get("old_injection_failed"))
        self.assertEqual({}, action["old"])


if __name__ == "__main__":
    unittest.main()
