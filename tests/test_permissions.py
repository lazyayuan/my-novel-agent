import unittest

from permissions import _match_prefix, _match_glob, _match_exact, _classify_and_match


class PathMatchTests(unittest.TestCase):
    def test_prefix_matches_path_segments(self):
        self.assertTrue(_match_prefix("chapters/chapter_2.md", "chapters/"))
        self.assertTrue(_match_prefix("chapters/sub/chapter_2.md", "chapters/"))
        self.assertTrue(_match_prefix("planning/finalizations/CH-002/x.json", "planning/finalizations/"))

    def test_prefix_does_not_match_partial_segment(self):
        self.assertFalse(_match_prefix("chapters_extra/x.md", "chapters/"))
        self.assertFalse(_match_prefix("planning_notes/x.md", "planning/"))

    def test_glob_matches_full_path(self):
        self.assertTrue(_match_glob("planning/outlines/volumes/VOL-001.md", "planning/outlines/volumes/*.md"))
        self.assertTrue(_match_glob("ledgers/desire/active/DES-001.md", "ledgers/desire/*/*.md"))
        self.assertTrue(_match_glob("planning/finalizations/CH-002/graph_actions.json", "planning/finalizations/*/graph_actions.json"))

    def test_glob_does_not_match_other_dirs(self):
        self.assertFalse(_match_glob("planning/outlines/global.md", "planning/outlines/volumes/*.md"))

    def test_exact_matches_only_identical(self):
        self.assertTrue(_match_exact("planning/outlines/global.md", "planning/outlines/global.md"))
        self.assertFalse(_match_exact("planning/outlines/global.md.bak", "planning/outlines/global.md"))
        self.assertFalse(_match_exact("planning/outlines/volumes/VOL-001.md", "planning/outlines/global.md"))

    def test_classify_dispatches_by_pattern_shape(self):
        self.assertTrue(_classify_and_match("chapters/x.md", "chapters/"))
        self.assertTrue(_classify_and_match("planning/outlines/volumes/VOL-001.md", "planning/outlines/volumes/*.md"))
        self.assertTrue(_classify_and_match("planning/outlines/global.md", "planning/outlines/global.md"))
        self.assertFalse(_classify_and_match("chapters_extra/x.md", "chapters/"))


if __name__ == "__main__":
    unittest.main()
