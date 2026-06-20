"""独立 Judge 进程：读 rubric + for-judge 摘要，按 schema 打分。

判卷独立性：本进程不与答题共享任何上下文，仅接收 rubric.md + transcript.for-judge.txt。
"""

import json
import os
import re
import sys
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
