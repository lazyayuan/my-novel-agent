"""Tests for batch task_create with blocked_by_ref support."""

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock


class TaskCreateBatchTests(unittest.TestCase):
    """Test _task_create_with_guard batch mode."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.tasks_dir = self.tmp / ".tasks"
        self.tasks_dir.mkdir()
        self.planning_dir = self.tmp / "planning" / "finalizations"
        self.planning_dir.mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _create_guard(self):
        """Build a minimal _task_create_with_guard-like function using real TaskManager."""
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from my_novel_agent.novel_agent import TaskManager
        mgr = TaskManager.__new__(TaskManager)
        # Patch TASKS_DIR
        import my_novel_agent.novel_agent as novel_agent
        orig = novel_agent.TASKS_DIR
        novel_agent.TASKS_DIR = self.tasks_dir
        mgr.__init__()
        # Patch FINALIZATION to a no-op stub
        class StubFinalization:
            def load_plan(self): return None
            def has_pending_actions(self): return False
            def update_chapter_id(self, cid): pass
        orig_fin = novel_agent.FINALIZATION
        novel_agent.FINALIZATION = StubFinalization()

        def guard(**kw):
            from my_novel_agent.novel_agent import _task_create_with_guard
            return _task_create_with_guard(**kw)

        return guard, lambda: setattr(novel_agent, 'TASKS_DIR', orig), lambda: setattr(novel_agent, 'FINALIZATION', orig_fin)

    def _run_guard(self, **kw):
        guard, _, _ = self._create_guard()
        return json.loads(guard(**kw))

    def test_single_item(self):
        result = self._run_guard(
            chapter_id="CH-003",
            tasks=[{"subject": "章纲编写", "context": "写CH-003章纲", "owner": "plan_agent"}],
        )
        self.assertTrue(result["ok"])
        self.assertEqual(result["count"], 1)
        self.assertEqual(result["created"][0]["subject"], "章纲编写")
        self.assertEqual(result["created"][0]["owner"], "plan_agent")
        self.assertEqual(result["created"][0]["blockedBy"], [])

    def test_three_items_with_blocked_by_ref(self):
        result = self._run_guard(
            chapter_id="CH-003",
            tasks=[
                {"subject": "章纲编写", "context": "写CH-003章纲", "owner": "plan_agent"},
                {"subject": "正文撰写", "context": "写CH-003正文", "owner": "writer_agent", "blocked_by_ref": [0]},
                {"subject": "图谱终稿", "context": "CH-003终稿", "owner": "graph_agent", "blocked_by_ref": [1]},
            ],
        )
        self.assertTrue(result["ok"])
        self.assertEqual(result["count"], 3)
        t0, t1, t2 = result["created"]
        self.assertEqual(t0["blockedBy"], [])
        self.assertEqual(t1["blockedBy"], [t0["id"]])
        self.assertEqual(t2["blockedBy"], [t1["id"]])

    def test_blocked_by_ref_multi_dep(self):
        result = self._run_guard(
            chapter_id="CH-003",
            tasks=[
                {"subject": "A", "context": "a"},
                {"subject": "B", "context": "b"},
                {"subject": "C", "context": "c", "blocked_by_ref": [0, 1]},
            ],
        )
        self.assertTrue(result["ok"])
        t0, t1, t2 = result["created"]
        self.assertEqual(sorted(t2["blockedBy"]), sorted([t0["id"], t1["id"]]))

    def test_external_blocked_by(self):
        # Pre-create an external task
        ext = self._run_guard(chapter_id="CH-002", tasks=[{"subject": "ext", "context": "ext"}])
        ext_id = ext["created"][0]["id"]
        # 模拟上一章任务已完成，避免 guard 拦截跨章节创建
        import my_novel_agent.novel_agent as novel_agent
        with mock.patch.object(novel_agent.TASK_MGR, "has_pending_tasks", return_value=False):
            result = self._run_guard(
                chapter_id="CH-003",
                tasks=[{"subject": "new", "context": "new", "blocked_by": [ext_id]}],
            )
        self.assertTrue(result["ok"])
        self.assertEqual(result["created"][0]["blockedBy"], [ext_id])

    def test_mixed_blocked_by_and_ref(self):
        ext = self._run_guard(chapter_id="CH-002", tasks=[{"subject": "ext", "context": "ext"}])
        ext_id = ext["created"][0]["id"]
        # 模拟上一章任务已完成，避免 guard 拦截跨章节创建
        import my_novel_agent.novel_agent as novel_agent
        with mock.patch.object(novel_agent.TASK_MGR, "has_pending_tasks", return_value=False):
            result = self._run_guard(
                chapter_id="CH-003",
                tasks=[
                    {"subject": "A", "context": "a"},
                    {"subject": "B", "context": "b", "blocked_by": [ext_id], "blocked_by_ref": [0]},
                ],
            )
        self.assertTrue(result["ok"])
        t0, t1 = result["created"]
        self.assertEqual(sorted(t1["blockedBy"]), sorted([ext_id, t0["id"]]))

    def test_max_three_error(self):
        result = self._run_guard(
            chapter_id="CH-003",
            tasks=[
                {"subject": "A", "context": "a"},
                {"subject": "B", "context": "b"},
                {"subject": "C", "context": "c"},
                {"subject": "D", "context": "d"},
            ],
        )
        self.assertIn("error", result)
        self.assertIn("最多 3 个", result["error"])

    def test_empty_tasks_error(self):
        result = self._run_guard(chapter_id="CH-003", tasks=[])
        self.assertIn("error", result)

    def test_missing_subject_error(self):
        result = self._run_guard(
            chapter_id="CH-003",
            tasks=[{"context": "a"}],
        )
        self.assertIn("error", result)
        self.assertIn("subject", result["error"])

    def test_missing_context_error(self):
        result = self._run_guard(
            chapter_id="CH-003",
            tasks=[{"subject": "A"}],
        )
        self.assertIn("error", result)
        self.assertIn("context", result["error"])

    def test_invalid_blocked_by_ref_forward(self):
        """blocked_by_ref pointing to self or future index should fail."""
        result = self._run_guard(
            chapter_id="CH-003",
            tasks=[
                {"subject": "A", "context": "a", "blocked_by_ref": [0]},
            ],
        )
        self.assertIn("error", result)
        self.assertIn("无效索引", result["error"])

    def test_invalid_blocked_by_ref_out_of_range(self):
        result = self._run_guard(
            chapter_id="CH-003",
            tasks=[
                {"subject": "A", "context": "a"},
                {"subject": "B", "context": "b", "blocked_by_ref": [5]},
            ],
        )
        self.assertIn("error", result)
        self.assertIn("无效索引", result["error"])

    def test_invalid_blocked_by_external_not_exist(self):
        result = self._run_guard(
            chapter_id="CH-003",
            tasks=[{"subject": "A", "context": "a", "blocked_by": [999]}],
        )
        self.assertIn("error", result)
        self.assertIn("创建失败", result["error"])


if __name__ == "__main__":
    unittest.main()
