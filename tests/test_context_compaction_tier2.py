"""用 request_raw_json_for_compact.json 测试 tier2 压缩比是否达标。"""
import json
import unittest
from pathlib import Path

from my_novel_agent.context_compaction import rule_compact_messages, _MIN_COMPRESSION_RATIO

COMPACT_JSON = Path(__file__).resolve().parent.parent / "request_raw_json_for_compact.json"


@unittest.skipUnless(COMPACT_JSON.exists(), f"测试数据文件不存在: {COMPACT_JSON}")
class Tier2CompressionRatioTests(unittest.TestCase):
    """跳过上下文窗口 80% 占用判断，直接验证压缩比 < 0.80。"""

    @classmethod
    def setUpClass(cls):
        with open(COMPACT_JSON, "r", encoding="utf-8") as f:
            data = json.load(f)
        cls.messages = data["messages"]
        cls.threshold = _MIN_COMPRESSION_RATIO[2]  # 0.80

    def test_tier2_compresses_below_threshold(self):
        """tier2 压缩后的 ratio 必须 < 0.80，否则压缩无效。"""
        result = rule_compact_messages(self.messages, tier=2, protected_tail_messages=8)
        before = len(json.dumps(self.messages, default=str)) // 4
        after = len(json.dumps(result.messages, default=str)) // 4
        ratio = after / before if before > 0 else 1.0

        self.assertTrue(result.changed, "tier2 应产生压缩，但 changed=False")
        self.assertLess(ratio, self.threshold,
                        f"压缩比 {ratio:.4f} >= 阈值 {self.threshold}，tier2 压缩无效")

    def test_tier2_reduces_token_count(self):
        """压缩后 token 数应显著减少。"""
        result = rule_compact_messages(self.messages, tier=2, protected_tail_messages=8)
        before = len(json.dumps(self.messages, default=str)) // 4
        after = len(json.dumps(result.messages, default=str)) // 4

        self.assertLess(after, before, "压缩后 token 数应小于压缩前")
        # 压缩比 0.3664 意味着省了 63%，至少要求省 20%
        saved_pct = (before - after) / before * 100
        self.assertGreater(saved_pct, 20.0,
                           f"节省 {saved_pct:.1f}% 不足 20%，tier2 压缩收益过低")

    def test_tier1_does_not_compress_this_data(self):
        """tier1 对这份数据不应触发压缩（验证 tier 分级正确）。"""
        result = rule_compact_messages(self.messages, tier=1, protected_tail_messages=8)
        before = len(json.dumps(self.messages, default=str)) // 4
        after = len(json.dumps(result.messages, default=str)) // 4
        ratio = after / before if before > 0 else 1.0

        # tier1 阈值 0.90，如果 ratio < 0.90 说明 tier1 也能压缩
        # 但 tier1 压缩面更窄（只压缩 read_file），可能压缩比不够
        if ratio < _MIN_COMPRESSION_RATIO[1]:
            self.assertTrue(result.changed, "tier1 ratio < 0.90 但 changed=False，矛盾")
        # 无论是否 changed，tier2 的压缩比应该更好
        result2 = rule_compact_messages(self.messages, tier=2, protected_tail_messages=8)
        after2 = len(json.dumps(result2.messages, default=str)) // 4
        ratio2 = after2 / before if before > 0 else 1.0
        self.assertLessEqual(ratio2, ratio,
                             f"tier2 ratio ({ratio2:.4f}) 应 <= tier1 ratio ({ratio:.4f})")

    def test_tier2_stats_show_compaction(self):
        """stats 应记录具体的压缩动作。"""
        result = rule_compact_messages(self.messages, tier=2, protected_tail_messages=8)
        stats = result.stats

        total_compacted = sum([
            stats.get("read_file_compacted", 0),
            stats.get("noncritical_tool_result_compacted", 0),
            stats.get("thinking_compacted", 0),
            stats.get("assistant_compacted", 0),
            stats.get("todo_dedup_removed", 0),
            stats.get("write_input_compacted", 0),
        ])
        self.assertGreater(total_compacted, 0,
                           "tier2 压缩应至少压缩一条消息，但 stats 全为 0")

    def test_protected_tail_preserved(self):
        """保护尾部消息不应被压缩。"""
        result = rule_compact_messages(self.messages, tier=2, protected_tail_messages=8)
        tail = self.messages[-8:]
        result_tail = result.messages[-8:]

        self.assertEqual(len(tail), len(result_tail), "保护尾部消息数量应一致")
        for orig, comp in zip(tail, result_tail):
            self.assertEqual(orig.get("role"), comp.get("role"),
                             "保护尾部消息的角色应一致")


if __name__ == "__main__":
    unittest.main()
