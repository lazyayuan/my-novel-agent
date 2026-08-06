"""tests/test_tool_input_normalization.py — _normalize_tool_input 单元测试."""
import json
import unittest

from my_novel_agent.novel_agent import _normalize_tool_input


class TestNormalizeToolInput(unittest.TestCase):
    """验证四种常见格式错误的自动修正。"""

    SCHEMA = {
        "properties": {
            "names": {"type": "array"},
            "count": {"type": "integer"},
            "tags": {"type": "array"},
        }
    }

    def test_null_optional_field_removed(self):
        result = _normalize_tool_input({"names": ["a"], "count": None}, self.SCHEMA)
        self.assertNotIn("count", result)
        self.assertEqual(result["names"], ["a"])

    def test_json_string_to_list(self):
        result = _normalize_tool_input({"names": '["a","b"]'}, self.SCHEMA)
        self.assertEqual(result["names"], ["a", "b"])

    def test_bare_string_to_list(self):
        result = _normalize_tool_input({"names": "abc"}, self.SCHEMA)
        self.assertEqual(result["names"], ["abc"])

    def test_empty_dict_to_list(self):
        result = _normalize_tool_input({"names": {}}, self.SCHEMA)
        self.assertEqual(result["names"], [])

    def test_non_array_field_unaffected(self):
        result = _normalize_tool_input({"count": 5}, self.SCHEMA)
        self.assertEqual(result["count"], 5)

    def test_correct_array_unchanged(self):
        result = _normalize_tool_input({"names": ["x", "y"]}, self.SCHEMA)
        self.assertEqual(result["names"], ["x", "y"])

    def test_json_string_object_falls_through(self):
        result = _normalize_tool_input({"names": '{"a":1}'}, self.SCHEMA)
        self.assertEqual(result["names"], ['{"a":1}'])

    def test_empty_schema_passthrough(self):
        result = _normalize_tool_input({"names": "abc"}, {})
        self.assertEqual(result["names"], "abc")

    def test_unknown_field_preserved(self):
        result = _normalize_tool_input({"unknown": "val"}, self.SCHEMA)
        self.assertEqual(result["unknown"], "val")


if __name__ == "__main__":
    unittest.main()
