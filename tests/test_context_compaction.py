import unittest


class _ToolUseBlock:
    def __init__(self, block_id: str, name: str, tool_input: dict):
        self.type = "tool_use"
        self.id = block_id
        self.name = name
        self.input = tool_input


class ContextCompactionTests(unittest.TestCase):
    def test_extract_summary_text_discards_analysis(self):
        from my_novel_agent.context_compaction import extract_summary_text

        raw = "<analysis>private</analysis>\n<summary>保留这段</summary>"

        self.assertEqual("保留这段", extract_summary_text(raw))

    def test_decide_compaction_uses_projected_ratio_thresholds(self):
        from my_novel_agent.context_compaction import decide_compaction_from_estimate

        self.assertEqual(
            0,
            decide_compaction_from_estimate(
                {"input_estimate": 1000, "used_ratio": None, "projected_ratio": None},
                context_window=None,
            ).tier,
        )
        self.assertEqual(
            1,
            decide_compaction_from_estimate(
                {"input_estimate": 1000, "used_ratio": 0.60, "projected_ratio": 0.65},
                context_window=200000,
            ).tier,
        )
        self.assertEqual(
            2,
            decide_compaction_from_estimate(
                {"input_estimate": 1000, "used_ratio": 0.75, "projected_ratio": 0.85},
                context_window=200000,
            ).tier,
        )
        # tier3: used_ratio >= safe_ratio (0.90 for 200k window)
        self.assertEqual(
            3,
            decide_compaction_from_estimate(
                {"input_estimate": 1000, "used_ratio": 0.91, "projected_ratio": 0.95},
                context_window=200000,
            ).tier,
        )

    def test_tier1_tier2_use_input_ratio_not_projected(self):
        """Tier 1/2 只看输入占比，不因输出预留提前触发。"""
        from my_novel_agent.context_compaction import decide_compaction_from_estimate

        # 输入占比 0.55（不到 0.60），即使 projected_ratio=0.70 也不触发 Tier 1
        self.assertEqual(
            0,
            decide_compaction_from_estimate(
                {"input_estimate": 1000, "used_ratio": 0.55, "projected_ratio": 0.70},
                context_window=200000,
            ).tier,
        )
        # 输入占比 0.70（到 Tier 1），projected 未到 Tier 3，结果为 Tier 1
        self.assertEqual(
            1,
            decide_compaction_from_estimate(
                {"input_estimate": 1000, "used_ratio": 0.70, "projected_ratio": 0.85},
                context_window=200000,
            ).tier,
        )

    def test_read_file_result_is_replaced_with_reread_placeholder(self):
        from my_novel_agent.context_compaction import rule_compact_messages

        messages = [
            {"role": "user", "content": "请读取章节"},
            {"role": "assistant", "content": [_ToolUseBlock("tool-1", "read_file", {"path": "chapters/chapter_2.md"})]},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "tool-1", "content": "A" * 200}]},
            {"role": "user", "content": "继续"},
        ]

        result = rule_compact_messages(
            messages,
            tier=1,
            protected_tail_messages=1,
            protected_tail_input_tokens=0,
        )

        self.assertTrue(result.changed)
        self.assertEqual(
            "[read_file compacted: path=chapters/chapter_2.md, chars=200; reread if exact text is needed]",
            result.messages[2]["content"][0]["content"],
        )

    def test_story_source_results_use_parameter_placeholders(self):
        from my_novel_agent.context_compaction import rule_compact_messages

        # 使用真实大小的数据（角色卡/账本摘要通常几百字符）
        char_data = "林沐辰，男，28岁，退役特种兵，性格沉稳，擅长近身格斗和野外生存，内心深处隐藏着对失去战友的愧疚。" * 3
        ledger_data = "DES-001: 主角希望找到失散的妹妹。状态: active。关联章节: CH-001, CH-002。COST-001: 主角在山洞中受伤。" * 3
        card_data = "苏婉晴，女，25岁，记者，外表柔弱但内心坚强，拥有敏锐的观察力和不屈的正义感。" * 3
        messages = [
            {"role": "user", "content": "准备故事状态"},
            {"role": "assistant", "content": [_ToolUseBlock("tool-1", "get_character_cards", {"character_ids": ["CH-001"]})]},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "tool-1", "content": char_data}]},
            {"role": "assistant", "content": [_ToolUseBlock("tool-2", "get_ledger_brief", {"current_chapter": "CH-002", "include_locked": True})]},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "tool-2", "content": ledger_data}]},
            {"role": "assistant", "content": [_ToolUseBlock("tool-3", "get_character_cards", {"character_ids": ["char_lin_muchen", "char_su_wanqing"]})]},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "tool-3", "content": card_data}]},
            {"role": "user", "content": "继续当前工作"},
        ]

        result = rule_compact_messages(
            messages,
            tier=1,
            protected_tail_messages=1,
            protected_tail_input_tokens=0,
        )

        self.assertEqual(
            "[character_cards compacted: character_ids=CH-001; rerun get_character_cards if needed]",
            result.messages[2]["content"][0]["content"],
        )
        self.assertEqual(
            "[ledger_brief compacted: current_chapter=CH-002, ledger_types=all, include_locked=true; rerun get_ledger_brief if needed]",
            result.messages[4]["content"][0]["content"],
        )
        self.assertEqual(
            "[character_cards compacted: character_ids=char_lin_muchen,char_su_wanqing; rerun get_character_cards if needed]",
            result.messages[6]["content"][0]["content"],
        )

    def test_compression_ratio_check_rejects_insufficient_savings(self):
        """数据太小时，placeholder 反而更长，压缩比检查应拒绝。"""
        from my_novel_agent.context_compaction import rule_compact_messages

        messages = [
            {"role": "user", "content": "准备"},
            {"role": "assistant", "content": [_ToolUseBlock("tool-1", "get_character_cards", {"character_ids": ["CH-001"]})]},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "tool-1", "content": "短数据"}]},
            {"role": "user", "content": "继续"},
        ]
        result = rule_compact_messages(messages, tier=1, protected_tail_messages=1, protected_tail_input_tokens=0)
        # "短数据" 只有 3 个中文字符，placeholder 远比它长，压缩比检查应拒绝
        self.assertFalse(result.changed)

    def test_graph_evidence_and_coordination_results_are_preserved(self):
        from my_novel_agent.context_compaction import rule_compact_messages

        messages = [
            {"role": "user", "content": "查图并更新进度"},
            {"role": "assistant", "content": [_ToolUseBlock("tool-1", "send_message", {"to": "graph_agent", "content": "谁知道真相？", "blocking": True})]},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "tool-1", "content": "graph-confirmed: ..."}]},
            {"role": "assistant", "content": [_ToolUseBlock("tool-2", "TodoWrite", {"items": [{"content": "补图谱"}]})]},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "tool-2", "content": "todo updated"}]},
            {"role": "assistant", "content": [_ToolUseBlock("tool-3", "ask_user", {"question": "你想让谁先出场？"})]},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "tool-3", "content": "{\"answer\": \"林暮晨\"}"}]},
            {"role": "user", "content": "继续"},
        ]

        result = rule_compact_messages(
            messages,
            tier=2,
            protected_tail_messages=1,
            protected_tail_input_tokens=0,
        )

        self.assertEqual("graph-confirmed: ...", result.messages[2]["content"][0]["content"])
        self.assertEqual("todo updated", result.messages[4]["content"][0]["content"])
        self.assertEqual("{\"answer\": \"林暮晨\"}", result.messages[6]["content"][0]["content"])

    def test_user_messages_are_preserved_and_old_assistant_text_is_truncated(self):
        from my_novel_agent.context_compaction import rule_compact_messages

        assistant_text = "旧说明" * 40
        messages = [
            {"role": "user", "content": "这是用户原始要求，不能改写。"},
            {"role": "assistant", "content": assistant_text},
            {"role": "user", "content": "继续"},
        ]

        result = rule_compact_messages(
            messages,
            tier=2,
            protected_tail_messages=1,
            protected_tail_input_tokens=0,
        )

        self.assertEqual("这是用户原始要求，不能改写。", result.messages[0]["content"])
        self.assertEqual(
            assistant_text[:50] + f"... [truncated; original_chars={len(assistant_text)}]",
            result.messages[1]["content"],
        )

    def test_protected_tail_keeps_tool_use_and_tool_result_together(self):
        from my_novel_agent.context_compaction import rule_compact_messages

        messages = [
            {"role": "user", "content": "开始"},
            {"role": "assistant", "content": [_ToolUseBlock("tool-1", "read_file", {"path": "chapters/chapter_2.md"})]},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "tool-1", "content": "A" * 200}]},
        ]

        result = rule_compact_messages(
            messages,
            tier=1,
            protected_tail_messages=1,
            protected_tail_input_tokens=0,
        )

        self.assertFalse(result.changed)
        self.assertEqual(2, result.stats["protected_messages"])
        self.assertEqual("A" * 200, result.messages[2]["content"][0]["content"])


if __name__ == "__main__":
    unittest.main()
