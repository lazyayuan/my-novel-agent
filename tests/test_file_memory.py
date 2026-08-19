"""FileMemoryRuntime 外部行为测试。

seam：model_call 构造注入（召回与提取共用），tempdir 真实文件读写。
"""
import json
import os
import tempfile
import time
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

    def __call__(self, *, system, messages, tools=None, trace_meta=None):
        if len(self.calls) >= len(self._responses):
            raise AssertionError("model_call 调用次数超出预设响应数")
        self.calls.append({"system": system, "messages": list(messages), "tools": tools})
        response = self._responses[len(self.calls) - 1]
        if isinstance(response, Exception):
            raise response
        return response


def _write_memory_file(memory_dir: Path, filename: str, *, name: str, description: str,
                       mtype: str, body: str, owner: str = ""):
    memory_dir.mkdir(parents=True, exist_ok=True)
    owner_line = f"memory_owner: {owner}\n" if owner else ""
    text = f"---\nname: {name}\ndescription: {description}\ntype: {mtype}\n{owner_line}---\n\n{body}\n"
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

    def test_recall_is_limited_to_agent_and_shared_memories(self):
        _write_memory_file(
            self.runtime.memory_dir, "shared.md",
            name="共享记忆", description="所有 agent 可见", mtype="project", body="共享内容",
        )
        _write_memory_file(
            self.runtime.memory_dir, "writer.md",
            name="写作记忆", description="writer 专属", mtype="project", body="写作内容",
            owner="writer_agent",
        )
        _write_memory_file(
            self.runtime.memory_dir, "lead.md",
            name="lead 记忆", description="lead 专属", mtype="project", body="lead 内容",
            owner="lead_agent",
        )
        _write_memory_file(
            self.runtime.memory_dir, "invalid.md",
            name="非法归属", description="不应可见", mtype="project", body="非法内容",
            owner="reviewer",
        )
        model = _ModelCall([json.dumps({
            "selected_memories": ["shared.md", "writer.md", "lead.md", "invalid.md"]
        })])
        runtime = FileMemoryRuntime(workdir=self.workdir, home=self.home, model_call=model)

        result = runtime.prepare_turn("查询", agent="writer_agent")

        self.assertEqual(["shared.md", "writer.md"], result["used_contexts"])
        self.assertIn("共享内容", result["memory_block"])
        self.assertIn("写作内容", result["memory_block"])
        self.assertNotIn("lead 内容", result["memory_block"])
        self.assertNotIn("非法内容", result["memory_block"])
        prompt = model.calls[0]["messages"][-1]["content"]
        self.assertIn("shared.md", prompt)
        self.assertIn("writer.md", prompt)
        self.assertNotIn("lead.md", prompt)
        self.assertNotIn("invalid.md", prompt)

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

    def test_recall_manifest_sorted_by_mtime_with_relative_age(self):
        now = time.time()
        _write_memory_file(
            self.runtime.memory_dir, "old.md",
            name="旧记忆", description="十天前的", mtype="user", body="旧内容",
        )
        os.utime(self.runtime.memory_dir / "old.md", (now, now - 10 * 86400))
        _write_memory_file(
            self.runtime.memory_dir, "new.md",
            name="新记忆", description="今天的", mtype="user", body="新内容",
        )
        os.utime(self.runtime.memory_dir / "new.md", (now, now))
        model = _ModelCall([json.dumps({"selected_memories": ["new.md"]})])
        runtime = FileMemoryRuntime(workdir=self.workdir, home=self.home, model_call=model)

        runtime.prepare_turn("查询")

        prompt = model.calls[0]["messages"][-1]["content"]
        # 新记忆排在旧记忆前面
        self.assertLess(prompt.index("new.md"), prompt.index("old.md"))
        self.assertIn("today", prompt)
        self.assertIn("10 days ago", prompt)

    def test_recall_manifest_capped_at_200_most_recent(self):
        now = time.time()
        for i in range(205):
            _write_memory_file(
                self.runtime.memory_dir, f"m{i:03d}.md",
                name=f"记忆{i}", description=f"描述{i}", mtype="user", body=f"内容{i}",
            )
            # i 越小 mtime 越新
            os.utime(self.runtime.memory_dir / f"m{i:03d}.md", (now, now - i * 60))
        model = _ModelCall([json.dumps({"selected_memories": []})])
        runtime = FileMemoryRuntime(workdir=self.workdir, home=self.home, model_call=model)

        runtime.prepare_turn("查询")

        prompt = model.calls[0]["messages"][-1]["content"]
        self.assertIn("m000.md", prompt)
        self.assertNotIn("m204.md", prompt)

    def test_memory_block_includes_relative_age(self):
        now = time.time()
        _write_memory_file(
            self.runtime.memory_dir, "real.md",
            name="真实记忆", description="存在的记忆", mtype="user", body="内容A",
        )
        os.utime(self.runtime.memory_dir / "real.md", (now, now - 3 * 86400))
        model = _ModelCall([json.dumps({"selected_memories": ["real.md"]})])
        runtime = FileMemoryRuntime(workdir=self.workdir, home=self.home, model_call=model)

        result = runtime.prepare_turn("查询")

        self.assertIn("3 days ago", result["memory_block"])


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

    def test_model_owner_is_written_and_missing_owner_is_shared(self):
        model_response = json.dumps({"memories": [
            {
                "filename": "writer.md",
                "type": "project",
                "name": "写作记忆",
                "description": "写作专属",
                "content": "写作内容",
                "memory_owner": "writer_agent",
            },
            {
                "filename": "shared.md",
                "type": "project",
                "name": "共享记忆",
                "description": "共享内容",
                "content": "共享内容",
            },
        ]})
        runtime = self._runtime([model_response])

        self._commit_and_join(runtime, agent="writer_agent")

        writer = (runtime.memory_dir / "writer.md").read_text(encoding="utf-8")
        shared = (runtime.memory_dir / "shared.md").read_text(encoding="utf-8")
        self.assertIn("memory_owner: writer_agent", writer)
        self.assertNotIn("memory_owner:", shared)

    def test_invalid_owner_is_sent_back_for_one_correction(self):
        first = json.dumps({"memories": [{
            "filename": "writer.md", "type": "project", "name": "写作记忆",
            "description": "写作专属", "content": "写作内容", "memory_owner": "writer",
        }]})
        second = json.dumps({"memories": [{
            "filename": "writer.md", "type": "project", "name": "写作记忆",
            "description": "写作专属", "content": "写作内容", "memory_owner": "writer_agent",
        }]})
        runtime = self._runtime([first, second])

        self._commit_and_join(runtime, agent="writer_agent")

        self.assertEqual(2, len(runtime._model_call.calls))
        correction_prompt = runtime._model_call.calls[1]["messages"][-1]["content"]
        self.assertIn("memory_owner", correction_prompt)
        self.assertIn("writer", correction_prompt)
        self.assertIn("lead_agent", correction_prompt)
        self.assertTrue((runtime.memory_dir / "writer.md").is_file())

    def test_owner_invalid_after_correction_is_not_written_but_valid_item_is(self):
        first = json.dumps({"memories": [{
            "filename": "bad.md", "type": "project", "name": "坏记忆",
            "description": "非法", "content": "不应落盘", "memory_owner": "reviewer",
        }]})
        second = json.dumps({"memories": [
            {
                "filename": "good.md", "type": "project", "name": "好记忆",
                "description": "合法", "content": "应落盘", "memory_owner": "graph_agent",
            },
            {
                "filename": "bad.md", "type": "project", "name": "坏记忆",
                "description": "非法", "content": "不应落盘", "memory_owner": "reviewer",
            },
        ]})
        runtime = self._runtime([first, second])

        self._commit_and_join(runtime, agent="graph_agent")

        self.assertTrue((runtime.memory_dir / "good.md").is_file())
        self.assertFalse((runtime.memory_dir / "bad.md").exists())
        self.assertEqual(1, runtime.last_commit["skipped"])
        self.assertTrue(any(event == "memory_warning" for event, _, _ in self.events))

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

    def test_omitting_owner_when_updating_makes_memory_shared(self):
        memory_dir = self.home / ".novel-agent" / "projects" / sanitize_project_key(str(self.workdir)) / "memory"
        _write_memory_file(
            memory_dir, "writer.md",
            name="写作记忆", description="旧归属", mtype="project", body="旧内容",
            owner="writer_agent",
        )
        model_response = json.dumps({"memories": [{
            "filename": "writer.md",
            "type": "project",
            "name": "写作记忆",
            "description": "更新后共享",
            "content": "新内容",
        }]})
        runtime = self._runtime([model_response])

        self._commit_and_join(runtime, agent="writer_agent")

        updated = (memory_dir / "writer.md").read_text(encoding="utf-8")
        self.assertNotIn("memory_owner:", updated)
        self.assertIn("新内容", updated)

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

    def test_removals_delete_known_memory_files_and_rebuild_index(self):
        memory_dir = self.home / ".novel-agent" / "projects" / sanitize_project_key(str(self.workdir)) / "memory"
        _write_memory_file(
            memory_dir, "stale.md",
            name="过时记忆", description="已失效", mtype="user", body="旧内容",
        )
        _write_memory_file(
            memory_dir, "keep.md",
            name="保留记忆", description="仍有效", mtype="user", body="新内容",
        )
        model_response = json.dumps({
            "memories": [],
            "removals": ["stale.md"],
        })
        runtime = self._runtime([model_response])

        self._commit_and_join(runtime)

        self.assertFalse((memory_dir / "stale.md").exists())
        self.assertTrue((memory_dir / "keep.md").is_file())
        index = (memory_dir / "MEMORY.md").read_text(encoding="utf-8")
        self.assertNotIn("stale.md", index)
        self.assertIn("keep.md", index)
        self.assertEqual({"written": [], "removed": ["stale.md"], "skipped": 0}, runtime.last_commit)

    def test_removals_skip_unsafe_and_unknown_files(self):
        memory_dir = self.home / ".novel-agent" / "projects" / sanitize_project_key(str(self.workdir)) / "memory"
        _write_memory_file(
            memory_dir, "known.md",
            name="已知记忆", description="应被删除", mtype="user", body="内容",
        )
        model_response = json.dumps({
            "memories": [],
            "removals": ["../escape.md", "MEMORY.md", "ghost.md", "known.md"],
        })
        runtime = self._runtime([model_response])

        self._commit_and_join(runtime)

        # 仅删除清单已知的 known.md；路径逃逸/索引/不存在的文件跳过
        self.assertFalse((memory_dir / "known.md").exists())
        self.assertTrue((memory_dir / "MEMORY.md").is_file())
        self.assertEqual({"written": [], "removed": ["known.md"], "skipped": 3}, runtime.last_commit)

    def test_second_commit_with_empty_window_skips_model_call(self):
        runtime = self._runtime([json.dumps({"memories": []})])
        self._commit_and_join(runtime)
        self.assertEqual(1, len(runtime._model_call.calls))
        # 游标已到尾：再次 commit 窗口为空，不发模型调用
        self._commit_and_join(runtime)
        self.assertEqual(1, len(runtime._model_call.calls))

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


