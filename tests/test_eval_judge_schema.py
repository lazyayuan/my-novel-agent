import unittest

from eval_judge import parse_judge_output, JudgeResult, JudgeSchemaError, judge_run


class TestJudgeSchema(unittest.TestCase):
    def _valid(self):
        return """---
result: pass
process_quality: 4
overall: 4
---

## reason
考生按规范完整跑完写章闭环。

## evidence
- [过程-上下文利用] transcript L12: graph_read 查询 CH-010 角色状态后再生成本章
- [过程-步骤最优] transcript L18-L22: 连续 3 次 peek_inbox 轮询

## improvements
- [workflow] Turn 8 未主动校验时间线一致性
- [eval] rubric 过程质量项未细分
- [capability] 多步推理时丢失 ledger 约束
"""

    def test_parse_valid_output(self):
        result = parse_judge_output(self._valid())
        self.assertIsInstance(result, JudgeResult)
        self.assertEqual(result.result, "pass")
        self.assertEqual(result.process_quality, 4)
        self.assertEqual(result.overall, 4)
        self.assertEqual(len(result.evidence), 2)
        self.assertEqual(len(result.improvements), 3)

    def test_reject_missing_improvement_dimension(self):
        bad = """---
result: pass
process_quality: 4
overall: 4
---

## reason
ok

## evidence
- [过程-推理] L1

## improvements
- [workflow] ok
- [eval] ok
"""
        # 缺 [capability] 维度
        with self.assertRaises(JudgeSchemaError):
            parse_judge_output(bad)

    def test_reject_empty_evidence(self):
        bad = """---
result: pass
process_quality: 4
overall: 4
---

## reason
ok

## evidence

## improvements
- [workflow] ok
- [eval] ok
- [capability] ok
"""
        with self.assertRaises(JudgeSchemaError):
            parse_judge_output(bad)

    def test_reject_invalid_result_value(self):
        bad = """---
result: maybe
process_quality: 4
overall: 4
---

## reason
ok

## evidence
- [过程-推理] L1

## improvements
- [workflow] ok
- [eval] ok
- [capability] ok
"""
        with self.assertRaises(JudgeSchemaError):
            parse_judge_output(bad)

    def test_reject_score_out_of_range(self):
        bad = """---
result: pass
process_quality: 6
overall: 6
---

## reason
ok

## evidence
- [过程-推理] L1

## improvements
- [workflow] ok
- [eval] ok
- [capability] ok
"""
        with self.assertRaises(JudgeSchemaError):
            parse_judge_output(bad)

    def test_evidence_must_reference_transcript(self):
        bad = """---
result: pass
process_quality: 4
overall: 4
---

## reason
ok

## evidence
- 考生整体表现不错

## improvements
- [workflow] ok
- [eval] ok
- [capability] ok
"""
        with self.assertRaises(JudgeSchemaError):
            parse_judge_output(bad)


from unittest.mock import MagicMock


class TestJudgeRun(unittest.TestCase):
    def test_judge_run_calls_client_and_parses(self):
        fake_response = MagicMock()
        fake_response.content = [MagicMock(type="text", text=self._valid_output())]
        fake_response.stop_reason = "end_turn"
        client = MagicMock()
        client.messages.create.return_value = fake_response

        result = judge_run(
            rubric_text="## 硬性通过项\n...",
            for_judge_text="## Request 1 [lead]\n[tool_call] send_message(...)",
            model="test-model",
            client=client,
            max_retries=1,
        )
        self.assertEqual(result.result, "pass")
        self.assertEqual(result.process_quality, 4)
        client.messages.create.assert_called_once()

    def test_judge_run_retries_on_schema_error(self):
        bad_response = MagicMock()
        bad_response.content = [MagicMock(type="text", text="garbage no frontmatter")]
        bad_response.stop_reason = "end_turn"
        good_response = MagicMock()
        good_response.content = [MagicMock(type="text", text=self._valid_output())]
        good_response.stop_reason = "end_turn"
        client = MagicMock()
        client.messages.create.side_effect = [bad_response, good_response]

        result = judge_run(
            rubric_text="...",
            for_judge_text="...",
            model="test-model",
            client=client,
            max_retries=2,
        )
        self.assertEqual(client.messages.create.call_count, 2)
        self.assertEqual(result.result, "pass")

    def test_judge_run_raises_after_max_retries(self):
        bad_response = MagicMock()
        bad_response.content = [MagicMock(type="text", text="garbage")]
        bad_response.stop_reason = "end_turn"
        client = MagicMock()
        client.messages.create.return_value = bad_response

        with self.assertRaises(JudgeSchemaError):
            judge_run(
                rubric_text="...",
                for_judge_text="...",
                model="test-model",
                client=client,
                max_retries=2,
            )
        self.assertEqual(client.messages.create.call_count, 2)

    def _valid_output(self):
        return """---
result: pass
process_quality: 4
overall: 4
---

## reason
ok

## evidence
- [过程-推理] transcript L1

## improvements
- [workflow] ok
- [eval] ok
- [capability] ok
"""


if __name__ == "__main__":
    unittest.main()
