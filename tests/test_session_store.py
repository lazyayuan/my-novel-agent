import json
import tempfile
import unittest
from pathlib import Path

from my_novel_agent.session_store import SessionStore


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

        meta_path = self.root / ".sessions" / "20260617" / "20260617-1430-abcd" / "meta.json"
        self.assertTrue(meta_path.exists())
        saved = json.loads(meta_path.read_text(encoding="utf-8"))
        self.assertEqual(saved["name"], "你好世界")

        hist_path = self.root / ".sessions" / "20260617" / "20260617-1430-abcd" / "history.jsonl"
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


class TestSessionStoreEdgeCases(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)
        self.store = SessionStore(self.root)

    def test_append_to_nonexistent_session_is_noop(self):
        self.store.append_messages("nonexistent", [{"role": "user", "content": "hi"}])

    def test_load_empty_history(self):
        self.store.create("s1", "test", "m1")
        history, meta = self.store.load("s1")
        self.assertEqual(history, [])
        self.assertEqual(meta["history_turns"], 0)

    def test_meta_last_active_at_updates_on_append(self):
        import time
        self.store.create("s1", "test", "m1")
        time.sleep(0.1)
        self.store.append_messages("s1", [{"role": "user", "content": "hi"}])
        _, meta = self.store.load("s1")
        self.assertGreaterEqual(meta["last_active_at"], meta["created_at"])


class TestNormalizeContent(unittest.TestCase):
    """序列化 ContentBlock 对象为 dict，确保恢复后可被 Anthropic API 接受。"""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.store = SessionStore(Path(self.temp_dir.name))

    def test_normalize_none_returns_empty_list(self):
        self.assertEqual(self.store._normalize_content(None), [])

    def test_normalize_string_is_pass_through(self):
        self.assertEqual(self.store._normalize_content("hello"), "hello")

    def test_normalize_list_of_dicts_is_pass_through(self):
        content = [{"type": "text", "text": "hi"}]
        result = self.store._normalize_content(content)
        self.assertEqual(result[0]["text"], "hi")

    def test_normalize_pydantic_v2_block(self):
        class FakeTextBlock:
            type = "text"
            text = "hello world"

            def model_dump(self):
                return {"type": "text", "text": "hello world"}

        result = self.store._normalize_content([FakeTextBlock()])
        self.assertEqual(result[0], {"type": "text", "text": "hello world"})

    def test_normalize_duck_typed_block(self):
        class DuckBlock:
            type = "tool_use"
            id = "tu_001"
            name = "search"
            input = {"query": "test"}

        result = self.store._normalize_content([DuckBlock()])
        self.assertEqual(result[0]["type"], "tool_use")
        self.assertEqual(result[0]["name"], "search")

    def test_roundtrip_assistant_with_tool_use(self):
        self.store.create("s1", "test", "m1")

        class FakeBlock:
            type = "text"
            text = "Let me search."

            def model_dump(self):
                return {"type": "text", "text": "Let me search."}

        msg = {"role": "assistant", "content": [FakeBlock()]}
        self.store.append_messages("s1", [msg])
        history, _ = self.store.load("s1")
        self.assertEqual(len(history), 1)
        self.assertIsInstance(history[0]["content"], list)
        self.assertEqual(history[0]["content"][0]["type"], "text")


class TestCleanupEmptySessions(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)
        self.store = SessionStore(self.root)

    def test_removes_empty_sessions(self):
        self.store.create("202606171000-aaaa", "empty1", "m1")
        self.store.create("202606171100-bbbb", "empty2", "m1")
        removed = self.store.cleanup_empty_sessions()
        self.assertEqual(sorted(removed), ["202606171000-aaaa", "202606171100-bbbb"])
        self.assertEqual(self.store.list_sessions(), [])
        # Date dir should also be cleaned up
        date_dir = self.root / ".sessions" / "20260617"
        self.assertFalse(date_dir.exists())

    def test_keeps_sessions_with_history(self):
        self.store.create("202606171000-aaaa", "empty", "m1")
        self.store.create("202606171100-bbbb", "active", "m1")
        self.store.append_messages("202606171100-bbbb", [{"role": "user", "content": "hi"}])
        removed = self.store.cleanup_empty_sessions()
        self.assertEqual(removed, ["202606171000-aaaa"])
        remaining = self.store.list_sessions()
        self.assertEqual(len(remaining), 1)
        self.assertEqual(remaining[0]["session_id"], "202606171100-bbbb")

    def test_mixed_dates(self):
        self.store.create("202606171000-aaaa", "old-empty", "m1")
        self.store.create("202606181000-bbbb", "new-empty", "m1")
        self.store.create("202606181100-cccc", "new-active", "m1")
        self.store.append_messages("202606181100-cccc", [{"role": "user", "content": "hi"}])
        removed = self.store.cleanup_empty_sessions()
        self.assertEqual(sorted(removed), ["202606171000-aaaa", "202606181000-bbbb"])
        # Both date dirs with only empty sessions should be removed
        self.assertFalse((self.root / ".sessions" / "20260617").exists())
        # Date dir with active session should remain
        self.assertTrue((self.root / ".sessions" / "20260618").exists())

    def test_no_sessions_returns_empty(self):
        removed = self.store.cleanup_empty_sessions()
        self.assertEqual(removed, [])

    def test_legacy_flat_layout_session(self):
        """Legacy sessions without date prefix are also cleaned."""
        # Create in legacy flat layout
        legacy_dir = self.root / ".sessions" / "oldsession-xxxx"
        legacy_dir.mkdir(parents=True)
        (legacy_dir / "meta.json").write_text(
            json.dumps({"session_id": "oldsession-xxxx", "history_turns": 0, "name": "legacy"}),
            encoding="utf-8",
        )
        (legacy_dir / "history.jsonl").write_text("", encoding="utf-8")
        removed = self.store.cleanup_empty_sessions()
        self.assertEqual(removed, ["oldsession-xxxx"])


if __name__ == "__main__":
    unittest.main()
