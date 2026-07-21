import unittest

from my_novel_agent.story_time import calculate
from my_novel_agent.story_time import compare_story_time
from my_novel_agent.story_time import shift_story_date
from my_novel_agent.story_time import validate_timeline_order


class StoryTimeTests(unittest.TestCase):
    def test_shift_story_date_offsets_iso_date(self):
        result = shift_story_date("2003-04-01", 4, day_part="morning")

        self.assertEqual("2003-04-05", result["calendar_date"])
        self.assertEqual("morning", result["day_part"])
        self.assertEqual("2003年4月5日早上", result["display"])

    def test_compare_story_time_returns_order_and_day_diff(self):
        result = compare_story_time(
            {"calendar_date": "2003-04-01", "day_part": "morning"},
            {"calendar_date": "2003-04-05", "day_part": "evening"},
        )

        self.assertEqual("before", result["order"])
        self.assertEqual(4, result["day_diff"])
        self.assertFalse(result["same_day"])

    def test_calculate_evaluates_safe_arithmetic(self):
        self.assertEqual(2539, calculate("2000 + 450 + 89")["result"])
        self.assertEqual(2800, calculate("3500 * 0.8")["result"])

    def test_calculate_rejects_non_arithmetic_input(self):
        with self.assertRaises(ValueError):
            calculate("__import__('os').system('dir')")

    def test_validate_timeline_order_blocks_backwards_mainline_dates(self):
        result = validate_timeline_order(
            [
                {
                    "id": "TP-002-01",
                    "timeline_id": "TL-MAIN",
                    "chapter_id": "CH-002",
                    "local_order": 1,
                    "calendar_date": "2003-04-05",
                    "day_part": "morning",
                    "precision": "day_part",
                },
                {
                    "id": "TP-002-02",
                    "timeline_id": "TL-MAIN",
                    "chapter_id": "CH-002",
                    "local_order": 2,
                    "calendar_date": "2003-04-04",
                    "day_part": "night",
                    "precision": "day_part",
                },
            ],
            chapter_id="CH-002",
        )

        self.assertFalse(result["ok"])
        self.assertIn("moves backwards", result["errors"][0])


if __name__ == "__main__":
    unittest.main()
