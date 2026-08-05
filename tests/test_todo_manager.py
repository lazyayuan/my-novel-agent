"""TodoManager per-agent isolation tests.

Tests verify that each agent's todos are independent:
- Agent A's TodoWrite doesn't overwrite Agent B's todos
- render()/has_open_items() only sees the specified agent's items
"""
import ast
import unittest
from pathlib import Path


def _load_todo_manager_class():
    root = Path(__file__).resolve().parents[1]
    source = (root / "src" / "my_novel_agent" / "s_full.py").read_text(encoding="utf-8")
    module = ast.parse(source, filename="s_full.py")
    for node in module.body:
        if isinstance(node, ast.ClassDef) and node.name == "TodoManager":
            fragment = ast.Module(body=[node], type_ignores=[])
            code = compile(fragment, filename="s_full.py", mode="exec")
            namespace = {}
            exec(code, namespace)
            return namespace["TodoManager"]
    raise RuntimeError("TodoManager not found")


def _make_todo(content="task", status="pending", activeForm="working"):
    return {"content": content, "status": status, "activeForm": activeForm}


TodoManager = _load_todo_manager_class()


class TodoManagerUpdateTests(unittest.TestCase):
    def test_update_returns_rendered_string(self):
        tm = TodoManager()
        result = tm.update([_make_todo("A", "in_progress")], agent_name="agent-1")
        self.assertIn("A", result)

    def test_update_rejects_empty_content(self):
        tm = TodoManager()
        with self.assertRaises(ValueError):
            tm.update([_make_todo(content="", status="in_progress")], agent_name="agent-1")

    def test_update_rejects_invalid_status(self):
        tm = TodoManager()
        with self.assertRaises(ValueError):
            tm.update([_make_todo(status="bogus")], agent_name="agent-1")

    def test_update_rejects_missing_activeForm(self):
        tm = TodoManager()
        with self.assertRaises(ValueError):
            tm.update([_make_todo(activeForm="")], agent_name="agent-1")

    def test_update_rejects_multiple_in_progress(self):
        tm = TodoManager()
        with self.assertRaises(ValueError):
            tm.update([
                _make_todo("A", "in_progress"),
                _make_todo("B", "in_progress"),
            ], agent_name="agent-1")

    def test_update_rejects_more_than_20_items(self):
        tm = TodoManager()
        with self.assertRaises(ValueError):
            tm.update([_make_todo(f"t{i}") for i in range(21)], agent_name="agent-1")


class TodoManagerIsolationTests(unittest.TestCase):
    """Core: different agents see independent todo lists."""

    def test_agents_dont_overwrite_each_other(self):
        tm = TodoManager()
        tm.update([_make_todo("lead task", "in_progress")], agent_name="lead")
        tm.update([_make_todo("writer task", "in_progress")], agent_name="writer_agent")

        lead_items = tm._items.get("lead", [])
        writer_items = tm._items.get("writer_agent", [])
        self.assertEqual(len(lead_items), 1)
        self.assertEqual(lead_items[0]["content"], "lead task")
        self.assertEqual(len(writer_items), 1)
        self.assertEqual(writer_items[0]["content"], "writer task")

    def test_render_scoped_to_agent(self):
        tm = TodoManager()
        tm.update([_make_todo("lead task", "in_progress")], agent_name="lead")
        tm.update([_make_todo("writer task", "pending")], agent_name="writer_agent")

        lead_render = tm.render(agent_name="lead")
        writer_render = tm.render(agent_name="writer_agent")
        self.assertIn("lead task", lead_render)
        self.assertNotIn("writer task", lead_render)
        self.assertIn("writer task", writer_render)
        self.assertNotIn("lead task", writer_render)

    def test_has_open_items_scoped_to_agent(self):
        tm = TodoManager()
        tm.update([_make_todo("A", "completed")], agent_name="agent-1")
        tm.update([_make_todo("B", "in_progress")], agent_name="agent-2")

        self.assertFalse(tm.has_open_items(agent_name="agent-1"))
        self.assertTrue(tm.has_open_items(agent_name="agent-2"))

    def test_unknown_agent_returns_no_todos(self):
        tm = TodoManager()
        tm.update([_make_todo("A", "in_progress")], agent_name="agent-1")
        self.assertEqual(tm.render(agent_name="nobody"), "No todos.")
        self.assertFalse(tm.has_open_items(agent_name="nobody"))

    def test_update_replaces_same_agent_items(self):
        tm = TodoManager()
        tm.update([_make_todo("old", "in_progress")], agent_name="agent-1")
        tm.update([_make_todo("new", "in_progress")], agent_name="agent-1")
        render = tm.render(agent_name="agent-1")
        self.assertNotIn("old", render)
        self.assertIn("new", render)

    def test_default_agent_name_works(self):
        """TOOL_HANDLERS fallback path uses default agent_name='unknown'."""
        tm = TodoManager()
        tm.update([_make_todo("fallback task", "in_progress")])
        self.assertIn("fallback task", tm.render())
        self.assertTrue(tm.has_open_items())


class TodoManagerRenderTests(unittest.TestCase):
    def test_empty_returns_no_todos(self):
        tm = TodoManager()
        self.assertEqual(tm.render(agent_name="any"), "No todos.")

    def test_completed_shows_x(self):
        tm = TodoManager()
        tm.update([_make_todo("done", "completed")], agent_name="a")
        self.assertIn("[x] done", tm.render(agent_name="a"))

    def test_in_progress_shows_arrow(self):
        tm = TodoManager()
        tm.update([_make_todo("wip", "in_progress")], agent_name="a")
        self.assertIn("[>] wip", tm.render(agent_name="a"))

    def test_pending_shows_empty(self):
        tm = TodoManager()
        tm.update([_make_todo("todo", "pending")], agent_name="a")
        self.assertIn("[ ] todo", tm.render(agent_name="a"))

    def test_completion_count(self):
        tm = TodoManager()
        tm.update([
            _make_todo("A", "completed"),
            _make_todo("B", "in_progress"),
            _make_todo("C", "pending"),
        ], agent_name="a")
        self.assertIn("1/3 completed", tm.render(agent_name="a"))


if __name__ == "__main__":
    unittest.main()