class CursorAdvanceTests(unittest.TestCase):
    """游标推进规则：成功才推进，失败不推进（下轮同窗口重试）。"""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.workdir = self.home / "work"
        self.workdir.mkdir()
        self.transcript = [
            {"role": "user", "content": "以后不要在响应末尾总结。"},
            {"role": "assistant", "content": "好的，之后保持简洁。"},
        ]

    def _runtime(self, responses):
        return FileMemoryRuntime(
            workdir=self.workdir, home=self.home, model_call=_ModelCall(responses),
        )

    def test_success_advances_cursor_to_tail(self):
        runtime = self._runtime([json.dumps({"memories": []})])
        result = runtime.on_round_end(messages=self.transcript)
        self.assertTrue(result["ok"])
        runtime.wait_pending(timeout=5)
        self.assertEqual(len(self.transcript), runtime._cursor)

    def test_success_with_written_files_advances_cursor(self):
        response = json.dumps({"memories": [{
            "filename": "style.md", "type": "user", "name": "风格",
            "description": "偏好", "content": "内容",
        }]})
        runtime = self._runtime([response])
        runtime.on_round_end(messages=self.transcript)
        runtime.wait_pending(timeout=5)
        self.assertTrue((runtime.memory_dir / "style.md").is_file())
        self.assertEqual(len(self.transcript), runtime._cursor)

    def test_model_failure_keeps_cursor_for_retry(self):
        runtime = self._runtime([RuntimeError("extract boom")])
        runtime.on_round_end(messages=self.transcript)
        runtime.wait_pending(timeout=5)
        self.assertEqual(0, runtime._cursor)
        self.assertEqual("extract boom", runtime.last_error)
        # 游标不动 → 下一轮计数仍覆盖相同窗口
        self.assertEqual(2, runtime.count_new_messages(self.transcript))

    def test_invalid_json_keeps_cursor_for_retry(self):
        runtime = self._runtime(["完全不是 JSON"])
        runtime.on_round_end(messages=self.transcript)
        runtime.wait_pending(timeout=5)
        self.assertEqual(0, runtime._cursor)
        self.assertTrue(runtime.last_error)

    def test_no_new_messages_does_not_trigger(self):
        runtime = self._runtime([])
        runtime.reset_cursor(self.transcript)
        result = runtime.on_round_end(messages=self.transcript)
        self.assertFalse(result["ok"])
        self.assertEqual("no_new_messages", result["skipped"])


