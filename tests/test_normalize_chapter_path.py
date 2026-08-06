"""tests/test_normalize_chapter_path.py — normalize_chapter_path 单元测试."""
import unittest

from my_novel_agent.novel_agent import normalize_chapter_path


class TestNormalizeChapterPath(unittest.TestCase):
    """验证章节路径规范化逻辑。"""

    # --- 应该修正的情况：顶层 chapters/ ---

    def test_top_level_chapters_ch_prefix(self):
        self.assertEqual(normalize_chapter_path("chapters/CH-012.md"), "chapters/chapter_12.md")

    def test_top_level_chapters_ch_no_zero_pad(self):
        self.assertEqual(normalize_chapter_path("chapters/CH-005.md"), "chapters/chapter_5.md")

    def test_top_level_chapters_ch_001(self):
        self.assertEqual(normalize_chapter_path("chapters/CH-001.md"), "chapters/chapter_1.md")

    def test_case_insensitive(self):
        self.assertEqual(normalize_chapter_path("chapters/ch-003.md"), "chapters/chapter_3.md")

    # --- 不应修正的情况 ---

    def test_outline_chapters_unchanged(self):
        """planning/outlines/chapters/ 下的 CH-XXX.md 是大纲格式，不应修正。"""
        self.assertEqual(
            normalize_chapter_path("planning/outlines/chapters/CH-012.md"),
            "planning/outlines/chapters/CH-012.md",
        )

    def test_non_chapters_dir_unchanged(self):
        self.assertEqual(normalize_chapter_path("planning/CH-012.md"), "planning/CH-012.md")

    def test_already_normalized_unchanged(self):
        self.assertEqual(normalize_chapter_path("chapters/chapter_12.md"), "chapters/chapter_12.md")

    def test_ch_prefix_wrong_format_unchanged(self):
        """CH-01.md (两位数) 不匹配正则，不修正。"""
        self.assertEqual(normalize_chapter_path("chapters/CH-01.md"), "chapters/CH-01.md")

    def test_ch_prefix_txt_unchanged(self):
        """CH-012.txt 不是 .md，不修正。"""
        self.assertEqual(normalize_chapter_path("chapters/CH-012.txt"), "chapters/CH-012.txt")


if __name__ == "__main__":
    unittest.main()
