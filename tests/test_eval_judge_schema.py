import unittest

from my_novel_agent.eval.judge import parse_judge_output, JudgeResult, JudgeSchemaError, judge_run, parse_rubric_by_agent, _split_content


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


class TestParseRubricByAgent(unittest.TestCase):
    def test_parse_rubric_by_agent(self):
        rubric = """# 阅卷标准

## 确定性产物检查
- [A1] 生成文件

## Lead Agent（协调调度）
### 评分标准（百分制）
- 调度合理性（40分）
- 任务分配（30分）

## Plan Agent（大纲规划）
### 评分标准（百分制）
- 大纲完整性（40分）
- 逻辑连贯性（30分）

## Writer Agent（正文写作）
### 评分标准（百分制）
- 内容质量（40分）
- 角色一致性（30分）

## Graph Agent（图谱维护）
### 评分标准（百分制）
- 图谱完整性（40分）
- 冲突检测（30分）
"""
        sections = parse_rubric_by_agent(rubric)
        self.assertIn("lead", sections)
        self.assertIn("plan_agent", sections)
        self.assertIn("writer_agent", sections)
        self.assertIn("graph_agent", sections)
        self.assertIn("调度合理性", sections["lead"])
        self.assertIn("大纲完整性", sections["plan_agent"])


class TestSplitContent(unittest.TestCase):
    def test_short_content_not_split(self):
        content = "short content"
        chunks = _split_content(content, max_chars=100)
        self.assertEqual(len(chunks), 1)
        self.assertEqual(chunks[0], content)

    def test_long_content_split(self):
        content = "a" * 3000
        chunks = _split_content(content, max_chars=2000)
        self.assertEqual(len(chunks), 2)
        self.assertTrue(len(chunks[0]) <= 2000)
        self.assertTrue(len(chunks[1]) <= 2000)

    def test_split_preserves_lines(self):
        content = "line1\nline2\nline3\n"
        chunks = _split_content(content, max_chars=10)
        self.assertTrue(len(chunks) > 1)
        # 每个 chunk 都应该以换行符结尾（除了最后一个）
        for chunk in chunks[:-1]:
            self.assertTrue(chunk.endswith("\n"))


from unittest.mock import MagicMock


class TestJudgeRun(unittest.TestCase):
    def _valid_agent_output(self):
        return """---
score: 85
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

    def test_judge_run_calls_client_and_parses(self):
        fake_response = MagicMock()
        fake_response.content = [MagicMock(type="text", text=self._valid_agent_output())]
        fake_response.stop_reason = "end_turn"
        client = MagicMock()
        client.messages.create.return_value = fake_response

        rubric = """## Lead Agent（协调调度）
### 评分标准（百分制）
- 调度合理性（40分）

## Plan Agent（大纲规划）
### 评分标准（百分制）
- 大纲完整性（40分）
"""
        for_judge_by_agent = {
            "lead": "# Agent: lead\n## Overview\n- 5 requests",
            "plan_agent": "# Agent: plan_agent\n## Overview\n- 3 requests",
        }

        result = judge_run(
            rubric_text=rubric,
            for_judge_by_agent=for_judge_by_agent,
            model="test-model",
            client=client,
            max_retries=1,
        )
        self.assertEqual(result["overall"], 85)
        self.assertIn("lead", result["by_agent"])
        self.assertIn("plan_agent", result["by_agent"])
        self.assertEqual(client.messages.create.call_count, 4)  # 2 agents * 2 calls each (analyze + score)

    def test_judge_run_retries_on_schema_error(self):
        bad_response = MagicMock()
        bad_response.content = [MagicMock(type="text", text="garbage no frontmatter")]
        bad_response.stop_reason = "end_turn"
        good_response = MagicMock()
        good_response.content = [MagicMock(type="text", text=self._valid_agent_output())]
        good_response.stop_reason = "end_turn"
        client = MagicMock()
        client.messages.create.side_effect = [bad_response, good_response]

        rubric = """## Lead Agent（协调调度）
### 评分标准（百分制）
- 调度合理性（40分）
"""
        for_judge_by_agent = {
            "lead": "# Agent: lead\n## Overview\n- 5 requests",
        }

        result = judge_run(
            rubric_text=rubric,
            for_judge_by_agent=for_judge_by_agent,
            model="test-model",
            client=client,
            max_retries=2,
        )
        self.assertEqual(client.messages.create.call_count, 2)
        self.assertEqual(result["overall"], 85)

    def test_judge_run_raises_after_max_retries(self):
        bad_response = MagicMock()
        bad_response.content = [MagicMock(type="text", text="garbage")]
        bad_response.stop_reason = "end_turn"
        client = MagicMock()
        client.messages.create.return_value = bad_response

        rubric = """## Lead Agent（协调调度）
### 评分标准（百分制）
- 调度合理性（40分）
"""
        for_judge_by_agent = {
            "lead": "# Agent: lead\n## Overview\n- 5 requests",
        }

        with self.assertRaises(JudgeSchemaError):
            judge_run(
                rubric_text=rubric,
                for_judge_by_agent=for_judge_by_agent,
                model="test-model",
                client=client,
                max_retries=2,
            )
        # 1 次分析调用 + 2 次评分重试 = 3 次调用
        self.assertEqual(client.messages.create.call_count, 3)


if __name__ == "__main__":
    unittest.main()