class CompactionFallbackTests(unittest.TestCase):
    """压缩兜底：note_compaction 后窗口从 0 起，标志消费后清除。"""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.workdir = self.home / "work"
        self.workdir.mkdir()

    def test_note_compaction_resets_window_to_full_history(self):
        runtime = FileMemoryRuntime(workdir=self.workdir, home=self.home)
        messages = [
            {"role": "user", "content": "旧消息"},
            {"role": "assistant", "content": "旧回复"},
        ]
        runtime.reset_cursor(messages)
        self.assertEqual(0, runtime.count_new_messages(messages))
        runtime.note_compaction()
        # 消费标志：游标重置为 0，窗口覆盖全量
        self.assertEqual(2, runtime.count_new_messages(messages))
        self.assertEqual(0, runtime._cursor)
        self.assertFalse(runtime._compacted)
        # 标志只消费一次：游标停在 0 直到提取成功，重试窗口不变
        self.assertEqual(2, runtime.count_new_messages(messages))

    def test_extraction_after_compaction_covers_full_window(self):
        messages = [
            {"role": "user", "content": "[压缩摘要] 之前的对话"},
            {"role": "assistant", "content": "保护尾部"},
            {"role": "user", "content": "新消息"},
            {"role": "assistant", "content": "新回复"},
        ]
        runtime = FileMemoryRuntime(
            workdir=self.workdir, home=self.home,
            model_call=_ModelCall([json.dumps({"memories": []})]),
        )
        runtime.reset_cursor(messages[:2])  # 前两条视为已处理
        runtime.note_compaction()

        result = runtime.on_round_end(messages=messages)

        self.assertTrue(result["ok"])
        runtime.wait_pending(timeout=5)
        # 兜底窗口从 0 起：模型收到压缩后的完整列表
        call = runtime._model_call.calls[0]
        self.assertEqual(messages, call["messages"][:-1])
        self.assertEqual(len(messages), runtime._cursor)


