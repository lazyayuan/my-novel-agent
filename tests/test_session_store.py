import json
import tempfile
import unittest
from pathlib import Path

from session_store import SessionStore


class TestSessionStoreCreate(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)
        self.store = SessionStore(self.root)

    def test_create_writes_meta_and_empty_history(self):
        meta = self.store.create("20260617-1430-abcd", "你好世界", "claude-sonnet-4-6")
        self.assertEqual(meta["session_id"], "20260617-1430-abcd")
        self.assertEqual(meta["name"], "你好世界")
        self.assertEqual(meta["model"], "claude-sonnet-4-6")
        self.assertEqual(meta["history_turns"], 0)

        meta_path = self.root / ".sessions" / "20260617-1430-abcd" / "meta.json"
        self.assertTrue(meta_path.exists())
        saved = json.loads(meta_path.read_text(encoding="utf-8"))
        self.assertEqual(saved["name"], "你好世界")

        hist_path = self.root / ".sessions" / "20260617-1430-abcd" / "history.jsonl"
        self.assertTrue(hist_path.exists())
        self.assertEqual(hist_path.read_text(encoding="utf-8").strip(), "")


class TestSessionStoreAppend(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)
        self.store = SessionStore(self.root)

    def test_append_messages_updates_history_and_meta(self):
        self.store.create("s1", "test", "model-a")
        messages = [
            {"role": "user", "content": "hello"},
            {"role": "assistant", "content": "world"},
        ]
        self.store.append_messages("s1", messages)
        history, meta = self.store.load("s1")
        self.assertEqual(len(history), 2)
        self.assertEqual(history[0]["role"], "user")
        self.assertEqual(meta["history_turns"], 2)

    def test_append_incremental(self):
        self.store.create("s1", "test", "model-a")
        self.store.append_messages("s1", [{"role": "user", "content": "hi"}])
        self.store.append_messages("s1", [{"role": "assistant", "content": "there"}])
        history, meta = self.store.load("s1")
        self.assertEqual(len(history), 2)
        self.assertEqual(meta["history_turns"], 2)


class TestSessionStoreList(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)
        self.store = SessionStore(self.root)

    def test_list_sessions_returns_newest_first(self):
        self.store.create("s1", "first", "m1")
        self.store.create("s2", "second", "m2")
        sessions = self.store.list_sessions()
        self.assertEqual(len(sessions), 2)
        self.assertEqual(sessions[0]["session_id"], "s2")


class TestSessionStoreUpdateMeta(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)
        self.store = SessionStore(self.root)

    def test_update_meta_changes_name(self):
        self.store.create("s1", "old name", "m1")
        self.store.update_meta("s1", name="new name")
        _, meta = self.store.load("s1")
        self.assertEqual(meta["name"], "new name")

    def test_set_name_truncates_long_name(self):
        self.store.create("s1", "temp", "m1")
        long_name = "a" * 100
        self.store.set_name("s1", long_name)
        _, meta = self.store.load("s1")
        self.assertEqual(len(meta["name"]), 50)


class TestSessionStoreLoad(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)
        self.store = SessionStore(self.root)

    def test_load_nonexistent_returns_empty(self):
        history, meta = self.store.load("nonexistent")
        self.assertEqual(history, [])
        self.assertIsNone(meta)

    def test_load_roundtrip(self):
        self.store.create("s1", "test", "m1")
        msgs = [
            {"role": "user", "content": "write chapter 1"},
            {"role": "assistant", "content": [{"type": "text", "text": "ok"}]},
        ]
        self.store.append_messages("s1", msgs)
        history, meta = self.store.load("s1")
        self.assertEqual(len(history), 2)
        self.assertEqual(history[0]["content"], "write chapter 1")
        self.assertIsInstance(history[1]["content"], list)
        self.assertEqual(meta["history_turns"], 2)


if __name__ == "__main__":
    unittest.main()
