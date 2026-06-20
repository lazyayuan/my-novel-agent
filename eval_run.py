# eval_run.py
"""评测执行引擎编排：隔离 → 跑 s_full.py → 收 trace → 确定性评分 → Judge → 归档。"""

import json
import os
import subprocess
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

DEFAULT_THRESHOLDS = {
    "missing_chapter": 100,
    "invalid_ref": 5,
    "invalid_ref_cap": 30,
    "bad_ledger_path": 10,
    "missing_finalization": 20,
    "token_overage": 10,
    "duration_overage": 10,
    "raw_cypher": 10,
    "missing_step": 10,
}

PASS_THRESHOLD = 80


def compose_score(artifact_score: int, efficiency_score: int, baseline_score: int, judge_overall: int) -> Dict[str, Any]:
    deterministic_avg = (artifact_score + efficiency_score + baseline_score) / 3
    judge_scaled = (judge_overall / 5) * 100
    trial_score = round(0.5 * deterministic_avg + 0.5 * judge_scaled)
    return {
        "result": "pass" if trial_score >= PASS_THRESHOLD else "fail",
        "trial_score": trial_score,
        "deterministic": {
            "artifact": artifact_score,
            "efficiency": efficiency_score,
            "baseline_delta": baseline_score,
        },
        "judge": {
            "overall": judge_overall,
        },
    }


@dataclass
class RunArtifact:
    run_dir: Path
    case_id: str
    meta: Dict[str, Any] = field(default_factory=dict)

    def ensure_dirs(self):
        self.run_dir.mkdir(parents=True, exist_ok=True)
        (self.run_dir / "artifacts").mkdir(parents=True, exist_ok=True)

    def write_meta(self, workflow_rev: str, started_at: str, ended_at: str):
        self.meta = {
            "case_id": self.case_id,
            "workflow_rev": workflow_rev,
            "started_at": started_at,
            "ended_at": ended_at,
        }
        (self.run_dir / "meta.json").write_text(
            json.dumps(self.meta, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def write_score(self, score: Dict[str, Any]):
        (self.run_dir / "score.yaml").write_text(_to_yaml(score), encoding="utf-8")

    def write_review(self, review_text: str):
        (self.run_dir / "review.md").write_text(review_text, encoding="utf-8")

    def write_transcript(self, transcript_jsonl: str, for_judge_text: str):
        (self.run_dir / "transcript.jsonl").write_text(transcript_jsonl, encoding="utf-8")
        (self.run_dir / "transcript.for-judge.txt").write_text(for_judge_text, encoding="utf-8")


def _to_yaml(data: Dict[str, Any], indent: int = 0) -> str:
    """极简 YAML 序列化（避免引入 PyYAML 依赖）。"""
    lines = []
    pad = "  " * indent
    for k, v in data.items():
        if isinstance(v, dict):
            lines.append(f"{pad}{k}:")
            lines.append(_to_yaml(v, indent + 1))
        elif isinstance(v, list):
            lines.append(f"{pad}{k}:")
            for item in v:
                lines.append(f"{pad}  - {item}")
        else:
            lines.append(f"{pad}{k}: {v}")
    return "\n".join(lines) + "\n"
