"""Real-env simulation: writer_agent writes ledger/card actions via run_write,
verifying the full _write_file_for_member path triggers trial finalization.

Unlike test_trial_integration.py (which calls trial_apply directly),
this test exercises run_write + check_permission + path normalization + trial_apply.
"""

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from permissions import load_permissions
from finalization_trial import trial_apply, format_trial_report, _TRIAL_TARGETS


def _simulate_write_file_for_member(
    name: str, path: str, content: str,
    workdir: Path, ledger_root: Path, permissions_config,
) -> str:
    """Replicate s_full._write_file_for_member logic exactly.

    Uses real run_write (permission check + disk I/O) and real trial_apply.
    """
    # Import here to allow module-level patching of WORKDIR/LEDGER_ROOT/PERMISSIONS_CONFIG
    import s_full
    with mock.patch.object(s_full, "WORKDIR", workdir), \
         mock.patch.object(s_full, "LEDGER_ROOT", ledger_root), \
         mock.patch.object(s_full, "PERMISSIONS_CONFIG", permissions_config):
        base = s_full.run_write(path, content, role=name)
        if name == "writer_agent" and not base.startswith("Error:"):
            try:
                resolved = s_full.safe_path(path)
                norm = resolved.relative_to(workdir).as_posix()
            except (ValueError, OSError):
                norm = path.replace("\\", "/")
                while norm.startswith("./"):
                    norm = norm[2:]
            domain = _TRIAL_TARGETS.get(norm)
            if domain is not None:
                try:
                    actions_data = json.loads(content)
                    actions = actions_data.get("actions", []) if isinstance(actions_data, dict) else []
                except (json.JSONDecodeError, TypeError):
                    return base
                chapter_id = s_full.read_finalization_chapter_id(workdir)
                report = trial_apply(workdir, ledger_root, chapter_id, domain, actions)
                base = base + "\n" + format_trial_report(domain, chapter_id, report)
    return base


