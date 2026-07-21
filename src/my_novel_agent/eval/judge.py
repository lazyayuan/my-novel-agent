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


# Agent 名称标准化映射
_AGENT_NAME_MAP = {
    "lead": "lead",
    "lead_agent": "lead",
    "plan": "plan_agent",
    "plan_agent": "plan_agent",
    "writer": "writer_agent",
    "writer_agent": "writer_agent",
    "graph": "graph_agent",
    "graph_agent": "graph_agent",
}

# Agent 执行顺序
_AGENT_ORDER = ["lead", "plan_agent", "writer_agent", "graph_agent"]


def parse_rubric_by_agent(rubric_text: str) -> Dict[str, str]:
    """从 rubric.md 提取每个 agent 的 section。"""
    sections: Dict[str, str] = {}
    current_agent = None
    current_lines: List[str] = []

    for line in rubric_text.splitlines():
        # 检测 agent section 标题
        if line.startswith("## "):
            # 保存上一个 agent 的内容
            if current_agent and current_lines:
                sections[current_agent] = "\n".join(current_lines).strip()
            current_lines = []

            # 判断是否是 agent section
            title = line[3:].strip().lower()
            if "lead" in title:
                current_agent = "lead"
            elif "plan" in title:
                current_agent = "plan_agent"
            elif "writer" in title:
                current_agent = "writer_agent"
            elif "graph" in title:
                current_agent = "graph_agent"
            else:
                current_agent = None
        elif current_agent:
            current_lines.append(line)

    # 保存最后一个 agent 的内容
    if current_agent and current_lines:
        sections[current_agent] = "\n".join(current_lines).strip()

    return sections


def _build_agent_user_prompt(agent_name: str, agent_rubric: str, agent_transcript: str, chunk_info: str = "") -> str:
    """构建单个 agent 的 prompt。"""
    chunk_label = f" - {chunk_info}" if chunk_info else ""
    return f"""# 阅卷标准

## {agent_name}（{_AGENT_DISPLAY_NAMES.get(agent_name, agent_name)}）
{agent_rubric}

# 执行轨迹摘要（{agent_name}{chunk_label}）

{agent_transcript}

请分析这部分执行轨迹，关注{_AGENT_FOCUS.get(agent_name, '执行质量')}。"""


def _build_agent_score_prompt(agent_name: str, agent_rubric: str) -> str:
    """构建要求 agent 评分的 prompt。"""
    return f"""这是 {agent_name} 的最后一部分执行轨迹。

请综合分析所有部分，给出 {agent_name} 的评分（百分制，0-100）。

评分标准：
{agent_rubric}

请严格按以下格式输出：

---
score: <0-100>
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


def _build_overall_user_prompt(agent_scores: Dict[str, int]) -> str:
    """构建整体评分的 prompt。"""
    scores_summary = "\n".join(f"- {name}: {score}分" for name, score in agent_scores.items())
    return f"""# 整体评估

## 评分标准（百分制）
- 流程完整性（30分）：各环节是否完整执行
- 协作效率（30分）：agent 间协作是否顺畅
- 产出质量（40分）：最终产出是否符合要求

## 各 Agent 评分汇总
{scores_summary}

请综合评估整个执行流程，给出整体评分（百分制，0-100）。

请严格按以下格式输出：

---
score: <0-100>
---

## reason
<一句话总结>

## evidence
- [过程-<子项>] <引用>
- ...