class CacheIsomorphismTests(unittest.TestCase):
    """参数同构：提取请求携带与触发轮相同的 tools schema 与捕获 system。"""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.workdir = self.home / "work"
        self.workdir.mkdir()
        self.tools = [{"name": "send_message", "input_schema": {"type": "object"}}]

    def test_extraction_carries_tools_and_captured_system(self):
        runtime = FileMemoryRuntime(
            workdir=self.workdir, home=self.home,
            model_call=_ModelCall([json.dumps({"memories": []})]),
        )
        transcript = [
            {"role": "user", "content": "偏好"},
            {"role": "assistant", "content": "收到"},
        ]
        runtime.on_round_end(messages=transcript, system="触发轮 system", tools=self.tools)
        runtime.wait_pending(timeout=5)

        call = runtime._model_call.calls[0]
        self.assertEqual(self.tools, call["tools"])
        self.assertEqual("触发轮 system", call["system"])

    def test_manual_commit_carries_tools(self):
        runtime = FileMemoryRuntime(
            workdir=self.workdir, home=self.home,
            model_call=_ModelCall([json.dumps({"memories": []})]),
        )
        transcript = [{"role": "user", "content": "偏好"}]
        runtime.commit(messages=transcript, system="sys", tools=self.tools)
        runtime.wait_pending(timeout=5)
        self.assertEqual(self.tools, runtime._model_call.calls[0]["tools"])

    def test_recall_call_stays_tool_free(self):
        _write_memory_file(
            self.runtime_dir(), "real.md",
            name="记忆", description="描述", mtype="user", body="内容",
        )
        runtime = FileMemoryRuntime(
            workdir=self.workdir, home=self.home,
            model_call=_ModelCall([json.dumps({"selected_memories": ["real.md"]})]),
        )
        runtime.prepare_turn("查询")
        self.assertIsNone(runtime._model_call.calls[0]["tools"])

    def runtime_dir(self):
        return self.home / ".novel-agent" / "projects" / sanitize_project_key(str(self.workdir)) / "memory"


