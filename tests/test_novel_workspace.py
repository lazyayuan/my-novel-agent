import json
import tempfile
import unittest
from pathlib import Path

from my_novel_agent.novel_workspace import apply_active_novel_graph_project
from my_novel_agent.novel_workspace import NovelWorkspaceManager


class NovelWorkspaceManagerTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)
        self.manager = NovelWorkspaceManager(self.root, env_graph_project_id="legacy-project")

    def write(self, relative_path: str, content: str) -> Path:
        path = self.root / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def test_start_new_novel_archives_current_state_and_clears_workspace(self):
        log_path = self.write(".logs/20260522/session_202605221530-abcd.jsonl", '{"event":"before"}\n')
        self.write(
            ".logs/current.json",
            json.dumps(
                {
                    "version": 1,
                    "session_id": "202605221530-abcd",
                    "log_file": str(Path(".logs") / "20260522" / "session_202605221530-abcd.jsonl"),
                },
                ensure_ascii=False,
                indent=2,
            ),
        )
        self.write("chapters/chapter_1.md", "# Chapter 1")
        self.write("planning/outlines/global.md", "# Global")
        self.write("planning/finalizations/CH-001/finalization.json", '{"chapter_id":"CH-001"}')
        self.write("characters/base/alice.md", "---\nid: alice\nname: Alice\n---\n")
        self.write("ledgers/desire/active/DES-001.md", "---\nid: DES-001\ncreated_chapter: CH-001\nlast_touched_chapter: CH-001\nlinked: {}\nexposure_policy:\n  can_use: true\n  can_reveal: true\n  can_intensify: true\n  can_transform: true\n---\n# Desire\n")
        self.write(".tasks/task_1.json", '{"id":1}')
        self.write(".team/config.json", '{"team_name":"default","members":[]}')

        result = self.manager.start_new_novel(
            name="第二本书",
            current_session_id="202605221530-abcd",
            current_log_path=log_path,
        )

        self.assertTrue(result["ok"], result)
        archive_dir = self.root / ".novels" / "archives" / result["archived_current"]["archive_id"]
        manifest = json.loads((archive_dir / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual("legacy-project", manifest["novel"]["graph_project_id"])
        self.assertTrue((archive_dir / "snapshot" / "chapters" / "chapter_1.md").exists())
        self.assertTrue((archive_dir / "snapshot" / ".tasks" / "task_1.json").exists())
        self.assertTrue((archive_dir / "logs" / "current.json").exists())
        self.assertTrue((archive_dir / "logs" / log_path.name).exists())

        self.assertEqual([], list((self.root / "chapters").glob("*.md")))
        self.assertEqual([], list((self.root / "characters" / "base").glob("*.md")))
        self.assertEqual([], list((self.root / ".tasks").glob("*.json")))
        self.assertTrue((self.root / "chapters").exists())
        self.assertTrue((self.root / "planning" / "outlines").exists())
        self.assertTrue((self.root / ".team").exists())

        current = json.loads((self.root / ".novels" / "current.json").read_text(encoding="utf-8"))
        self.assertEqual("第二本书", current["name"])
        self.assertNotEqual("legacy-project", current["graph_project_id"])
        self.assertTrue(current["graph_project_id"].startswith("novel-"))

        self.assertTrue((self.root / ".logs" / "current.json").exists())
        self.assertTrue(log_path.exists())

    def test_restore_archive_saves_current_state_before_restoring_snapshot(self):
        first_log = self.write(".logs/20260522/session_202605221530-abcd.jsonl", '{"event":"alpha"}\n')
        self.write("chapters/chapter_1.md", "alpha")
        first_result = self.manager.start_new_novel(
            name="beta",
            current_session_id="202605221530-abcd",
            current_log_path=first_log,
        )
        archived_alpha_id = first_result["archived_current"]["archive_id"]

        second_log = self.write(".logs/20260522/session_202605221545-bbbb.jsonl", '{"event":"beta"}\n')
        self.write("chapters/chapter_9.md", "beta")
        self.write(".tasks/task_9.json", '{"id":9}')

        restore_result = self.manager.restore_archive(
            archived_alpha_id,
            current_session_id="202605221545-bbbb",
            current_log_path=second_log,
        )

        self.assertTrue(restore_result["ok"], restore_result)
        self.assertTrue(restore_result["pre_restore_archive"]["archive_id"])
        restored_text = (self.root / "chapters" / "chapter_1.md").read_text(encoding="utf-8")
        self.assertEqual("alpha", restored_text)
        self.assertFalse((self.root / "chapters" / "chapter_9.md").exists())
        self.assertFalse((self.root / ".tasks" / "task_9.json").exists())

        restored_current = json.loads((self.root / ".novels" / "current.json").read_text(encoding="utf-8"))
        restored_manifest = json.loads(
            (self.root / ".novels" / "archives" / archived_alpha_id / "manifest.json").read_text(encoding="utf-8")
        )
        self.assertEqual(
            restored_manifest["novel"]["graph_project_id"],
            restored_current["graph_project_id"],
        )

    def test_apply_active_novel_graph_project_prefers_local_pointer(self):
        current_path = self.root / ".novels" / "current.json"
        current_path.parent.mkdir(parents=True, exist_ok=True)
        current_path.write_text(
            json.dumps(
                {
                    "version": 1,
                    "novel_id": "novel-202605221600-demo",
                    "name": "demo",
                    "graph_project_id": "novel-graph-demo",
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        env = {"NEO4J_PROJECT_ID": "legacy-project"}

        project_id = apply_active_novel_graph_project(self.root, env=env, fallback_project_id="legacy-project")

        self.assertEqual("novel-graph-demo", project_id)
        self.assertEqual("novel-graph-demo", env["NEO4J_PROJECT_ID"])


if __name__ == "__main__":
    unittest.main()
