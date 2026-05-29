import ast
import types
import unittest
from pathlib import Path


def _load_progress_symbols():
    root = Path(__file__).resolve().parents[1]
    source = (root / "s_full.py").read_text(encoding="utf-8")
    module = ast.parse(source, filename="s_full.py")
    wanted = []
    for node in module.body:
        if isinstance(node, ast.FunctionDef) and node.name in {"_truncate_progress_text", "to_public_progress", "_format_tool_display"}:
            wanted.append(node)
        if isinstance(node, ast.ClassDef) and node.name == "ProgressReporter":
            wanted.append(node)
    fragment = ast.Module(body=wanted, type_ignores=[])
    code = compile(fragment, filename="s_full.py", mode="exec")
    namespace = {
        "time": __import__("time"),
        "hashlib": __import__("hashlib"),
        "re": __import__("re"),
        "os": __import__("os"),
        "TOOL_META": {},
    }
    exec(code, namespace)
    return namespace["ProgressReporter"], namespace["to_public_progress"]


class ProgressReporterTests(unittest.TestCase):
    def test_emit_always_prints_no_throttle(self):
        ProgressReporter, _ = _load_progress_symbols()
        lines = []
        reporter = ProgressReporter(
            min_interval_sec=20,
            max_chars=120,
            now_fn=lambda: 100.0,
            emit_fn=lines.append,
        )

        first = reporter.emit("lead", "执行中", "读取 s_full.py", "下一步分析输出")
        second = reporter.emit("lead", "执行中", "读取 s_full.py", "下一步分析输出")

        self.assertTrue(first)
        self.assertTrue(second)
        self.assertEqual(2, len(lines))

    def test_changed_message_can_emit_before_interval(self):
        ProgressReporter, _ = _load_progress_symbols()
        now = {"value": 200.0}
        lines = []
        reporter = ProgressReporter(
            min_interval_sec=20,
            max_chars=120,
            now_fn=lambda: now["value"],
            emit_fn=lines.append,
        )

        first = reporter.emit("lead", "执行中", "读取 s_full.py", "下一步分析输出")
        second = reporter.emit("lead", "执行中", "读取 s_full.py", "下一步检查测试")

        self.assertTrue(first)
        self.assertTrue(second)
        self.assertEqual(2, len(lines))

    def test_long_summary_is_truncated_for_non_error(self):
        ProgressReporter, _ = _load_progress_symbols()
        lines = []
        reporter = ProgressReporter(
            min_interval_sec=0,
            max_chars=32,
            now_fn=lambda: 1.0,
            emit_fn=lines.append,
        )

        reporter.emit("lead", "执行中", "x" * 120, "继续", force=True)

        self.assertEqual(1, len(lines))
        self.assertIn("[truncated", lines[0])

    def test_error_branch_keeps_full_error_text(self):
        ProgressReporter, _ = _load_progress_symbols()
        lines = []
        reporter = ProgressReporter(
            min_interval_sec=0,
            max_chars=24,
            now_fn=lambda: 1.0,
            emit_fn=lines.append,
        )
        error_text = "Error: " + ("boom-" * 20)

        reporter.emit(
            "writer_agent",
            "阻塞",
            "工具执行失败",
            "检查错误",
            is_error=True,
            error_text=error_text,
            force=True,
        )

        self.assertEqual(1, len(lines))
        self.assertIn(error_text, lines[0])

    def test_to_public_progress_redacts_sensitive_words(self):
        _, to_public_progress = _load_progress_symbols()

        payload = to_public_progress(
            "读取 token 和 password",
            "继续处理 api_key",
            max_chars=120,
            is_error=False,
        )

        self.assertIn("[REDACTED]", payload["summary"])
        self.assertIn("[REDACTED]", payload["next_step"])

    def test_emit_tool_start_prints_tool_name(self):
        ProgressReporter, _ = _load_progress_symbols()
        lines = []
        reporter = ProgressReporter(
            min_interval_sec=0,
            max_chars=120,
            now_fn=lambda: 1.0,
            emit_fn=lines.append,
        )

        reporter.emit_tool_start("plan_agent", "TodoWrite")

        self.assertEqual(1, len(lines))
        self.assertEqual("[plan_agent] TodoWrite", lines[0])

    def test_emit_tool_start_different_agents(self):
        ProgressReporter, _ = _load_progress_symbols()
        lines = []
        reporter = ProgressReporter(
            min_interval_sec=0,
            max_chars=120,
            now_fn=lambda: 1.0,
            emit_fn=lines.append,
        )

        reporter.emit_tool_start("lead", "update_ledgers")
        reporter.emit_tool_start("writer_agent", "write_chapter")

        self.assertEqual(2, len(lines))
        self.assertEqual("[lead] update_ledgers", lines[0])
        self.assertEqual("[writer_agent] write_chapter", lines[1])