class ExtractionWindowTests(unittest.TestCase):
    """提取指令：只分析最近 N 条 + manifest。"""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.workdir = self.home / "work"
        self.workdir.mkdir()

    def test_instruction_carries_window_constraint_and_manifest(self):
        _write_memory_file(
            self.home / ".novel-agent" / "projects" / sanitize_project_key(str(self.workdir)) / "memory",
            "existing.md", name="已有记忆", description="旧记忆", mtype="user", body="旧内容",
        )
        runtime = FileMemoryRuntime(
            workdir=self.workdir, home=self.home,
            model_call=_ModelCall([json.dumps({"memories": []})]),
        )
        transcript = [
            {"role": "user", "content": "一"},
            {"role": "assistant", "content": "二"},
            {"role": "tool", "content": "工具"},
            {"role": "user", "content": "三"},
            {"role": "assistant", "content": "四"},
        ]
        runtime.on_round_end(messages=transcript)
        runtime.wait_pending(timeout=5)

        instruction = runtime._model_call.calls[0]["messages"][-1]["content"]
        # N = user/assistant 计数（跳过 tool）
        self.assertIn("最近的 4 条新消息", instruction)
        self.assertIn("existing.md", instruction)
        # 全量转录仍在，指令是最后一条
        self.assertEqual(transcript, runtime._model_call.calls[0]["messages"][:-1])

    def test_instruction_requires_project_why_how_to_apply(self):
        runtime = FileMemoryRuntime(
            workdir=self.workdir, home=self.home,
            model_call=_ModelCall([json.dumps({"memories": []})]),
        )
        transcript = [
            {"role": "user", "content": "一"},
            {"role": "assistant", "content": "二"},
        ]
        runtime.on_round_end(messages=transcript)
        runtime.wait_pending(timeout=5)

        instruction = runtime._model_call.calls[0]["messages"][-1]["content"]
        project_line = next(
            line for line in instruction.splitlines()
            if line.strip().startswith("- project")
        )
        self.assertIn("**Why:**", project_line)
        self.assertIn("**How to apply:**", project_line)

    def test_instruction_documents_removals_schema(self):
        runtime = FileMemoryRuntime(
            workdir=self.workdir, home=self.home,
            model_call=_ModelCall([json.dumps({"memories": []})]),
        )
        transcript = [
            {"role": "user", "content": "一"},
            {"role": "assistant", "content": "二"},
        ]
        runtime.on_round_end(messages=transcript)
        runtime.wait_pending(timeout=5)

        instruction = runtime._model_call.calls[0]["messages"][-1]["content"]
        self.assertIn("removals", instruction)
        self.assertIn("删除", instruction)


class ThrottleGateTests(unittest.TestCase):
    """节流门：结构保留、阈值恒为 1（每轮通过）、trailing 跳门。"""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.workdir = self.home / "work"
        self.workdir.mkdir()

    def test_gate_threshold_is_hardcoded_one(self):
        from my_novel_agent.file_memory import EXTRACTION_THROTTLE_TURNS
        self.assertEqual(1, EXTRACTION_THROTTLE_TURNS)

    def test_consecutive_rounds_each_pass_gate(self):
        model = _ModelCall([json.dumps({"memories": []}), json.dumps({"memories": []})])
        runtime = FileMemoryRuntime(workdir=self.workdir, home=self.home, model_call=model)
        messages = [
            {"role": "user", "content": "第一轮"},
            {"role": "assistant", "content": "回复一"},
        ]
        self.assertTrue(runtime.on_round_end(messages=messages)["ok"])
        runtime.wait_pending(timeout=5)
        messages += [
            {"role": "user", "content": "第二轮"},
            {"role": "assistant", "content": "回复二"},
        ]
        self.assertTrue(runtime.on_round_end(messages=messages)["ok"])
        runtime.wait_pending(timeout=5)
        # 两轮各触发一次：门不拦
        self.assertEqual(2, len(model.calls))
        self.assertEqual(4, runtime._cursor)


class _GatedModelCall:
    """第一次调用阻塞在 gate 上，用于控制在跑/触发时序。"""

    def __init__(self, responses, gate):
        self._responses = list(responses)
        self._gate = gate
        self.calls = []

    def __call__(self, *, system, messages, **kwargs):
        index = len(self.calls)
        self.calls.append({"system": system, "messages": list(messages), **kwargs})
        if index == 0:
            self._gate.wait(timeout=5)
        if index >= len(self._responses):
            raise AssertionError("model_call 调用次数超出预设响应数")
        response = self._responses[index]
        if isinstance(response, Exception):
            raise response
        return response


