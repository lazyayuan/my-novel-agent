"""Tests for polling guard logic."""

import unittest


class PollingGuardTests(unittest.TestCase):
    """Test should_inject_polling_guard pure function."""

    def setUp(self):
        import sys
        from pathlib import Path
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from my_novel_agent.novel_agent import should_inject_polling_guard, POLLING_QUERY_TOOLS, POLLING_PROGRESSIVE_TOOLS
        self.check = should_inject_polling_guard
        self.query_tools = POLLING_QUERY_TOOLS
        self.progressive_tools = POLLING_PROGRESSIVE_TOOLS

    def test_empty_window(self):
        self.assertFalse(self.check([]))

    def test_below_threshold(self):
        self.assertFalse(self.check(["task_get", "read_inbox"]))

    def test_exactly_three_query_tools(self):
        self.assertTrue(self.check(["task_get", "read_inbox", "task_list"]))

    def test_mixed_with_progressive_resets(self):
        """Progressive tools clear the window, so they shouldn't appear in the tail."""
        # If a progressive tool was called, the window would have been cleared.
        # Simulate: after clearing, only new query tools accumulate.
        window = ["task_get", "task_get", "task_get"]
        self.assertTrue(self.check(window))

    def test_four_query_tools(self):
        self.assertTrue(self.check(["task_get", "read_inbox", "task_list", "list_teammates"]))

    def test_mixed_query_and_non_query(self):
        """A non-query, non-progressive tool (e.g. read_file) should NOT count."""
        # read_file is not in query tools, so it breaks the all-query pattern
        self.assertFalse(self.check(["task_get", "read_file", "task_get"]))

    def test_all_query_tool_types(self):
        """All declared query tools should be recognized."""
        for tool in self.query_tools:
            self.assertTrue(
                self.check([tool, tool, tool]),
                f"{tool} should be recognized as a query tool",
            )

    def test_all_progressive_tool_types(self):
        """Progressive tools should NOT be in query tools (mutual exclusion)."""
        overlap = self.query_tools & self.progressive_tools
        self.assertEqual(overlap, set(), "Query and progressive tools should not overlap")

    def test_threshold_parameter(self):
        self.assertFalse(self.check(["task_get", "task_get"], threshold=3))
        self.assertTrue(self.check(["task_get", "task_get"], threshold=2))
        self.assertTrue(self.check(["task_get"], threshold=1))

    def test_window_larger_than_threshold(self):
        """Window of 5 query tools with threshold 3 should trigger."""
        window = ["task_get", "read_inbox", "task_list", "list_teammates", "check_background"]
        self.assertTrue(self.check(window, threshold=3))
        self.assertTrue(self.check(window, threshold=5))

    def test_window_tail_mixed(self):
        """Only the last `threshold` entries matter."""
        # Last 3 are all query tools, even though earlier entries aren't
        self.assertTrue(self.check(["read_file", "write_file", "task_get", "read_inbox", "task_list"]))


if __name__ == "__main__":
    unittest.main()