## improvements
- [workflow] <建议>
- [eval] <建议>
- [capability] <建议>
"""


_AGENT_DISPLAY_NAMES = {
    "lead": "协调调度",
    "plan_agent": "大纲规划",
    "writer_agent": "正文写作",
    "graph_agent": "图谱维护",
}

_AGENT_FOCUS = {
    "lead": "调度合理性、任务分配和异常处理",
    "plan_agent": "大纲完整性、逻辑连贯性和可执行性",
    "writer_agent": "内容质量、角色一致性和情节推进",
    "graph_agent": "图谱完整性、冲突检测和规范遵循",
}


def _parse_agent_score(text: str) -> int:
    """解析单个 agent 的分数（百分制）。"""
    # 提取 frontmatter
    fm = _parse_frontmatter(text)
    score_str = fm.get("score", "")
    try:
        score = int(score_str)
    except ValueError:
        raise JudgeSchemaError(f"invalid score: {score_str!r}")
    if not (0 <= score <= 100):
        raise JudgeSchemaError(f"score out of range: {score}")
    return score


def _split_content(content: str, max_chars: int = 2000) -> List[str]:
    """将内容分块，每块不超过 max_chars 字符。"""
    if len(content) <= max_chars:
        return [content]

    chunks = []
    current_chunk = ""
    for line in content.splitlines(keepends=True):
        # 如果单行超过 max_chars，强制分割
        if len(line) > max_chars:
            if current_chunk:
                chunks.append(current_chunk)
                current_chunk = ""
            # 将长行分割成多个块
            for i in range(0, len(line), max_chars):
                chunks.append(line[i:i + max_chars])
        elif len(current_chunk) + len(line) > max_chars:
            if current_chunk:
                chunks.append(current_chunk)
            current_chunk = line
        else:
            current_chunk += line
    if current_chunk:
        chunks.append(current_chunk)

    return chunks


def judge_run(rubric_text: str, for_judge_by_agent: Dict[str, str], model: str, client, max_retries: int = 3) -> Dict[str, Any]:
    """调用 LLM 判卷，按 agent 分批发放，每个 agent 单独评分，最后取加权平均。

    返回：
        {
            "overall": int,  # 加权平均后的整体分数（百分制）
            "by_agent": {agent_name: int},  # 每个 agent 的分数
            "reason": str,  # 整体评价
            "evidence": List[str],  # 证据
            "improvements": List[str],  # 改进建议
        }
    """
    # 1. 解析 rubric，提取每个 agent 的 section
    agent_rubrics = parse_rubric_by_agent(rubric_text)

    # 2. 遍历每个 agent，分批发放
    agent_scores: Dict[str, int] = {}
    all_evidence: List[str] = []
    all_improvements: List[str] = []
    all_reasons: List[str] = []

    for agent_name in _AGENT_ORDER:
        if agent_name not in for_judge_by_agent:
            continue

        agent_transcript = for_judge_by_agent[agent_name]
        agent_rubric = agent_rubrics.get(agent_name, "")

        # 分块
        chunks = _split_content(agent_transcript, max_chars=3000)

        # 构建连续对话
        messages: List[Dict[str, str]] = []

        for i, chunk in enumerate(chunks):
            chunk_info = f"第 {i+1}/{len(chunks)} 部分" if len(chunks) > 1 else ""
            user_prompt = _build_agent_user_prompt(agent_name, agent_rubric, chunk, chunk_info)
            messages.append({"role": "user", "content": user_prompt})

            # 调用 LLM
            last_error = None
            for attempt in range(max_retries):
                try:
                    response = client.messages.create(
                        model=model,
                        max_tokens=2048,
                        system=_JUDGE_SYSTEM_PROMPT,
                        messages=messages,
                    )
                    text = ""
                    for block in response.content:
                        if getattr(block, "type", None) == "text":
                            text += getattr(block, "text", "")
                    messages.append({"role": "assistant", "content": text})
                    break
                except JudgeSchemaError as e:
                    last_error = e
                    if attempt < max_retries - 1:
                        time.sleep(1)
                    continue
            if last_error:
                raise last_error

        # 最后一个 chunk 后，要求给出评分
        score_prompt = _build_agent_score_prompt(agent_name, agent_rubric)
        messages.append({"role": "user", "content": score_prompt})

        # 调用 LLM 获取评分
        last_error = None
        for attempt in range(max_retries):
            try:
                response = client.messages.create(
                    model=model,
                    max_tokens=2048,
                    system=_JUDGE_SYSTEM_PROMPT,
                    messages=messages,
                )
                text = ""
                for block in response.content:
                    if getattr(block, "type", None) == "text":
                        text += getattr(block, "text", "")
                score = _parse_agent_score(text)
                agent_scores[agent_name] = score

                # 解析 evidence 和 improvements
                fm = _parse_frontmatter(text)
                m = _FRONTMATTER_PATTERN.match(text)
                if m:
                    body = m.group(2)
                    evidence = _parse_list(_parse_section(body, "evidence"))
                    improvements = _parse_list(_parse_section(body, "improvements"))
                    reason = _parse_section(body, "reason")
                    all_evidence.extend(evidence)
                    all_improvements.extend(improvements)
                    all_reasons.append(f"[{agent_name}] {reason}")
                break
            except JudgeSchemaError as e:
                last_error = e
                if attempt < max_retries - 1:
                    time.sleep(1)
                continue
        if last_error:
            raise last_error

    # 3. 计算加权平均
    if not agent_scores:
        raise JudgeSchemaError("no agent scores collected")

    overall_score = round(sum(agent_scores.values()) / len(agent_scores))

    return {
        "overall": overall_score,
        "by_agent": agent_scores,
        "reason": "\n".join(all_reasons),
        "evidence": all_evidence,
        "improvements": all_improvements,
    }