class ConcurrencyMergeTests(unittest.TestCase):
    """并发合并：任意时刻最多 1 在跑 + 1 trailing。"""

    def setUp(self):
        import threading
        self.home = Path(tempfile.mkdtemp())
        self.workdir = self.home / "work"
        self.workdir.mkdir()
        self.gate = threading.Event()

    def _wait_for_calls(self, model, count, timeout=5):
        import time
        deadline = time.time() + timeout
        while len(model.calls) < count and time.time() < deadline:
            time.sleep(0.01)
        self.assertGreaterEqual(len(model.calls), count)

    def test_running_triggers_merge_into_single_trailing(self):
        model = _GatedModelCall(
            [json.dumps({"memories": []}), json.dumps({"memories": []})], self.gate)
        runtime = FileMemoryRuntime(workdir=self.workdir, home=self.home, model_call=model)
        messages = [
            {"role": "user", "content": "第一轮"},
            {"role": "assistant", "content": "回复一"},
        ]
        self.assertTrue(runtime.on_round_end(messages=messages)["ok"])
        self._wait_for_calls(model, 1)

        # 在跑期间的两次触发都只合并，不新起线程
        messages += [
            {"role": "user", "content": "第二轮"},
            {"role": "assistant", "content": "回复二"},
        ]
        merged1 = runtime.on_round_end(messages=messages)
        merged2 = runtime.on_round_end(messages=messages)
        self.assertEqual("trailing", merged1.get("merged"))
        self.assertEqual("trailing", merged2.get("merged"))

        self.gate.set()
        runtime.wait_pending(timeout=5)

        # 仅 2 次模型调用：第一次 + 一次 trailing（两次触发合并为一次）
        self.assertEqual(2, len(model.calls))
        # trailing 使用执行时刻的最新 history（4 条）
        self.assertEqual(messages, model.calls[1]["messages"][:-1])
        self.assertEqual(len(messages), runtime._cursor)

    def test_session_replace_during_extraction_discards_cursor_advance(self):
        model = _GatedModelCall([json.dumps({"memories": []})], self.gate)
        runtime = FileMemoryRuntime(workdir=self.workdir, home=self.home, model_call=model)
        messages = [
            {"role": "user", "content": "旧会话消息"},
            {"role": "assistant", "content": "旧会话回复"},
        ]
        runtime.on_round_end(messages=messages)
        self._wait_for_calls(model, 1)
        # 提取进行中会话被替换为新 history（1 条）
        runtime.reset_cursor([{"role": "user", "content": "新会话消息"}])
        self.gate.set()
        runtime.wait_pending(timeout=5)
        # 旧快照的推进被作废：游标保持替换时的值
        self.assertEqual(1, runtime._cursor)

    def test_trailing_after_failure_retries_same_window(self):
        model = _GatedModelCall(
            [RuntimeError("boom"), json.dumps({"memories": []})], self.gate)
        runtime = FileMemoryRuntime(workdir=self.workdir, home=self.home, model_call=model)
        messages = [
            {"role": "user", "content": "第一轮"},
            {"role": "assistant", "content": "回复一"},
        ]
        runtime.on_round_end(messages=messages)
        self._wait_for_calls(model, 1)
        self.assertEqual("trailing", runtime.on_round_end(messages=messages).get("merged"))

        self.gate.set()
        runtime.wait_pending(timeout=5)

        # 第一次失败不动游标，trailing 重试成功推进
        self.assertEqual(2, len(model.calls))
        self.assertEqual(len(messages), runtime._cursor)
        self.assertEqual("", runtime.last_error)


class HistoryReplaceTests(unittest.TestCase):
    """会话替换（novel_new/restore、session_new/切换）：游标置尾、不触发提取。"""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.workdir = self.home / "work"
        self.workdir.mkdir()

    def test_reset_cursor_does_not_trigger_extraction(self):
        model = _ModelCall([])  # 任何调用都会断言失败
        runtime = FileMemoryRuntime(workdir=self.workdir, home=self.home, model_call=model)
        restored = [
            {"role": "user", "content": "恢复的历史消息"},
            {"role": "assistant", "content": "恢复的历史回复"},
        ]
        runtime.reset_cursor(restored)
        runtime.wait_pending(timeout=1)
        self.assertEqual(len(restored), runtime._cursor)
        self.assertEqual([], model.calls)
        # 恢复的消息不再参与触发
        self.assertEqual({"ok": False, "skipped": "no_new_messages"},
                         runtime.on_round_end(messages=restored))

    def test_reset_to_empty_history(self):
        model = _ModelCall([])
        runtime = FileMemoryRuntime(workdir=self.workdir, home=self.home, model_call=model)
        runtime.reset_cursor([])
        self.assertEqual(0, runtime._cursor)
        self.assertEqual([], model.calls)


