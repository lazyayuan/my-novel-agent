import unittest

from eval_judge import parse_judge_output, JudgeResult, JudgeSchemaError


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


if __name__ == "__main__":
    unittest.main()
