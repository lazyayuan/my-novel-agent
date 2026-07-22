import tempfile
import unittest
from pathlib import Path

from my_novel_agent.novel_outlines import get_outline_brief
from my_novel_agent.novel_outlines import safe_workspace_path


class NovelOutlinesTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)

    def write(self, relative_path: str, text: str):
        path = self.root / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def test_loads_global_recent_volumes_and_chapters(self):
        self.write("planning/outlines/global.md", "# Global")
        self.write("planning/outlines/volumes/VOL-001.md", "# Volume 1")
        self.write("planning/outlines/volumes/VOL-002.md", "# Volume 2")
        self.write("planning/outlines/chapters/CH-001.md", "# Chapter 1")
        self.write("planning/outlines/chapters/CH-002.md", "# Chapter 2")
        self.write("planning/outlines/chapters/CH-003.md", "# Chapter 3")

        brief = get_outline_brief(self.root, recent_chapter_count=2, recent_volume_count=1)

        self.assertIn("# Outline Brief", brief)
        self.assertIn("# Global", brief)
        self.assertIn("# Volume 2", brief)
        self.assertNotIn("# Volume 1", brief)
        self.assertIn("# Chapter 3", brief)
        self.assertIn("# Chapter 2", brief)
        self.assertNotIn("# Chapter 1", brief)

    def test_does_not_use_legacy_chapter_fallback_when_canonical_missing(self):
        self.write("planning/outlines/global.md", "# Global")
        self.write("planning/chapter_2_plan.md", "# Legacy Chapter 2")

        brief = get_outline_brief(self.root, recent_chapter_count=5)

        self.assertNotIn("# Legacy Chapter 2", brief)

    def test_recent_chapter_context_is_bounded(self):
        self.write("planning/outlines/global.md", "# Global")
        for number in range(1, 14):
            self.write(f"planning/outlines/chapters/CH-{number:03d}.md", f"# Chapter {number}")

        brief = get_outline_brief(self.root, recent_chapter_count=3)

        self.assertIn("### CH-013", brief)
        self.assertIn("### CH-012", brief)
        self.assertIn("### CH-011", brief)
        self.assertNotIn("### CH-010", brief)

    def test_recent_volume_context_is_bounded(self):
        self.write("planning/outlines/global.md", "# Global")
        for number in range(1, 6):
            self.write(f"planning/outlines/volumes/VOL-{number:03d}.md", f"# Volume {number}")

        brief = get_outline_brief(self.root, recent_volume_count=2)

        self.assertIn("### VOL-005", brief)
        self.assertIn("### VOL-004", brief)
        self.assertNotIn("### VOL-003", brief)

    def test_rejects_negative_counts(self):
        with self.assertRaises(ValueError):
            get_outline_brief(self.root, recent_chapter_count=-1)
        with self.assertRaises(ValueError):
            get_outline_brief(self.root, recent_volume_count=-1)

    def test_rejects_workspace_path_escape(self):
        with self.assertRaises(ValueError):
            safe_workspace_path(self.root, "../outside.md")


if __name__ == "__main__":
    unittest.main()