class CursorCountTests(unittest.TestCase):
    """长度游标与新消息计数（仅 user/assistant）。"""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.workdir = self.home / "work"
        self.workdir.mkdir()
        self.runtime = FileMemoryRuntime(workdir=self.workdir, home=self.home)

    def test_fresh_cursor_counts_user_and_assistant_only(self):
        messages = [
            {"role": "user", "content": "你好"},
            {"role": "assistant", "content": "你好！"},
            {"role": "tool", "content": "工具输出"},
        ]
        self.assertEqual(2, self.runtime.count_new_messages(messages))

    def test_cursor_at_tail_counts_zero(self):
        messages = [
            {"role": "user", "content": "你好"},
            {"role": "assistant", "content": "你好！"},
        ]
        self.runtime.reset_cursor(messages)
        self.assertEqual(0, self.runtime.count_new_messages(messages))

    def test_tool_messages_after_cursor_are_not_counted(self):
        messages = [{"role": "user", "content": "你好"}]
        self.runtime.reset_cursor(messages)
        messages.append({"role": "tool", "content": "工具输出"})
        self.assertEqual(0, self.runtime.count_new_messages(messages))

    def test_new_user_message_after_cursor_is_counted(self):
        messages = [{"role": "user", "content": "你好"}]
        self.runtime.reset_cursor(messages)
        messages.append({"role": "assistant", "content": "回复"})
        messages.append({"role": "user", "content": "再来一轮"})
        self.assertEqual(2, self.runtime.count_new_messages(messages))


class PerAgentSlotTests(unittest.TestCase):
    """per-agent 槽位：游标/并发/排除集按 agent 隔离，lead 行为不变。"""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.workdir = self.home / "work"
        self.workdir.mkdir()

    def test_cursors_isolated_per_agent(self):
        runtime = FileMemoryRuntime(workdir=self.workdir, home=self.home)
        messages = [
            {"role": "user", "content": "任务消息"},
            {"role": "assistant", "content": "回复"},
        ]
        runtime.reset_cursor(messages, agent="writer_agent")
        # writer_agent 游标到尾部；lead 游标不受影响、仍按全量计数
        self.assertEqual(2, runtime._slot("writer_agent")["cursor"])
        self.assertEqual(0, runtime._cursor)
        self.assertEqual(0, runtime.count_new_messages(messages, agent="writer_agent"))
        self.assertEqual(2, runtime.count_new_messages(messages, agent="lead"))

    def test_extraction_advances_only_own_slot(self):
        # lead 触发推进 lead 槽位；teammate 槽位独立不受影响
        runtime = FileMemoryRuntime(
            workdir=self.workdir, home=self.home,
            model_call=_ModelCall([json.dumps({"memories": []})]),
        )
        messages = [{"role": "user", "content": "写章纲"}]
        runtime.on_round_end(messages=messages)
        runtime.wait_pending(timeout=5)
        self.assertEqual(1, runtime._cursor)
        self.assertEqual(0, runtime._slot("plan_agent")["cursor"])

    def test_teammate_requires_user_direct_to_trigger(self):
        runtime = FileMemoryRuntime(
            workdir=self.workdir, home=self.home,
            model_call=_ModelCall([json.dumps({"memories": []})]),
        )
        # 只有 lead 任务消息：teammate 不触发提取
        task_only = [{"role": "user", "content": "请写下一章"}]
        result = runtime.on_round_end(messages=task_only, agent="writer_agent")
        self.assertEqual({"ok": False, "skipped": "no_user_input"}, result)
        runtime.wait_pending(timeout=5)
        self.assertEqual(0, len(runtime._model_call.calls))
        self.assertEqual(0, runtime._slot("writer_agent")["cursor"])

    def test_teammate_triggers_on_user_direct_message(self):
        runtime = FileMemoryRuntime(
            workdir=self.workdir, home=self.home,
            model_call=_ModelCall([json.dumps({"memories": []})]),
        )
        with_user = [
            {"role": "user", "content": "任务"},
            {"role": "user", "content": "<user_direct_message>\n以后不要用第三人称\n</user_direct_message>"},
        ]
        result = runtime.on_round_end(messages=with_user, agent="writer_agent")
        self.assertTrue(result["ok"])
        runtime.wait_pending(timeout=5)
        self.assertEqual(1, len(runtime._model_call.calls))
        self.assertEqual(len(with_user), runtime._slot("writer_agent")["cursor"])

    def test_lead_still_triggers_without_user_direct(self):
        # lead 槽位行为不变：游标后新消息即触发（无需 user_direct）
        runtime = FileMemoryRuntime(
            workdir=self.workdir, home=self.home,
            model_call=_ModelCall([json.dumps({"memories": []})]),
        )
        messages = [{"role": "user", "content": "普通任务"}]
        result = runtime.on_round_end(messages=messages)
        self.assertTrue(result["ok"])
        runtime.wait_pending(timeout=5)
        self.assertEqual(1, len(runtime._model_call.calls))

    def test_note_compaction_per_agent(self):
        runtime = FileMemoryRuntime(workdir=self.workdir, home=self.home)
        runtime.note_compaction(agent="graph_agent")
        self.assertFalse(runtime._slot("lead")["compacted"])
        self.assertTrue(runtime._slot("graph_agent")["compacted"])


