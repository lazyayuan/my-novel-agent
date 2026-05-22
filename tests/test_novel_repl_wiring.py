import unittest
from pathlib import Path


class NovelReplWiringTests(unittest.TestCase):
    def test_repl_wires_novel_commands(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "s_full.py").read_text(encoding="utf-8")

        self.assertIn('if query.strip() == "/novel status":', source)
        self.assertIn('if query.strip() == "/novel list":', source)
        self.assertIn('if query.strip().startswith("/novel new"):', source)
        self.assertIn('if query.strip().startswith("/novel restore"):', source)


if __name__ == "__main__":
    unittest.main()
