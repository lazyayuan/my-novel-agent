import tempfile
import unittest
from pathlib import Path

from novel_outlines import get_outline_brief
from novel_outlines import safe_workspace_path


class NovelOutlinesTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)

    def write(self, relative_path: str, text: str):
        path = self.root / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def test_loads_canonical_global_volume_chapter_files(self):
        self.write("planning/outlines/global.md", "# Global")
        self.write("planning/outlines/volumes/VOL-001.md", "# Volume 1")
        self.write("planning/outlines/chapters/CH-003.md", "# Chapter 3")
        self.write("planning/outlines/chapters/CH-002.md", "# Chapter 2")

        brief = get_outline_brief(self.root, "CH-003", current_volume="VOL-001", recent_chapter_count=3)

        self.assertIn("# Outline Brief: CH-003", brief)
        self.assertIn("# Global", brief)
        self.assertIn("# Volume 1", brief)
        self.assertIn("Source: canonical", brief)
        self.assertIn("# Chapter 3", brief)
        self.assertIn("### CH-002 (canonical)", brief)

    def test_does_not_use_legacy_chapter_fallback_when_canonical_missing(self):
        self.write("planning/outlines/global.md", "# Global")
        self.write("planning/chapter_2_plan.md", "# Legacy Chapter 2")

        brief = get_outline_brief(self.root, "CH-002", current_volume="VOL-001")

        self.assertIn("- Missing: planning/outlines/chapters/CH-002.md", brief)
        self.assertNotIn("# Legacy Chapter 2", brief)
        self.assertNotIn("legacy fallback", brief)

    def test_recent_chapter_context_is_bounded(self):
        self.write("planning/outlines/global.md", "# Global")
        for number in range(1, 14):
            self.write(f"planning/outlines/chapters/CH-{number:03d}.md", f"# Chapter {number}")

        brief = get_outline_brief(self.root, "CH-013", recent_chapter_count=3)

        self.assertIn("### CH-012 (canonical)", brief)
        self.assertIn("### CH-011 (canonical)", brief)
        self.assertIn("### CH-010 (canonical)", brief)
        self.assertNotIn("### CH-009 (canonical)", brief)

    def test_rejects_invalid_ids(self):
        with self.assertRaises(ValueError):
            get_outline_brief(self.root, "CH-2")
        with self.assertRaises(ValueError):
            get_outline_brief(self.root, "CH-002", current_volume="VOL-1")

    def test_rejects_workspace_path_escape(self):
        with self.assertRaises(ValueError):
            safe_workspace_path(self.root, "../outside.md")


if __name__ == "__main__":
    unittest.main()
