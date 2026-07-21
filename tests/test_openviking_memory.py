import unittest

from my_novel_agent.openviking_memory import OpenVikingMemoryRuntime


class _FakeContext:
    def __init__(self, **kwargs):
        self.uri = kwargs.get("uri")
        self.context_type = kwargs.get("context_type")
        self.score = kwargs.get("score")
        self.abstract = kwargs.get("abstract")
        self.overview = kwargs.get("overview")
        self.match_reason = kwargs.get("match_reason")


class _FakeSearchResult:
    def __init__(self, memories=None, resources=None):
        self.memories = list(memories or [])
        self.resources = list(resources or [])


class _FakeSession:
    def __init__(self, calls: list, session_id: str = ""):
        self.calls = calls
        self.session_id = session_id
        self.used_calls = []

    def used(self, contexts=None, skill=None):
        payload = {"contexts": list(contexts or []), "skill": skill}
        self.used_calls.append(payload)
        self.calls.append(
            {
                "method": "used",
                "session_id": self.session_id,
                **payload,
            }
        )


class _FakeEmbeddedClient:
    def __init__(self, path: str, responses: list, calls: list):
        self.path = path
        self._responses = list(responses)
        self.calls = calls
        self.fake_session = _FakeSession(calls)

    def initialize(self):
        self.calls.append({"method": "initialize", "path": self.path})

    def get_session(self, session_id: str, *, auto_create: bool = False):
        self.calls.append(
            {
                "method": "get_session",
                "session_id": session_id,
                "auto_create": auto_create,
            }
        )
        return self._responses.pop(0)

    def search(self, query: str, target_uri="", session_id=None, limit=10, **_kwargs):
        self.calls.append(
            {
                "method": "search",
                "query": query,
                "target_uri": list(target_uri) if isinstance(target_uri, list) else target_uri,
                "session_id": session_id,
                "limit": limit,
            }
        )
        return self._responses.pop(0)

    def add_message(self, session_id: str, role: str, content=None, **_kwargs):
        self.calls.append(
            {
                "method": "add_message",
                "session_id": session_id,
                "role": role,
                "content": content,
            }
        )
        return self._responses.pop(0)

    def commit_session(self, session_id: str):
        self.calls.append({"method": "commit_session", "session_id": session_id})
        return self._responses.pop(0)

    def get_task(self, task_id: str):
        self.calls.append({"method": "get_task", "task_id": task_id})
        return self._responses.pop(0)

    def session(self, session_id: str, must_exist: bool = False):
        self.calls.append(
            {
                "method": "session",
                "session_id": session_id,
                "must_exist": must_exist,
            }
        )
        self.fake_session.session_id = session_id
        return self.fake_session


class OpenVikingMemoryRuntimeTests(unittest.TestCase):
    def _make_runtime(self, responses):
        calls = []

        def factory(path: str):
            return _FakeEmbeddedClient(path, responses, calls)

        runtime = OpenVikingMemoryRuntime(
            path="./data",
            client_factory=factory,
        )
        return runtime, calls

    def test_search_renders_memory_block_and_prefers_memory_results(self):
        runtime, calls = self._make_runtime(
            [
                {"session_id": "202605221248-8f3a"},
                _FakeSearchResult(
                    memories=[
                        _FakeContext(
                            uri="viking://user/memories/profile/hero-secret",
                            context_type="memory",
                            score=0.92,
                            abstract="主角在第三卷前一直隐瞒自己的真实姓氏。",
                            overview="这条记忆与角色身份揭露节奏有关。",
                        ),
                        _FakeContext(
                            uri="viking://agent/memories/patterns/reveal-pacing",
                            context_type="memory",
                            score=0.81,
                            abstract="揭示身份时应保留两层误导信息。",
                        ),
                    ],
                    resources=[
                        _FakeContext(
                            uri="viking://resources/project/notes",
                            context_type="resource",
                            score=0.99,
                            abstract="不应被自动注入的资源内容",
                        )
                    ],
                ),
            ]
        )

        start = runtime.start_session("202605221248-8f3a")
        result = runtime.search("主角身份暴露的铺垫")

        self.assertTrue(start["ok"])
        self.assertTrue(result["ok"])
        self.assertEqual("initialize", calls[0]["method"])
        self.assertEqual("./data", calls[0]["path"])
        self.assertEqual("get_session", calls[1]["method"])
        self.assertTrue(calls[1]["auto_create"])
        self.assertEqual("search", calls[2]["method"])
        self.assertEqual("202605221248-8f3a", calls[2]["session_id"])
        self.assertEqual(
            ["viking://user/memories", "viking://agent/memories"],
            calls[2]["target_uri"],
        )
        self.assertIn("<openviking_memory>", result["memory_block"])
        self.assertIn("hero-secret", result["memory_block"])
        self.assertNotIn("project/notes", result["memory_block"])
        self.assertEqual(
            [
                "viking://user/memories/profile/hero-secret",
                "viking://agent/memories/patterns/reveal-pacing",
            ],
            result["used_contexts"],
        )

        used = runtime.record_used(result["used_contexts"])
        self.assertTrue(used["ok"])
        self.assertEqual("session", calls[3]["method"])
        self.assertEqual("used", calls[4]["method"])
        self.assertEqual(
            ["viking://user/memories/profile/hero-secret", "viking://agent/memories/patterns/reveal-pacing"],
            calls[4]["contexts"],
        )

    def test_sync_commit_and_task_poll_use_embedded_client_methods(self):
        runtime, calls = self._make_runtime(
            [
                {"session_id": "202605221248-8f3a"},
                {"session_id": "202605221248-8f3a", "message_count": 1},
                {"session_id": "202605221248-8f3a", "message_count": 2},
                {
                    "session_id": "202605221248-8f3a",
                    "status": "accepted",
                    "task_id": "task-123",
                    "archive_uri": "viking://session/default/202605221248-8f3a/history/archive_001",
                },
                {
                    "task_id": "task-123",
                    "task_type": "session_commit",
                    "status": "completed",
                    "result": {"session_id": "202605221248-8f3a"},
                },
            ]
        )

        runtime.start_session("202605221248-8f3a")
        user_sync = runtime.sync_message("user", "你好")
        assistant_sync = runtime.sync_message("assistant", "已完成")
        commit = runtime.commit()
        task = runtime.refresh_commit_status()

        self.assertTrue(user_sync["ok"])
        self.assertTrue(assistant_sync["ok"])
        self.assertTrue(commit["ok"])
        self.assertTrue(task["ok"])
        self.assertEqual("add_message", calls[2]["method"])
        self.assertEqual("user", calls[2]["role"])
        self.assertEqual("add_message", calls[3]["method"])
        self.assertEqual("assistant", calls[3]["role"])
        self.assertEqual("commit_session", calls[4]["method"])
        self.assertEqual("get_task", calls[5]["method"])
        self.assertEqual("task-123", calls[5]["task_id"])

    def test_memory_off_skips_automatic_search_and_sync(self):
        runtime, calls = self._make_runtime([{"session_id": "202605221248-8f3a"}])
        runtime.start_session("202605221248-8f3a")
        runtime.set_enabled(False)

        search = runtime.search("测试")
        sync = runtime.sync_message("user", "不会同步")

        self.assertFalse(search["ok"])
        self.assertEqual("disabled", search["skipped"])
        self.assertFalse(sync["ok"])
        self.assertEqual("disabled", sync["skipped"])
        self.assertEqual(2, len(calls))


if __name__ == "__main__":
    unittest.main()