class WriterTrialTriggerTests(unittest.TestCase):
    """模拟 writer_agent 通过 write_file 写 action 文件的完整路径。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="novel_writer_trial_")
        self.workdir = Path(self.tmp)
        self.ledger_root = self.workdir / "ledgers"
        # finalization.json
        fin_dir = self.workdir / "planning" / "finalizations"
        fin_dir.mkdir(parents=True)
        (fin_dir / "finalization.json").write_text(
            json.dumps({"schema_version": 2, "chapter_id": "CH-005",
                         "chapter_path": "chapters/chapter_5.md",
                         "chapter_hash": "abc123"}),
            encoding="utf-8",
        )
        # Minimal ledger for trial_apply validation
        desire_active = self.ledger_root / "desire" / "active"
        desire_active.mkdir(parents=True)
        (desire_active / "DES-001.md").write_text(
            "---\n"
            "id: DES-001\n"
            "created_chapter: CH-001\n"
            "last_touched_chapter: CH-001\n"
            "graph_refs: []\n"
            "linked:\n"
            "  characters: []\n"
            "  events: []\n"
            "exposure_policy:\n"
            "  can_use: true\n"
            "  can_reveal: false\n"
            "  can_intensify: true\n"
            "  can_transform: true\n"
            "---\n\n"
            "# 测试欲望\n\n内容\n",
            encoding="utf-8",
        )
        # Minimal character card for trial_apply
        char_base = self.workdir / "characters" / "base"
        char_base.mkdir(parents=True)
        (char_base / "char_alice.md").write_text(
            "---\nid: char_alice\nname: Alice\n---\n\n## 基础信息\n\n测试角色\n",
            encoding="utf-8",
        )
        # Load real permissions config
        proj_root = Path(__file__).resolve().parents[1]
        self.perms = load_permissions(proj_root)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _write(self, name: str, rel_path: str, content: str) -> str:
        return _simulate_write_file_for_member(
            name, rel_path, content,
            self.workdir, self.ledger_root, self.perms,
        )

    # ------------------------------------------------------------------
    # 1. writer 写 ledger_actions → 触发试落盘
    # ------------------------------------------------------------------
    def test_writer_ledger_actions_triggers_trial(self):
        """writer_agent 写 ledger_actions.json，返回值包含试落盘报告。"""
        actions_content = json.dumps({
            "schema_version": 1,
            "domain": "ledger",
            "chapter_id": "CH-005",
            "actions": [
                {
                    "op": "update",
                    "id": "DES-001",
                    "old": {
                        "created_chapter": "CH-001",
                        "last_touched_chapter": "CH-001",
                        "graph_refs": [],
                        "linked": {"characters": [], "events": []},
                        "exposure_policy": {
                            "can_use": True, "can_reveal": False,
                            "can_intensify": True, "can_transform": True,
                        },
                    },
                    "new": {
                        "last_touched_chapter": "CH-005",
                        "graph_refs": ["neo4j:ch5_scene1"],
                    },
                }
            ],
        }, ensure_ascii=False)

        result = self._write("writer_agent", "planning/finalizations/ledger_actions.json", actions_content)

        # 文件确实写到了磁盘
        written = self.workdir / "planning" / "finalizations" / "ledger_actions.json"
        self.assertTrue(written.exists(), "文件应被写入磁盘")
        self.assertEqual(json.loads(written.read_text("utf-8")), json.loads(actions_content))

        # 返回值包含试落盘报告
        self.assertIn("Trial Apply", result)
        self.assertIn("domain=ledger", result)
        self.assertIn("CH-005", result)
        self.assertIn("PASS", result)

    # ------------------------------------------------------------------
    # 2. writer 写 card_actions → 触发试落盘
    # ------------------------------------------------------------------
    def test_writer_card_actions_triggers_trial(self):
        """writer_agent 写 card_actions.json，返回值包含试落盘报告。"""
        actions_content = json.dumps({
            "schema_version": 1,
            "domain": "cards",
            "actions": [
                {
                    "op": "update",
                    "id": "char_alice",
                    "old_content": "## 基础信息\n\n测试角色",
                    "new_content": "## 基础信息\n\n第五章后性格变化",
                }
            ],
        }, ensure_ascii=False)

        result = self._write("writer_agent", "planning/finalizations/card_actions.json", actions_content)

        written = self.workdir / "planning" / "finalizations" / "card_actions.json"
        print(result)
        self.assertTrue(written.exists(), "文件应被写入磁盘")

        self.assertIn("Trial Apply", result)
        self.assertIn("domain=cards", result)
        self.assertIn("CH-005", result)
        self.assertIn("PASS", result)

    # ------------------------------------------------------------------
    # 3. writer 写 graph_actions → 不触发试落盘（不在 _TRIAL_TARGETS 中）
    # ------------------------------------------------------------------
    def test_writer_graph_actions_no_trial(self):
        """writer_agent 写 graph_actions.json 不触发试落盘。"""
        actions_content = json.dumps({
            "schema_version": 1,
            "domain": "graph",
            "actions": [{"op": "add_node", "kind": "scene", "props": {}}],
        }, ensure_ascii=False)

        result = self._write("writer_agent", "planning/finalizations/graph_actions.json", actions_content)

        # 文件写成功但没有试落盘报告
        self.assertIn("Wrote", result)
        self.assertNotIn("Trial Apply", result)

    # ------------------------------------------------------------------
    # 4. writer 写 chapters/ → 不触发试落盘
    # ------------------------------------------------------------------
    def test_writer_chapter_write_no_trial(self):
        """writer_agent 写章节文件不触发试落盘。"""
        result = self._write("writer_agent", "chapters/chapter_5.md", "# 第五章\n\n正文")

        self.assertIn("Wrote", result)
        self.assertNotIn("Trial Apply", result)

    # ------------------------------------------------------------------
    # 5. 非 writer 角色写 action 文件 → 不触发试落盘
    # ------------------------------------------------------------------
    def test_non_writer_no_trial(self):
        """graph_agent 写 ledger_actions.json 不触发试落盘。"""
        actions_content = json.dumps({
            "schema_version": 1,
            "domain": "ledger",
            "actions": [],
        })

        # graph_agent 有 planning/finalizations/ 写权限但不是 writer_agent
        result = self._write("graph_agent", "planning/finalizations/ledger_actions.json", actions_content)

        self.assertIn("Wrote", result)
        self.assertNotIn("Trial Apply", result)

    # ------------------------------------------------------------------
    # 6. 权限被拒 → 不触发试落盘
    # ------------------------------------------------------------------
    def test_permission_denied_no_trial(self):
        """lead 没有 planning/finalizations/ 写权限，直接 Error。"""
        actions_content = json.dumps({"schema_version": 1, "domain": "ledger", "actions": []})

        result = self._write("lead", "planning/finalizations/ledger_actions.json", actions_content)

        self.assertTrue(result.startswith("Error:"), f"应被权限拒绝，实际: {result}")
        self.assertNotIn("Trial Apply", result)

    # ------------------------------------------------------------------
    # 7. writer 写两个 action 文件 → 各自独立触发试落盘
    # ------------------------------------------------------------------
    def test_both_action_files_trigger_independently(self):
        """先后写 ledger_actions 和 card_actions，各自产生独立的试落盘报告。"""
        ledger_content = json.dumps({
            "schema_version": 1, "domain": "ledger", "chapter_id": "CH-005",
            "actions": [{
                "op": "update", "id": "DES-001",
                "old": {"created_chapter": "CH-001", "last_touched_chapter": "CH-001", "graph_refs": [], "linked": {"characters": [], "events": []}, "exposure_policy": {"can_use": True, "can_reveal": False, "can_intensify": True, "can_transform": True}},
                "new": {"last_touched_chapter": "CH-005", "graph_refs": []},
            }],
        }, ensure_ascii=False)
        card_content = json.dumps({
            "schema_version": 1, "domain": "cards",
            "actions": [{
                "op": "update", "id": "char_alice",
                "old_content": "## 基础信息\n\n测试角色",
                "new_content": "## 基础信息\n\n角色更新",
            }],
        }, ensure_ascii=False)

        r1 = self._write("writer_agent", "planning/finalizations/ledger_actions.json", ledger_content)
        r2 = self._write("writer_agent", "planning/finalizations/card_actions.json", card_content)

        self.assertIn("domain=ledger", r1)
        self.assertIn("PASS", r1)
        self.assertIn("domain=cards", r2)
        self.assertIn("PASS", r2)

    # ------------------------------------------------------------------
    # 8. 试落盘报告追加在写入结果之后
    # ------------------------------------------------------------------
    def test_report_appended_after_write_result(self):
        """试落盘报告位于 'Wrote N bytes' 之后。"""
        content = json.dumps({
            "schema_version": 1, "domain": "ledger", "chapter_id": "CH-005",
            "actions": [{
                "op": "update", "id": "DES-001",
                "old": {"created_chapter": "CH-001", "last_touched_chapter": "CH-001", "graph_refs": [], "linked": {"characters": [], "events": []}, "exposure_policy": {"can_use": True, "can_reveal": False, "can_intensify": True, "can_transform": True}},
                "new": {"last_touched_chapter": "CH-005", "graph_refs": []},
            }],
        }, ensure_ascii=False)

        result = self._write("writer_agent", "planning/finalizations/ledger_actions.json", content)

        lines = result.split("\n")
        # 第一行是 "Wrote N bytes to ..."
        self.assertTrue(lines[0].startswith("Wrote"), f"首行应为写入确认: {lines[0]}")
        # 后续包含试落盘报告
        report_section = "\n".join(lines[1:])
        self.assertIn("--- Trial Apply", report_section)

    # ------------------------------------------------------------------
    # 9. writer 写空 actions → 试落盘仍然触发（空 actions = PASS）
    # ------------------------------------------------------------------
    def test_empty_actions_still_triggers_trial(self):
        """空 actions 数组也会触发试落盘并返回 PASS。"""
        content = json.dumps({
            "schema_version": 1, "domain": "ledger", "chapter_id": "CH-005",
            "actions": [],
        })

        result = self._write("writer_agent", "planning/finalizations/ledger_actions.json", content)

        self.assertIn("Trial Apply", result)
        self.assertIn("PASS", result)

    # ------------------------------------------------------------------
    # 10. 绝对路径也能触发试落盘
    # ------------------------------------------------------------------
    def test_absolute_path_triggers_trial(self):
        """用绝对路径写 ledger_actions.json 也能触发试落盘。"""
        content = json.dumps({
            "schema_version": 1, "domain": "ledger", "chapter_id": "CH-005",
            "actions": [{
                "op": "update", "id": "DES-001",
                "old": {"created_chapter": "CH-001", "last_touched_chapter": "CH-001", "graph_refs": [], "linked": {"characters": [], "events": []}, "exposure_policy": {"can_use": True, "can_reveal": False, "can_intensify": True, "can_transform": True}},
                "new": {"last_touched_chapter": "CH-005", "graph_refs": []},
            }],
        }, ensure_ascii=False)

        abs_path = str(self.workdir / "planning" / "finalizations" / "ledger_actions.json")
        result = self._write("writer_agent", abs_path, content)

        self.assertIn("Trial Apply", result)
        self.assertIn("domain=ledger", result)
        self.assertIn("PASS", result)

    def test_absolute_path_card_actions_triggers_trial(self):
        """用绝对路径写 card_actions.json 也能触发试落盘。"""
        content = json.dumps({
            "schema_version": 1, "domain": "cards",
            "actions": [{
                "op": "update", "id": "char_alice",
                "old_content": "## 基础信息\n\n测试角色",
                "new_content": "## 基础信息\n\n角色更新",
            }],
        }, ensure_ascii=False)

        abs_path = str(self.workdir / "planning" / "finalizations" / "card_actions.json")
        result = self._write("writer_agent", abs_path, content)

        self.assertIn("Trial Apply", result)
        self.assertIn("domain=cards", result)
        self.assertIn("PASS", result)


if __name__ == "__main__":
    unittest.main()
