"""独立 Judge 进程：读 rubric + for-judge 摘要，按 schema 打分。

判卷独立性：本进程不与答题共享任何上下文，仅接收 rubric.md + transcript.for-judge.txt。
"""

import json
import os
import re
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional


_REQUIRED_DIMENSIONS = {"[workflow]", "[eval]", "[capability]"}
_VALID_RESULTS = {"pass", "fail"}
_SCORE_MIN = 0
_SCORE_MAX = 5


class JudgeSchemaError(Exception):
    pass


@dataclass
class JudgeResult:
    result: str
    process_quality: int
    overall: int
    reason: str
    evidence: List[str] = field(default_factory=list)
    improvements: List[str] = field(default_factory=list)

    def to_score_dict(self) -> Dict[str, Any]:
        return {
            "result": self.result,
            "process_quality": self.process_quality,
            "overall": self.overall,
        }


_FRONTMATTER_PATTERN = re.compile(r"^---\n(.*?)\n---\n(.*)$", re.DOTALL)


def _parse_frontmatter(text: str) -> Dict[str, str]:
    m = _FRONTMATTER_PATTERN.match(text)
    if not m:
        raise JudgeSchemaError("missing frontmatter")
    fm = {}
    for line in m.group(1).splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            fm[k.strip()] = v.strip()
    return fm


def _parse_section(body: str, header: str) -> str:
    pattern = re.compile(rf"## {re.escape(header)}\n(.*?)(?=## |\Z)", re.DOTALL)
    m = pattern.search(body)
    return m.group(1).strip() if m else ""


def _parse_list(section: str) -> List[str]:
    items = []
    for line in section.splitlines():
        line = line.strip()
        if line.startswith("- "):
            items.append(line[2:].strip())
    return items


def parse_judge_output(text: str) -> JudgeResult:
    fm = _parse_frontmatter(text)
    m = _FRONTMATTER_PATTERN.match(text)
    body = m.group(2)

    result = fm.get("result", "")
    if result not in _VALID_RESULTS:
        raise JudgeSchemaError(f"invalid result: {result!r}, must be pass|fail")

    try:
        pq = int(fm.get("process_quality", ""))
        ov = int(fm.get("overall", ""))
    except ValueError:
        raise JudgeSchemaError("process_quality/overall must be integers")
    if not (_SCORE_MIN <= pq <= _SCORE_MAX):
        raise JudgeSchemaError(f"process_quality out of range: {pq}")
    if not (_SCORE_MIN <= ov <= _SCORE_MAX):
        raise JudgeSchemaError(f"overall out of range: {ov}")

    reason = _parse_section(body, "reason")
    evidence = _parse_list(_parse_section(body, "evidence"))
    improvements = _parse_list(_parse_section(body, "improvements"))

    if not evidence:
        raise JudgeSchemaError("evidence must not be empty")
    for ev in evidence:
        if "transcript" not in ev.lower():
            raise JudgeSchemaError(f"evidence must reference transcript: {ev!r}")

    found_dims = set()
    for imp in improvements:
        for dim in _REQUIRED_DIMENSIONS:
            if imp.startswith(dim):
                found_dims.add(dim)
    if found_dims != _REQUIRED_DIMENSIONS:
        missing = _REQUIRED_DIMENSIONS - found_dims
        raise JudgeSchemaError(f"improvements missing dimensions: {missing}")

    return JudgeResult(
        result=result,
        process_quality=pq,
        overall=ov,
        reason=reason,
        evidence=evidence,
        improvements=improvements,
    )


_JUDGE_SYSTEM_PROMPT = """你是独立的阅卷官，对一次 Agent 写章执行进行判分。你与答题过程完全独立，只依据给你看的 trace 摘要判断。

判分规则：
1. 只评估「过程质量」三个子项，不打分正文质量（正文质量由人工另行查看）：
   - 推理合理性：lead 是否合理调度 plan→writer→graph，有无跳步
   - 步骤最优性：是否走了不必要的弯路（重复查图、冗余工具调用）
   - 上下文利用率：是否利用了已有图谱/账本，而非从零编造
2. process_quality 与 overall 均为 0~5 整数，overall = process_quality。
3. result 为 pass 或 fail：过程质量明显不合格（如严重跳步、未查图就编造、违反不变量）判 fail，否则 pass。
4. 每条 evidence 必须引用 transcript 原文行号或片段（含 "transcript" 字样），禁止"整体表现不错"这类空泛评语。
5. improvements 必须恰好三条，分别以 [workflow]、[eval]、[capability] 开头：
   - [workflow] 工作流本身（rules/skills/agents）该补什么
   - [eval] 这道题本身（rubric/task/env）有什么问题
   - [capability] Agent 暴露的通用能力短板
6. 硬性通过项（产物检查）由确定性评分器判，你无需重复判，只在 evidence 里引用过程证据。

严格按以下格式输出，不要加额外说明：

---
result: <pass|fail>
process_quality: <0-5>
overall: <0-5>
---

## reason
<一句话总结>

## evidence
- [过程-<子项>] transcript <引用>
- ...

## improvements
- [workflow] <建议>
- [eval] <建议>
- [capability] <建议>
"""


def _build_user_prompt(rubric_text: str, for_judge_text: str) -> str:
    return f"# 阅卷标准\n\n{rubric_text}\n\n# 执行轨迹摘要\n\n{for_judge_text}\n\n请按规则判分。"


def judge_run(rubric_text: str, for_judge_text: str, model: str, client, max_retries: int = 3) -> JudgeResult:
    """调用 LLM 判卷，schema 不合规时重试，耗尽 max_retries 抛 JudgeSchemaError。"""
    user_prompt = _build_user_prompt(rubric_text, for_judge_text)
    last_error = None
    for attempt in range(max_retries):
        try:
            response = client.messages.create(
                model=model,
                max_tokens=2048,
                system=_JUDGE_SYSTEM_PROMPT,
                messages=[{"role": "user", "content": user_prompt}],
            )
            text = ""
            for block in response.content:
                if getattr(block, "type", None) == "text":
                    text += getattr(block, "text", "")
            return parse_judge_output(text)
        except JudgeSchemaError as e:
            last_error = e
            if attempt < max_retries - 1:
                time.sleep(1)
            continue
    raise last_error if last_error else JudgeSchemaError("judge failed without error")
