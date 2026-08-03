"""FileMemoryRuntime 外部行为测试。

seam：model_call 构造注入（召回与提取共用），tempdir 真实文件读写。
"""
import json
import tempfile
import unittest
from pathlib import Path

from my_novel_agent.file_memory import (
    FileMemoryRuntime,
    default_memory_root,
    sanitize_project_key,
)


class _ModelCall:
    """记录调用参数、按序返回预设文本的 model_call 替身。"""

    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = []

    def __call__(self, *, system, messages):
        if len(self.calls) >= len(self._responses):
            raise AssertionError("model_call 调用次数超出预设响应数")
        self.calls.append({"system": system, "messages": list(messages)})
        response = self._responses[len(self.calls) - 1]
        if isinstance(response, Exception):
            raise response
        return response


def _write_memory_file(memory_dir: Path, filename: str, *, name: str, description: str, mtype: str, body: str):
    memory_dir.mkdir(parents=True, exist_ok=True)
    text = f"---\nname: {name}\ndescription: {description}\ntype: {mtype}\n---\n\n{body}\n"
    (memory_dir / filename).write_text(text, encoding="utf-8")


class ProjectKeyTests(unittest.TestCase):
    def test_sanitize_replaces_non_alphanumeric_runs(self):
        self.assertEqual(
            "d-develop-NovelAgent-my-novel-agent",
            sanitize_project_key("d:\\develop\\NovelAgent\\my-novel-agent"),
        )
        self.assertEqual("home-user-novels", sanitize_project_key("/home/user/novels"))

    def test_default_root_under_home(self):
        home = Path(tempfile.mkdtemp())
        root = default_memory_root(Path("/home/user/novels"), home=home)
        self.assertEqual(
            home / ".novel-agent" / "projects" / "home-user-novels" / "memory",
            root,
        )


class PrepareTurnTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.workdir = self.home / "work"
        self.workdir.mkdir()
        self.runtime = FileMemoryRuntime(workdir=self.workdir, home=self.home)

    def test_no_memory_dir_returns_empty_block_without_model_call(self):
        model = _ModelCall([])
        runtime = FileMemoryRuntime(workdir=self.workdir, home=self.home, model_call=model)
        result = runtime.prepare_turn("主角的秘密是什么")
        self.assertTrue(result["ok"])
        self.assertEqual("", result["memory_block"])
        self.assertEqual([], model.calls)

    def test_disabled_is_skipped(self):
        runtime = FileMemoryRuntime(workdir=self.workdir, home=self.home, enabled=False)
        result = runtime.prepare_turn("任意查询")
        self.assertFalse(result["ok"])
        self.assertEqual("disabled", result["skipped"])

    def test_selected_memory_rendered_into_block(self):
        _write_memory_file(
            self.runtime.memory_dir, "concise-reply.md",
            name="简洁回复偏好", description="用户不希望在响应末尾看到总结",
            mtype="feedback", body="不要在每次响应末尾总结已完成的操作。",
        )
        _write_memory_file(
            self.runtime.memory_dir, "protagonist-goal.md",
            name="主角目标", description="主角想成为天下第一剑客",
            mtype="project", body="主角的长期目标是成为天下第一剑客。",
        )
        (self.runtime.memory_dir / "MEMORY.md").write_text(
            "# 记忆索引\n\n"
            "- [简洁回复偏好](concise-reply.md) — 用户不希望在响应末尾看到总结\n"
            "- [主角目标](protagonist-goal.md) — 主角想成为天下第一剑客\n",
            encoding="utf-8",
        )
        model = _ModelCall([json.dumps({"selected_memories": ["concise-reply.md"]})])
        runtime = FileMemoryRuntime(workdir=self.workdir, home=self.home, model_call=model)

        result = runtime.prepare_turn("帮我写下一章")

        self.assertTrue(result["ok"])
        self.assertIn("<novel_memory>", result["memory_block"])
        self.assertIn("不要在每次响应末尾总结已完成的操作。", result["memory_block"])
        self.assertIn("简洁回复偏好", result["memory_block"])
        self.assertNotIn("天下第一剑客", result["memory_block"])
        self.assertEqual(["concise-reply.md"], result["used_contexts"])
        # manifest 与查询都送到了模型
        prompt_text = model.calls[0]["messages"][-1]["content"]
        self.assertIn("concise-reply.md", prompt_text)
        self.assertIn("protagonist-goal.md", prompt_text)
        self.assertIn("帮我写下一章", prompt_text)

    def test_hallucinated_filenames_are_filtered(self):
        _write_memory_file(
            self.runtime.memory_dir, "real.md",
            name="真实记忆", description="存在的记忆", mtype="user", body="内容A",
        )
        model = _ModelCall([json.dumps({"selected_memories": ["ghost.md", "real.md"]})])
        runtime = FileMemoryRuntime(workdir=self.workdir, home=self.home, model_call=model)

        result = runtime.prepare_turn("查询")

        self.assertTrue(result["ok"])
        self.assertEqual(["real.md"], result["used_contexts"])
        self.assertIn("内容A", result["memory_block"])

    def test_selection_capped_at_five(self):
        for i in range(7):
            _write_memory_file(
                self.runtime.memory_dir, f"m{i}.md",
                name=f"记忆{i}", description=f"描述{i}", mtype="user", body=f"内容{i}",
            )
        model = _ModelCall([json.dumps({"selected_memories": [f"m{i}.md" for i in range(7)]})])
        runtime = FileMemoryRuntime(workdir=self.workdir, home=self.home, model_call=model)

        result = runtime.prepare_turn("查询")

        self.assertEqual([f"m{i}.md" for i in range(5)], result["used_contexts"])

    def test_missing_index_falls_back_to_directory_scan(self):
        _write_memory_file(
            self.runtime.memory_dir, "scanned.md",
            name="扫描记忆", description="无索引时靠扫描发现", mtype="user", body="内容S",
        )
        model = _ModelCall([json.dumps({"selected_memories": ["scanned.md"]})])
        runtime = FileMemoryRuntime(workdir=self.workdir, home=self.home, model_call=model)

        result = runtime.prepare_turn("查询")

        self.assertTrue(result["ok"])
        self.assertIn("内容S", result["memory_block"])
        self.assertIn("scanned.md", model.calls[0]["messages"][-1]["content"])

    def test_invalid_json_selection_returns_empty_block(self):
        _write_memory_file(
            self.runtime.memory_dir, "real.md",
            name="真实记忆", description="存在的记忆", mtype="user", body="内容A",
        )
        model = _ModelCall(["这不是 JSON"])
        runtime = FileMemoryRuntime(workdir=self.workdir, home=self.home, model_call=model)

        result = runtime.prepare_turn("查询")

        self.assertTrue(result["ok"])
        self.assertEqual("", result["memory_block"])
        self.assertEqual([], result["used_contexts"])

    def test_model_error_is_reported_not_raised(self):
        _write_memory_file(
            self.runtime.memory_dir, "real.md",
            name="真实记忆", description="存在的记忆", mtype="user", body="内容A",
        )
        model = _ModelCall([RuntimeError("boom")])
        runtime = FileMemoryRuntime(workdir=self.workdir, home=self.home, model_call=model)

        result = runtime.prepare_turn("查询")

        self.assertFalse(result["ok"])
        self.assertEqual("boom", result["error"])

    def test_staleness_disclaimer_in_block_header(self):
        _write_memory_file(
            self.runtime.memory_dir, "real.md",
            name="真实记忆", description="存在的记忆", mtype="user", body="内容A",
        )
        model = _ModelCall([json.dumps({"selected_memories": ["real.md"]})])
        runtime = FileMemoryRuntime(workdir=self.workdir, home=self.home, model_call=model)

        result = runtime.prepare_turn("查询")

        self.assertIn("记忆", result["memory_block"])
        self.assertIn("现状", result["memory_block"])


class CommitTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.workdir = self.home / "work"
        self.workdir.mkdir()
        self.events = []
        self.transcript = [
            {"role": "user", "content": "以后不要在响应末尾总结。"},
            {"role": "assistant", "content": "好的，之后保持简洁。"},
        ]

    def _runtime(self, responses):
        return FileMemoryRuntime(
            workdir=self.workdir,
            home=self.home,
            model_call=_ModelCall(responses),
            log_event=lambda event, component, payload: self.events.append((event, component, payload)),
        )

    def _commit_and_join(self, runtime, **kwargs):
        result = runtime.commit(messages=self.transcript, **kwargs)
        runtime.wait_pending(timeout=5)
        return result

    def test_commit_returns_async_and_writes_files_with_index(self):
        model_response = json.dumps({"memories": [
            {
                "filename": "concise-reply.md",
                "type": "feedback",
                "name": "简洁回复偏好",
                "description": "用户不希望在响应末尾看到总结",
                "content": "不要在响应末尾总结。\n\n**Why:** 用户明确表示可以自己看 diff。\n**How to apply:** 省略尾部总结。",
            },
            {
                "filename": "user-style.md",
                "type": "user",
                "name": "用户风格",
                "description": "用户偏好直接了当的沟通",
                "content": "用户偏好直接了当的沟通。",
            },
        ]})
        runtime = self._runtime([model_response])

        result = self._commit_and_join(runtime, system="lead system prompt")

        self.assertEqual({"ok": True, "async": True}, result)
        memory_dir = runtime.memory_dir
        feedback = (memory_dir / "concise-reply.md").read_text(encoding="utf-8")
        self.assertIn("name: 简洁回复偏好", feedback)
        self.assertIn("type: feedback", feedback)
        self.assertIn("**Why:**", feedback)
        self.assertIn("不要在响应末尾总结。", feedback)
        self.assertTrue((memory_dir / "user-style.md").is_file())
        index = (memory_dir / "MEMORY.md").read_text(encoding="utf-8")
        self.assertIn("[简洁回复偏好](concise-reply.md)", index)
        self.assertIn("[用户风格](user-style.md)", index)

    def test_extraction_prompt_carries_transcript_system_and_manifest(self):
        _write_memory_file(
            self.home / ".novel-agent" / "projects" / sanitize_project_key(str(self.workdir)) / "memory",
            "existing.md",
            name="已有记忆", description="旧记忆", mtype="user", body="旧内容",
        )
        runtime = self._runtime([json.dumps({"memories": []})])

        self._commit_and_join(runtime, system="lead system prompt")

        call = runtime._model_call.calls[0]
        self.assertEqual("lead system prompt", call["system"])
        self.assertEqual(self.transcript + [call["messages"][-1]], call["messages"])
        self.assertEqual("user", call["messages"][-1]["role"])
        self.assertIn("existing.md", call["messages"][-1]["content"])
        self.assertIn("已有记忆", call["messages"][-1]["content"])

    def test_empty_extraction_writes_nothing(self):
        runtime = self._runtime([json.dumps({"memories": []})])

        self._commit_and_join(runtime)

        self.assertFalse(runtime.memory_dir.exists())

    def test_existing_file_is_updated_not_duplicated(self):
        memory_dir = self.home / ".novel-agent" / "projects" / sanitize_project_key(str(self.workdir)) / "memory"
        _write_memory_file(
            memory_dir, "concise-reply.md",
            name="简洁回复偏好", description="旧描述", mtype="feedback", body="旧版本内容",
        )
        model_response = json.dumps({"memories": [{
            "filename": "concise-reply.md",
            "type": "feedback",
            "name": "简洁回复偏好",
            "description": "更新后的描述",
            "content": "新版本内容",
        }]})
        runtime = self._runtime([model_response])

        self._commit_and_join(runtime)

        updated = (memory_dir / "concise-reply.md").read_text(encoding="utf-8")
        self.assertIn("新版本内容", updated)
        self.assertNotIn("旧版本内容", updated)
        files = sorted(p.name for p in memory_dir.glob("*.md"))
        self.assertEqual(["MEMORY.md", "concise-reply.md"], files)
        index = (memory_dir / "MEMORY.md").read_text(encoding="utf-8")
        self.assertEqual(1, index.count("concise-reply.md"))
        self.assertIn("更新后的描述", index)

    def test_invalid_entries_are_skipped(self):
        model_response = json.dumps({"memories": [
            {"filename": "good.md", "type": "user", "name": "好记忆", "description": "有效", "content": "内容"},
            {"filename": "bad-type.md", "type": "nonsense", "name": "坏类型", "description": "x", "content": "y"},
            {"filename": "../escape.md", "type": "user", "name": "路径逃逸", "description": "x", "content": "y"},
            {"filename": "MEMORY.md", "type": "user", "name": "覆盖索引", "description": "x", "content": "y"},
            {"filename": "empty.md", "type": "user", "name": "", "description": "x", "content": ""},
        ]})
        runtime = self._runtime([model_response])

        self._commit_and_join(runtime)

        files = sorted(p.name for p in runtime.memory_dir.glob("*.md"))
        self.assertEqual(["MEMORY.md", "good.md"], files)

    def test_commit_skips_without_messages(self):
        runtime = self._runtime([])
        result = runtime.commit(messages=None)
        self.assertEqual({"ok": False, "skipped": "no_messages"}, result)

    def test_commit_skips_without_model_call(self):
        runtime = FileMemoryRuntime(workdir=self.workdir, home=self.home)
        result = runtime.commit(messages=self.transcript)
        self.assertEqual({"ok": False, "skipped": "no_model"}, result)

    def test_commit_disabled_requires_allow_disabled(self):
        runtime = self._runtime([])
        runtime.set_enabled(False)
        self.assertEqual({"ok": False, "skipped": "disabled"}, runtime.commit(messages=self.transcript, allow_disabled=False))

    def test_commit_model_error_is_best_effort(self):
        runtime = self._runtime([RuntimeError("extract boom")])

        result = self._commit_and_join(runtime)

        self.assertEqual({"ok": True, "async": True}, result)
        self.assertEqual("extract boom", runtime.last_error)
        self.assertFalse((runtime.memory_dir / "MEMORY.md").exists())
        self.assertTrue(any(event == "memory_error" for event, _, _ in self.events))

    def test_invalid_model_json_is_best_effort(self):
        runtime = self._runtime(["完全不是 JSON"])

        self._commit_and_join(runtime)

        self.assertTrue(runtime.last_error)
        self.assertFalse((runtime.memory_dir / "MEMORY.md").exists())


if __name__ == "__main__":
    unittest.main()
