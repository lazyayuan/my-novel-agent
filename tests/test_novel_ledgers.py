import tempfile
import unittest
from pathlib import Path

from novel_ledgers import get_ledger_brief
from novel_ledgers import locate_ledger
from novel_ledgers import update_ledgers
from novel_ledgers import validate_ledger_updates


class NovelLedgerTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name) / "ledgers"

    def add_ledger(self, chapter_id: str, ledger_type: str, title: str) -> str:
        result = update_ledgers(
            self.root,
            chapter_id,
            [
                {
                    "op": "add",
                    "ledger": ledger_type,
                    "title": title,
                    "graph_refs": [f"{ledger_type}:{title.lower().replace(' ', '_')}"],
                    "note": f"seed {title}",
                    "usage": [f"use {title}"],
                    "taboo": [f"taboo {title}"],
                }
            ],
        )
        self.assertTrue(result["ok"], result)
        return next(iter(result["created_ids"].values()))

    def test_empty_brief_creates_directories(self):
        brief = get_ledger_brief(self.root, "CH-001")
        self.assertIn("No ledgers.", brief)
        for ledger_type in ("desire", "cost", "info_gap"):
            for status in ("active", "locked", "archived"):
                self.assertTrue((self.root / ledger_type / status).exists())

    def test_brief_filters_locked_and_archived_ledgers(self):
        locked_id = self.add_ledger("CH-001", "desire", "Locked Desire")
        active_id = self.add_ledger("CH-001", "desire", "Active Desire")
        archived_id = self.add_ledger("CH-001", "desire", "Archived Desire")

        self.assertTrue(update_ledgers(self.root, "CH-002", [{"op": "lock", "id": locked_id, "reason": "hold it back"}])["ok"])
        self.assertTrue(
            update_ledgers(
                self.root,
                "CH-002",
                [{"op": "archive", "id": archived_id, "archive_reason": "repaid", "reason": "payoff landed"}],
            )["ok"]
        )

        with_locked = get_ledger_brief(self.root, "CH-003")
        without_locked = get_ledger_brief(self.root, "CH-003", include_locked=False)

        self.assertIn(locked_id, with_locked)
        self.assertIn(active_id, with_locked)
        self.assertNotIn(archived_id, with_locked)
        self.assertNotIn(locked_id, without_locked)
        self.assertIn(active_id, without_locked)

    def test_brief_reports_age_and_idle(self):
        ledger_id = self.add_ledger("CH-001", "desire", "Timing Desire")
        self.assertTrue(update_ledgers(self.root, "CH-003", [{"op": "update", "id": ledger_id, "note": "intensify the pull"}])["ok"])

        brief = get_ledger_brief(self.root, "CH-005")
        self.assertIn("age: 4 chapters", brief)
        self.assertIn("idle: 2 chapters", brief)

    def test_brief_sorts_by_urgency_and_truncates(self):
        oldest_id = self.add_ledger("CH-001", "desire", "Oldest")
        fresh_id = self.add_ledger("CH-002", "desire", "Fresh")
        middle_id = self.add_ledger("CH-003", "desire", "Middle")
        self.assertTrue(update_ledgers(self.root, "CH-009", [{"op": "update", "id": fresh_id, "note": "touch it late"}])["ok"])

        brief = get_ledger_brief(self.root, "CH-010", ledger_types=["desire"], max_items_per_type=2)
        self.assertIn(oldest_id, brief)
        self.assertIn(middle_id, brief)
        self.assertNotIn(fresh_id, brief)
        self.assertLess(brief.index(oldest_id), brief.index(middle_id))

    def test_update_ledgers_supports_add_update_archive_lock_unlock(self):
        desire_id = self.add_ledger("CH-001", "desire", "Desire Flow")
        cost_id = self.add_ledger("CH-001", "cost", "Cost Flow")
        info_id = self.add_ledger("CH-001", "info_gap", "Info Flow")

        update_result = update_ledgers(
            self.root,
            "CH-002",
            [{"op": "update", "id": desire_id, "note": "raise the pressure", "usage": ["raise pressure"]}],
        )
        self.assertTrue(update_result["ok"], update_result)
        self.assertTrue(update_ledgers(self.root, "CH-003", [{"op": "lock", "id": desire_id, "reason": "save for later"}])["ok"])
        self.assertTrue(update_ledgers(self.root, "CH-004", [{"op": "unlock", "id": desire_id, "reason": "bring it back"}])["ok"])
        self.assertTrue(
            update_ledgers(
                self.root,
                "CH-005",
                [{"op": "archive", "id": cost_id, "archive_reason": "collected", "reason": "blade backlash hits"}],
            )["ok"]
        )

        desire = locate_ledger(self.root, desire_id)
        cost = locate_ledger(self.root, cost_id)
        info = locate_ledger(self.root, info_id)

        self.assertIsNotNone(desire)
        self.assertEqual("active", desire.status)
        self.assertIn("raise the pressure", "\n".join(desire.records))
        self.assertIsNotNone(cost)
        self.assertEqual("archived", cost.status)
        self.assertIsNotNone(info)
        self.assertEqual("active", info.status)

    def test_invalid_batch_does_not_mutate_files(self):
        result = update_ledgers(
            self.root,
            "CH-001",
            [
                {"op": "add", "ledger": "desire", "title": "Valid", "graph_refs": ["desire:valid"], "note": "seed"},
                {"op": "add", "ledger": "desire", "title": "Invalid", "graph_refs": ["desire:invalid"]},
            ],
        )
        self.assertFalse(result["ok"])
        self.assertIn("missing required field: note", result["errors"][0])
        self.assertEqual([], list(self.root.rglob("*.md")))

    def test_validate_ledger_updates_previews_without_writing_files(self):
        result = validate_ledger_updates(
            self.root,
            "CH-001",
            [{"op": "add", "ledger": "desire", "title": "Preview", "graph_refs": ["event:preview"], "note": "preview only"}],
        )

        self.assertTrue(result["ok"], result)
        self.assertEqual(["add:DES-001"], result["planned"])
        self.assertEqual({"0": "DES-001"}, result["created_ids"])
        self.assertEqual([], list(self.root.rglob("*.md")))

    def test_validate_ledger_updates_matches_update_validation_errors(self):
        actions = [
            {"op": "add", "ledger": "desire", "title": "Valid", "graph_refs": ["desire:valid"], "note": "seed"},
            {"op": "add", "ledger": "desire", "title": "Invalid", "graph_refs": ["desire:invalid"]},
        ]

        preview = validate_ledger_updates(self.root, "CH-001", actions)
        result = update_ledgers(self.root, "CH-001", actions)

        self.assertFalse(preview["ok"])
        self.assertFalse(result["ok"])
        self.assertEqual(preview["errors"], result["errors"])

    def test_brief_includes_threshold_and_idle_warnings(self):
        for index in range(8):
            self.add_ledger("CH-001", "desire", f"Desire {index}")

        brief = get_ledger_brief(self.root, "CH-010", ledger_types=["desire"])
        self.assertIn("active desire ledgers exceed threshold", brief)
        self.assertIn("has been idle for 9 chapters", brief)

    def test_domain_warnings_are_returned(self):
        desire_id = self.add_ledger("CH-001", "desire", "Desire Warning")
        cost_id = self.add_ledger("CH-001", "cost", "Cost Warning")
        info_id = self.add_ledger("CH-001", "info_gap", "Info Warning")

        desire_result = update_ledgers(
            self.root,
            "CH-002",
            [{"op": "archive", "id": desire_id, "archive_reason": "repaid", "reason": "reader payoff landed"}],
        )
        cost_result = update_ledgers(
            self.root,
            "CH-002",
            [{"op": "archive", "id": cost_id, "archive_reason": "collected", "reason": "感觉会出事"}],
        )
        info_result = update_ledgers(
            self.root,
            "CH-002",
            [{"op": "archive", "id": info_id, "archive_reason": "transformed", "reason": "truth became a larger rumor"}],
        )

        self.assertTrue(any("follow-reading traction" in warning for warning in desire_result["warnings"]))
        self.assertTrue(any("concrete cost payment" in warning for warning in cost_result["warnings"]))
        self.assertTrue(any("should usually create a new related ledger" in warning for warning in info_result["warnings"]))

    def test_update_with_old_new_matching_fields_succeeds(self):
        desire_id = self.add_ledger("CH-001", "desire", "Original Title")

        result = update_ledgers(
            self.root,
            "CH-002",
            [
                {
                    "op": "update",
                    "id": desire_id,
                    "old": {"title": "Original Title", "note": "seed Original Title"},
                    "new": {"note": "CH-002: updated note"},
                }
            ],
        )

        self.assertTrue(result["ok"], result)
        desire = locate_ledger(self.root, desire_id)
        self.assertEqual("CH-002: updated note", desire.note)

    def test_update_with_old_new_mismatching_note_rejects(self):
        desire_id = self.add_ledger("CH-001", "desire", "Original Title")

        result = update_ledgers(
            self.root,
            "CH-002",
            [
                {
                    "op": "update",
                    "id": desire_id,
                    "old": {"note": "stale note that does not match disk"},
                    "new": {"note": "CH-002: updated note"},
                }
            ],
        )

        self.assertFalse(result["ok"])
        self.assertIn("stale", result["errors"][0].lower())

    def test_update_with_old_new_mismatching_title_rejects(self):
        desire_id = self.add_ledger("CH-001", "desire", "Original Title")

        result = update_ledgers(
            self.root,
            "CH-002",
            [
                {
                    "op": "update",
                    "id": desire_id,
                    "old": {"title": "Wrong Title", "note": "seed Original Title"},
                    "new": {"note": "CH-002: updated note"},
                }
            ],
        )

        self.assertFalse(result["ok"])
        self.assertIn("stale", result["errors"][0].lower())
        self.assertIn("title", result["errors"][0].lower())

    def test_update_with_empty_old_rejects(self):
        desire_id = self.add_ledger("CH-001", "desire", "Original Title")

        result = update_ledgers(
            self.root,
            "CH-002",
            [
                {
                    "op": "update",
                    "id": desire_id,
                    "old": {},
                    "new": {"note": "CH-002: updated note"},
                }
            ],
        )

        self.assertFalse(result["ok"])
        self.assertIn("stale", result["errors"][0].lower())

    def test_update_legacy_format_without_old_new_still_works(self):
        desire_id = self.add_ledger("CH-001", "desire", "Legacy Title")

        result = update_ledgers(
            self.root,
            "CH-002",
            [{"op": "update", "id": desire_id, "note": "CH-002: legacy update"}],
        )

        self.assertTrue(result["ok"], result)
        desire = locate_ledger(self.root, desire_id)
        self.assertEqual("CH-002: legacy update", desire.note)

    def test_update_old_new_preserves_unmentioned_fields(self):
        desire_id = self.add_ledger("CH-001", "desire", "Title")
        # Add initial usage
        update_ledgers(self.root, "CH-002", [{"op": "update", "id": desire_id, "note": "touch", "usage": ["use A"]}])

        result = update_ledgers(
            self.root,
            "CH-003",
            [
                {
                    "op": "update",
                    "id": desire_id,
                    "old": {"note": "touch", "usage": ["use A"]},
                    "new": {"note": "CH-003: only note changed"},
                }
            ],
        )

        self.assertTrue(result["ok"], result)
        desire = locate_ledger(self.root, desire_id)
        self.assertEqual("CH-003: only note changed", desire.note)
        self.assertEqual(["use A"], desire.usage)


if __name__ == "__main__":
    unittest.main()
