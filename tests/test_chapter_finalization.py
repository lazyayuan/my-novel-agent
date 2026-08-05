import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

from my_novel_agent.chapter_finalization import (
    ChapterFinalizationManager,
    ChapterFinalizationError,
    FINALIZATION_SCHEMA_VERSION,
    DOMAIN_FILENAMES,
)


class ChapterFinalizationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)
        self.ledger_root = self.root / "ledgers"
        self.finalization_dir = self.root / "planning" / "finalizations"
        self.finalization_dir.mkdir(parents=True, exist_ok=True)
        self.manager = ChapterFinalizationManager(
            self.root, self.ledger_root, finalization_dir=self.finalization_dir, project_id="test-project"
        )

    # ------------------------------------------------------------------
    # Test helpers
    # ------------------------------------------------------------------

    def write_domain_json(self, domain: str, actions: list, chapter_id: str = None):
        """Write an action file directly into the finalization dir."""
        payload = {
            "schema_version": 1,
            "domain": domain,
            "actions": actions,
        }
        if chapter_id:
            payload["chapter_id"] = chapter_id
        path = self.finalization_dir / DOMAIN_FILENAMES[domain]
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    def write_bare_list_json(self, domain: str, actions: list):
        """Write an action file in bare-list (legacy) format."""
        path = self.finalization_dir / DOMAIN_FILENAMES[domain]
        path.write_text(json.dumps(actions, ensure_ascii=False, indent=2), encoding="utf-8")

    def ledger_add_action(self):
        return {
            "op": "add",
            "ledger": "desire",
            "title": "New Desire",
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

    # ------------------------------------------------------------------
    # load_plan
    # ------------------------------------------------------------------

    def test_load_plan_returns_none_when_missing(self):
        result = self.manager.load_plan()
        self.assertIsNone(result)

    def test_load_plan_returns_dict_when_present(self):
        plan_data = {
            "schema_version": FINALIZATION_SCHEMA_VERSION,
            "chapter_id": "CH-002",
            "chapter_path": "chapters/chapter_2.md",
            "chapter_hash": "abc123",
        }
        (self.finalization_dir / "finalization.json").write_text(
            json.dumps(plan_data), encoding="utf-8"
        )

        result = self.manager.load_plan()

        self.assertIsNotNone(result)
        self.assertEqual("CH-002", result["chapter_id"])
        self.assertEqual("chapters/chapter_2.md", result["chapter_path"])
        self.assertEqual("abc123", result["chapter_hash"])
        self.assertEqual(FINALIZATION_SCHEMA_VERSION, result["schema_version"])

    def test_load_plan_returns_none_on_corrupt_json(self):
        (self.finalization_dir / "finalization.json").write_text("not valid json{{", encoding="utf-8")

        result = self.manager.load_plan()

        self.assertIsNone(result)

    def test_load_plan_returns_none_for_non_dict_content(self):
        (self.finalization_dir / "finalization.json").write_text('[1, 2, 3]', encoding="utf-8")

        result = self.manager.load_plan()

        self.assertIsNone(result)

    # ------------------------------------------------------------------
    # save_plan
    # ------------------------------------------------------------------

    def test_save_plan_writes_correct_fields(self):
        self.manager.save_plan("CH-003", "chapters/chapter_3.md", "hash_abc")

        raw = json.loads((self.finalization_dir / "finalization.json").read_text(encoding="utf-8"))
        self.assertEqual(FINALIZATION_SCHEMA_VERSION, raw["schema_version"])
        self.assertEqual("CH-003", raw["chapter_id"])
        self.assertEqual("chapters/chapter_3.md", raw["chapter_path"])
        self.assertEqual("hash_abc", raw["chapter_hash"])

    def test_save_plan_creates_dir_if_missing(self):
        empty_dir = self.root / "empty_finalizations"
        mgr = ChapterFinalizationManager(
            self.root, self.ledger_root, finalization_dir=empty_dir, project_id="test-project"
        )

        mgr.save_plan("CH-001", "chapters/chapter_1.md", "hash1")

        self.assertTrue((empty_dir / "finalization.json").exists())

    def test_save_plan_overwrites_existing(self):
        self.manager.save_plan("CH-001", "chapters/chapter_1.md", "hash_old")
        self.manager.save_plan("CH-002", "chapters/chapter_2.md", "hash_new")

        plan = self.manager.load_plan()
        self.assertEqual("CH-002", plan["chapter_id"])
        self.assertEqual("hash_new", plan["chapter_hash"])

    # ------------------------------------------------------------------
    # update_chapter_id
    # ------------------------------------------------------------------

    def test_update_chapter_id_updates_existing_plan(self):
        self.manager.save_plan("CH-001", "chapters/chapter_1.md", "hash1")

        self.manager.update_chapter_id("CH-005")

        plan = self.manager.load_plan()
        self.assertEqual("CH-005", plan["chapter_id"])
        # Other fields preserved
        self.assertEqual("chapters/chapter_1.md", plan["chapter_path"])
        self.assertEqual("hash1", plan["chapter_hash"])

    def test_update_chapter_id_creates_plan_if_none(self):
        self.assertIsNone(self.manager.load_plan())

        self.manager.update_chapter_id("CH-007")

        plan = self.manager.load_plan()
        self.assertEqual("CH-007", plan["chapter_id"])
        self.assertEqual(FINALIZATION_SCHEMA_VERSION, plan["schema_version"])

    # ------------------------------------------------------------------
    # has_pending_actions
    # ------------------------------------------------------------------

    def test_has_pending_actions_false_when_no_files(self):
        self.assertFalse(self.manager.has_pending_actions())

    def test_has_pending_actions_true_when_domain_has_actions(self):
        self.write_domain_json("ledger", [self.ledger_add_action()])

        self.assertTrue(self.manager.has_pending_actions())

    def test_has_pending_actions_false_when_all_actions_empty(self):
        self.write_domain_json("ledger", [])
        self.write_domain_json("cards", [])
        self.write_domain_json("graph", [])

        self.assertFalse(self.manager.has_pending_actions())

    def test_has_pending_actions_true_when_one_of_many_nonempty(self):
        self.write_domain_json("ledger", [])
        self.write_domain_json("cards", [self.card_update_action()])
        self.write_domain_json("graph", [])

        self.assertTrue(self.manager.has_pending_actions())

    # ------------------------------------------------------------------
    # pending_summary
    # ------------------------------------------------------------------

    def test_pending_summary_empty_when_no_files(self):
        self.assertEqual({}, self.manager.pending_summary())

    def test_pending_summary_returns_counts_for_nonempty_domains(self):
        self.write_domain_json("ledger", [self.ledger_add_action()])
        self.write_domain_json("graph", [self.graph_action(), self.graph_action()])

        summary = self.manager.pending_summary()

        self.assertEqual({"ledger": 1, "graph": 2}, summary)
        self.assertNotIn("cards", summary)

    def test_pending_summary_excludes_empty_domains(self):
        self.write_domain_json("ledger", [])
        self.write_domain_json("cards", [self.card_update_action()])

        summary = self.manager.pending_summary()

        self.assertNotIn("ledger", summary)
        self.assertEqual({"cards": 1}, summary)

    # ------------------------------------------------------------------
    # apply_op
    # ------------------------------------------------------------------

    def test_apply_op_success_removes_op_from_file(self):
        ops = [self.ledger_add_action(), {"op": "add", "ledger": "cost", "title": "Cost 1"}]
        self.write_domain_json("ledger", ops)
        mock_apply = MagicMock(return_value={"ok": True, "applied": ["add:DES-xxx"], "errors": []})

        result = self.manager.apply_op("ledger", 0, ledger_apply=mock_apply)

        self.assertTrue(result["ok"])
        mock_apply.assert_called_once_with("CH-000", [ops[0]])
        # File should now have only the second op
        remaining = self.manager._load_actions("ledger")
        self.assertEqual(1, len(remaining))
        self.assertEqual("Cost 1", remaining[0]["title"])

    def test_apply_op_failure_keeps_op_in_file(self):
        ops = [self.ledger_add_action()]
        self.write_domain_json("ledger", ops)
        mock_apply = MagicMock(return_value={"ok": False, "applied": [], "errors": ["boom"]})

        result = self.manager.apply_op("ledger", 0, ledger_apply=mock_apply)

        self.assertFalse(result["ok"])
        remaining = self.manager._load_actions("ledger")
        self.assertEqual(1, len(remaining))

    def test_apply_op_out_of_range_returns_error(self):
        self.write_domain_json("ledger", [self.ledger_add_action()])
        mock_apply = MagicMock()

        result = self.manager.apply_op("ledger", 5, ledger_apply=mock_apply)

        self.assertFalse(result["ok"])
        self.assertTrue(any("out of range" in e for e in result["errors"]))
        mock_apply.assert_not_called()

    def test_apply_op_negative_index_returns_error(self):
        self.write_domain_json("ledger", [self.ledger_add_action()])
        mock_apply = MagicMock()

        result = self.manager.apply_op("ledger", -1, ledger_apply=mock_apply)

        self.assertFalse(result["ok"])
        mock_apply.assert_not_called()

    def test_apply_op_unknown_domain_raises(self):
        with self.assertRaises(ChapterFinalizationError):
            self.manager.apply_op("unknown", 0)

    def test_apply_op_uses_chapter_id_from_plan(self):
        self.manager.save_plan("CH-005", "chapters/chapter_5.md", "hash5")
        self.write_domain_json("ledger", [self.ledger_add_action()])
        mock_apply = MagicMock(return_value={"ok": True, "applied": [], "errors": []})

        self.manager.apply_op("ledger", 0, ledger_apply=mock_apply)

        mock_apply.assert_called_once_with("CH-005", [self.ledger_add_action()])

    def test_apply_op_cards_domain(self):
        self.write_domain_json("cards", [self.card_update_action()])
        mock_card = MagicMock(return_value={"ok": True, "applied": [], "errors": []})

        self.manager.apply_op("cards", 0, card_apply=mock_card)

        mock_card.assert_called_once_with("CH-000", [self.card_update_action()])

    def test_apply_op_graph_domain(self):
        self.write_domain_json("graph", [self.graph_action()])
        mock_graph = MagicMock(return_value={"ok": True, "applied": [], "errors": []})

        self.manager.apply_op("graph", 0, graph_apply=mock_graph)

        mock_graph.assert_called_once_with([self.graph_action()])

    # ------------------------------------------------------------------
    # apply_all
    # ------------------------------------------------------------------

    def test_apply_all_empty_returns_ok(self):
        self.write_domain_json("ledger", [])

        result = self.manager.apply_all("ledger", ledger_apply=MagicMock())

        self.assertTrue(result["ok"])
        self.assertEqual([], result["applied"])
        self.assertEqual([], result["errors"])

    def test_apply_all_applies_all_in_order(self):
        ops = [self.ledger_add_action(), {"op": "add", "ledger": "cost", "title": "Cost 1"}]
        self.write_domain_json("ledger", ops)
        call_log = []
        def mock_apply(cid, ops_arg):
            call_log.append(ops_arg)
            return {"ok": True, "applied": ["done"], "errors": []}

        result = self.manager.apply_all("ledger", ledger_apply=mock_apply)

        self.assertTrue(result["ok"])
        # Both ops applied
        self.assertEqual(2, len(call_log))
        # File should be empty after all succeed
        remaining = self.manager._load_actions("ledger")
        self.assertEqual(0, len(remaining))

    def test_apply_all_partial_failure_keeps_failed_ops(self):
        ops = [self.ledger_add_action(), {"op": "add", "ledger": "cost", "title": "Cost 1"}]
        self.write_domain_json("ledger", ops)

        def mock_apply(cid, ops_arg):
            if ops_arg[0]["title"] == "New Desire":
                return {"ok": False, "applied": [], "errors": ["fail"]}
            return {"ok": True, "applied": ["done"], "errors": []}

        result = self.manager.apply_all("ledger", ledger_apply=mock_apply)

        self.assertFalse(result["ok"])
        self.assertEqual(["fail"], result["errors"])
        # The failed op should remain
        remaining = self.manager._load_actions("ledger")
        self.assertEqual(1, len(remaining))
        self.assertEqual("New Desire", remaining[0]["title"])

    def test_apply_all_unknown_domain_raises(self):
        with self.assertRaises(ChapterFinalizationError):
            self.manager.apply_all("unknown")

    # ------------------------------------------------------------------
    # clear_all
    # ------------------------------------------------------------------

    def test_clear_all_empties_all_action_files(self):
        self.write_domain_json("ledger", [self.ledger_add_action()])
        self.write_domain_json("cards", [self.card_update_action()])
        self.write_domain_json("graph", [self.graph_action()])

        self.manager.clear_all()

        for domain in DOMAIN_FILENAMES:
            self.assertEqual([], self.manager._load_actions(domain))

    def test_clear_all_when_files_missing(self):
        # Should not raise
        self.manager.clear_all()

        for domain in DOMAIN_FILENAMES:
            self.assertEqual([], self.manager._load_actions(domain))

    # ------------------------------------------------------------------
    # validate_actions
    # ------------------------------------------------------------------

    @patch("my_novel_agent.chapter_finalization.NovelGraphStore")
    @patch("my_novel_agent.chapter_finalization.validate_character_card_updates")
    @patch("my_novel_agent.chapter_finalization.validate_ledger_updates")
    def test_validate_actions_delegates_correctly(self, mock_ledger_val, mock_card_val, mock_graph_cls):
        mock_ledger_val.return_value = {"ok": True}
        mock_card_val.return_value = {"ok": True}
        mock_store = MagicMock()
        mock_store.validate_graph_actions.return_value = {"ok": True}
        mock_graph_cls.return_value = mock_store

        ledger_actions = [self.ledger_add_action()]
        graph_actions = [self.graph_action()]
        card_actions = [self.card_update_action()]

        result = self.manager.validate_actions("CH-002", ledger_actions, graph_actions, card_actions)

        mock_ledger_val.assert_called_once_with(self.ledger_root, "CH-002", ledger_actions)
        mock_card_val.assert_called_once_with(self.root, "CH-002", card_actions)
        mock_store.validate_graph_actions.assert_called_once_with(graph_actions)
        self.assertEqual({"ok": True}, result["ledger"])
        self.assertEqual({"ok": True}, result["cards"])
        self.assertEqual({"ok": True}, result["graph"])

    @patch("my_novel_agent.chapter_finalization.NovelGraphStore")
    @patch("my_novel_agent.chapter_finalization.validate_character_card_updates")
    @patch("my_novel_agent.chapter_finalization.validate_ledger_updates")
    def test_validate_actions_defaults_card_actions_to_empty(self, mock_ledger_val, mock_card_val, mock_graph_cls):
        mock_ledger_val.return_value = {"ok": True}
        mock_card_val.return_value = {"ok": True}
        mock_store = MagicMock()
        mock_store.validate_graph_actions.return_value = {"ok": True}
        mock_graph_cls.return_value = mock_store

        result = self.manager.validate_actions("CH-002", [], [])

        mock_card_val.assert_called_once_with(self.root, "CH-002", [])
        self.assertIsNotNone(result)

    # ------------------------------------------------------------------
    # _load_actions backward compatibility
    # ------------------------------------------------------------------

    def test_load_actions_handles_bare_list_format(self):
        self.write_bare_list_json("ledger", [self.ledger_add_action()])

        actions = self.manager._load_actions("ledger")

        self.assertEqual(1, len(actions))
        self.assertEqual("add", actions[0]["op"])

    def test_load_actions_handles_dict_format(self):
        self.write_domain_json("ledger", [self.ledger_add_action()])

        actions = self.manager._load_actions("ledger")

        self.assertEqual(1, len(actions))
        self.assertEqual("add", actions[0]["op"])

    def test_load_actions_returns_empty_when_no_file(self):
        self.assertEqual([], self.manager._load_actions("ledger"))

    def test_load_actions_returns_empty_on_corrupt_json(self):
        path = self.finalization_dir / DOMAIN_FILENAMES["ledger"]
        path.write_text("not json{{", encoding="utf-8")

        self.assertEqual([], self.manager._load_actions("ledger"))

    def test_load_actions_filters_non_dict_items_in_list(self):
        self.write_bare_list_json("ledger", [self.ledger_add_action(), "bad", 42])

        actions = self.manager._load_actions("ledger")

        self.assertEqual(1, len(actions))
        self.assertEqual("add", actions[0]["op"])

    def test_load_actions_handles_dict_without_actions_key(self):
        path = self.finalization_dir / DOMAIN_FILENAMES["graph"]
        path.write_text(json.dumps({"domain": "graph"}), encoding="utf-8")

        self.assertEqual([], self.manager._load_actions("graph"))

    # ------------------------------------------------------------------
    # _save_actions preserves chapter_id
    # ------------------------------------------------------------------

    def test_save_actions_preserves_chapter_id_from_existing_file(self):
        self.write_domain_json("ledger", [self.ledger_add_action()], chapter_id="CH-003")

        # Re-save with updated actions
        self.manager._save_actions("ledger", [{"op": "add", "ledger": "cost", "title": "new"}])

        raw = json.loads((self.finalization_dir / DOMAIN_FILENAMES["ledger"]).read_text(encoding="utf-8"))
        self.assertEqual("CH-003", raw["chapter_id"])
        self.assertEqual(1, len(raw["actions"]))
        self.assertEqual("new", raw["actions"][0]["title"])

    # ------------------------------------------------------------------
    # ChapterFinalizationError
    # ------------------------------------------------------------------

    def test_error_is_runtime_error(self):
        self.assertIsInstance(ChapterFinalizationError("test"), RuntimeError)

    # ------------------------------------------------------------------
    # Constants
    # ------------------------------------------------------------------

    def test_schema_version_is_2(self):
        self.assertEqual(2, FINALIZATION_SCHEMA_VERSION)

    def test_domain_filenames_has_all_domains(self):
        self.assertIn("ledger", DOMAIN_FILENAMES)
        self.assertIn("cards", DOMAIN_FILENAMES)
        self.assertIn("graph", DOMAIN_FILENAMES)

    # ------------------------------------------------------------------
    # load_actions_with_diagnostics
    # ------------------------------------------------------------------

    def test_diagnostics_file_not_found(self):
        actions, errors = self.manager.load_actions_with_diagnostics("graph")
        self.assertEqual([], actions)
        self.assertTrue(any("文件不存在" in e for e in errors))

    def test_diagnostics_empty_file(self):
        path = self.finalization_dir / DOMAIN_FILENAMES["graph"]
        path.write_text("", encoding="utf-8")
        actions, errors = self.manager.load_actions_with_diagnostics("graph")
        self.assertEqual([], actions)
        self.assertTrue(any("文件为空" in e for e in errors))

    def test_diagnostics_corrupt_json(self):
        path = self.finalization_dir / DOMAIN_FILENAMES["graph"]
        path.write_text("{invalid json", encoding="utf-8")
        actions, errors = self.manager.load_actions_with_diagnostics("graph")
        self.assertEqual([], actions)
        self.assertTrue(any("JSON 解析失败" in e for e in errors))
        self.assertTrue(any("第 1 行" in e for e in errors))

    def test_diagnostics_dict_missing_actions(self):
        path = self.finalization_dir / DOMAIN_FILENAMES["graph"]
        path.write_text(json.dumps({"domain": "graph", "schema_version": 1}), encoding="utf-8")
        actions, errors = self.manager.load_actions_with_diagnostics("graph")
        self.assertEqual([], actions)
        self.assertTrue(any("缺少 'actions' 字段" in e for e in errors))

    def test_diagnostics_actions_not_list(self):
        path = self.finalization_dir / DOMAIN_FILENAMES["graph"]
        path.write_text(json.dumps({"actions": "not_a_list"}), encoding="utf-8")
        actions, errors = self.manager.load_actions_with_diagnostics("graph")
        self.assertEqual([], actions)
        self.assertTrue(any("'actions' 字段类型错误" in e for e in errors))

    def test_diagnostics_action_missing_op(self):
        path = self.finalization_dir / DOMAIN_FILENAMES["graph"]
        path.write_text(json.dumps({
            "actions": [
                {"op": "upsert_node", "node": {"kind": "Chapter", "id": "CH-001"}},
                {"node": {"kind": "Scene", "id": "SCN-001"}}  # missing op
            ]
        }), encoding="utf-8")
        actions, errors = self.manager.load_actions_with_diagnostics("graph")
        self.assertEqual(1, len(actions))
        self.assertTrue(any("缺少必需字段 'op'" in e for e in errors))

    def test_diagnostics_action_not_dict(self):
        path = self.finalization_dir / DOMAIN_FILENAMES["graph"]
        path.write_text(json.dumps({"actions": ["string_item", 42, {"op": "upsert_node"}]}), encoding="utf-8")
        actions, errors = self.manager.load_actions_with_diagnostics("graph")
        self.assertEqual(1, len(actions))
        self.assertEqual(2, len([e for e in errors if "不是对象" in e]))

    def test_diagnostics_domain_mismatch(self):
        path = self.finalization_dir / DOMAIN_FILENAMES["graph"]
        path.write_text(json.dumps({
            "domain": "ledger",
            "actions": [{"op": "upsert_node"}]
        }), encoding="utf-8")
        actions, errors = self.manager.load_actions_with_diagnostics("graph")
        self.assertEqual(1, len(actions))  # actions still loaded
        self.assertTrue(any("不匹配" in e for e in errors))

    def test_diagnostics_valid_dict_format(self):
        self.write_domain_json("graph", [
            {"op": "upsert_node", "node": {"kind": "Chapter", "id": "CH-001"}},
            {"op": "upsert_relationship", "from_id": "CH-001", "to_id": "SCN-001", "type": "HAS_SCENE"},
        ])
        actions, errors = self.manager.load_actions_with_diagnostics("graph")
        self.assertEqual(2, len(actions))
        self.assertEqual([], errors)

    def test_diagnostics_valid_bare_list_format(self):
        self.write_bare_list_json("graph", [
            {"op": "upsert_node", "node": {"kind": "Chapter", "id": "CH-001"}},
        ])
        actions, errors = self.manager.load_actions_with_diagnostics("graph")
        self.assertEqual(1, len(actions))
        self.assertEqual([], errors)

    def test_diagnostics_root_not_dict_or_list(self):
        path = self.finalization_dir / DOMAIN_FILENAMES["graph"]
        path.write_text('"just a string"', encoding="utf-8")
        actions, errors = self.manager.load_actions_with_diagnostics("graph")
        self.assertEqual([], actions)
        self.assertTrue(any("JSON 根类型错误" in e for e in errors))

    def test_diagnostics_real_graph_actions_file(self):
        """Test with actual graph_actions.json from the project."""
        real_path = Path(r"D:\develop\NovelAgent\my-novel-agent\planning\finalizations\graph_actions.json")
        if not real_path.exists():
            self.skipTest("Real graph_actions.json not found")

        # Copy real file to temp dir
        import shutil
        dest = self.finalization_dir / DOMAIN_FILENAMES["graph"]
        shutil.copy2(real_path, dest)

        actions, errors = self.manager.load_actions_with_diagnostics("graph")
        if errors:
            self.fail(f"Real graph_actions.json has validation errors:\n" + "\n".join(errors))
        # File may have empty actions array (valid state), just verify no errors


if __name__ == "__main__":
    unittest.main()