class RenderTodoProgressTests(unittest.TestCase):
    """Test _render_todo_progress function loaded from s_full.py."""

    @staticmethod
    def _load():
        root = Path(__file__).resolve().parents[1]
        source = (root / "s_full.py").read_text(encoding="utf-8")
        module = ast.parse(source, filename="s_full.py")
        for node in module.body:
            if isinstance(node, ast.FunctionDef) and node.name == "_render_todo_progress":
                fragment = ast.Module(body=[node], type_ignores=[])
                code = compile(fragment, filename="s_full.py", mode="exec")
                namespace = {}
                exec(code, namespace)
                return namespace["_render_todo_progress"]
        raise RuntimeError("_render_todo_progress not found")

    def test_empty_output_returns_placeholder(self):
        fn = self._load()
        self.assertEqual(fn(""), "（空列表）")
        self.assertEqual(fn(None), "（空列表）")

    def test_returns_full_list_with_indentation(self):
        fn = self._load()
        output = "[x] 任务一\n[>] 任务二\n[ ] 任务三"
        result = fn(output)
        self.assertIn("  [x] 任务一", result)
        self.assertIn("  [>] 任务二", result)
        self.assertIn("  [ ] 任务三", result)

    def test_each_line_indented(self):
        fn = self._load()
        output = "[x] A\n[ ] B"
        result = fn(output)
        for line in result.splitlines():
            if line.strip():
                self.assertTrue(line.startswith("  "))

    def test_returns_compact_summary(self):
        fn = self._load()
        output = "[x] 任务一\n[>] 任务二\n[ ] 任务三"
        result = fn(output)
        # Full list format: shows all items indented
        self.assertIn("[x] 任务一", result)
        self.assertIn("[>] 任务二", result)
        self.assertIn("[ ] 任务三", result)


class ToolProgressSnapshotTests(unittest.TestCase):
    """Test _tool_progress_snapshot function loaded from s_full.py."""

    @staticmethod
    def _load():
        root = Path(__file__).resolve().parents[1]
        source = (root / "s_full.py").read_text(encoding="utf-8")
        module = ast.parse(source, filename="s_full.py")
        funcs = []
        for node in module.body:
            if isinstance(node, ast.FunctionDef) and node.name in {"_render_todo_progress", "_tool_progress_snapshot"}:
                funcs.append(node)
        fragment = ast.Module(body=funcs, type_ignores=[])
        code = compile(fragment, filename="s_full.py", mode="exec")
        namespace = {}
        exec(code, namespace)
        return namespace["_tool_progress_snapshot"]

    def test_todo_write_returns_full_list_as_next_step(self):
        fn = self._load()
        output = "[x] 任务一\n[>] 任务二\n[ ] 任务三"
        summary, next_step, is_error, detail = fn("TodoWrite", output, "ok")
        self.assertEqual(summary, "更新待办")
        self.assertFalse(is_error)
        self.assertIn("[x] 任务一", next_step)
        self.assertIn("[>] 任务二", next_step)
        self.assertIn("[ ] 任务三", next_step)

    def test_error_status_returns_error_tuple(self):
        fn = self._load()
        summary, next_step, is_error, detail = fn("update_ledgers", "Error: timeout", "error")
        self.assertIn("执行失败", summary)
        self.assertTrue(is_error)
        self.assertIn("timeout", detail)

    def test_blocked_status_returns_blocked_tuple(self):
        fn = self._load()
        summary, next_step, is_error, detail = fn("bash", "Blocked by hook", "blocked")
        self.assertIn("已阻止", summary)
        self.assertTrue(is_error)

    def test_normal_success_with_output(self):
        fn = self._load()
        summary, next_step, is_error, detail = fn("read_file", "file content here", "ok")
        self.assertIn("已完成", summary)
        self.assertFalse(is_error)
        self.assertIn("file content here", next_step)


if __name__ == "__main__":
    unittest.main()