class RecallExclusionTests(unittest.TestCase):
    """召回排除集：已注入记忆不重复选择；会话切换清空。"""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.workdir = self.home / "work"
        self.workdir.mkdir()
        self.runtime = FileMemoryRuntime(workdir=self.workdir, home=self.home)
        _write_memory_file(
            self.runtime.memory_dir, "style.md",
            name="文风", description="用户偏好", mtype="user", body="偏好内容",
        )
        _write_memory_file(
            self.runtime.memory_dir, "goal.md",
            name="目标", description="项目目标", mtype="project", body="目标内容",
        )

    def _recall_model(self):
        return _ModelCall([json.dumps({"selected_memories": ["style.md"]})])

    def test_second_recall_excludes_injected_file(self):
        model = _ModelCall([
            json.dumps({"selected_memories": ["style.md"]}),
            json.dumps({"selected_memories": ["style.md"]}),
        ])
        runtime = FileMemoryRuntime(workdir=self.workdir, home=self.home, model_call=model)
        first = runtime.prepare_turn("文风", agent="writer_agent")
        self.assertEqual(["style.md"], first["used_contexts"])
        # 排除集记录已注入；模型若仍返回 style.md，选择层过滤掉
        second = runtime.prepare_turn("文风", agent="writer_agent")
        self.assertEqual([], second["used_contexts"])
        # 第二次调用明确告知模型排除集
        prompt_text = model.calls[1]["messages"][-1]["content"]
        self.assertIn("style.md", prompt_text)

    def test_exclusion_isolated_per_agent(self):
        model = _ModelCall([
            json.dumps({"selected_memories": ["style.md"]}),
            json.dumps({"selected_memories": ["style.md"]}),
        ])
        runtime = FileMemoryRuntime(workdir=self.workdir, home=self.home, model_call=model)
        runtime.prepare_turn("文风", agent="writer_agent")
        # plan_agent 排除集独立：仍可注入
        other = runtime.prepare_turn("文风", agent="plan_agent")
        self.assertEqual(["style.md"], other["used_contexts"])

    def test_reset_cursor_clears_exclusion_set(self):
        model = _ModelCall([
            json.dumps({"selected_memories": ["style.md"]}),
            json.dumps({"selected_memories": ["style.md"]}),
        ])
        runtime = FileMemoryRuntime(workdir=self.workdir, home=self.home, model_call=model)
        runtime.prepare_turn("文风", agent="writer_agent")
        runtime.reset_cursor([], agent="writer_agent")
        again = runtime.prepare_turn("文风", agent="writer_agent")
        self.assertEqual(["style.md"], again["used_contexts"])


class ExtractionInstructionRuleTests(unittest.TestCase):
    """提取指令：<novel_memory> 记忆块不提取。"""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.workdir = self.home / "work"
        self.workdir.mkdir()

    def test_instruction_excludes_novel_memory_blocks(self):
        runtime = FileMemoryRuntime(
            workdir=self.workdir, home=self.home,
            model_call=_ModelCall([json.dumps({"memories": []})]),
        )
        transcript = [
            {"role": "user", "content": "偏好消息"},
            {"role": "user", "content": "<user_direct_message>\n纠正\n</user_direct_message>"},
        ]
        runtime.on_round_end(messages=transcript, agent="writer_agent")
        runtime.wait_pending(timeout=5)
        instruction = runtime._model_call.calls[0]["messages"][-1]["content"]
        self.assertIn("<novel_memory>", instruction)
        self.assertIn("不要", instruction)


if __name__ == "__main__":
    unittest.main()
