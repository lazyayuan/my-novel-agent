"""确定性评分器：产物检查 / 执行指标对比基线。负分制 100 分。"""

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List

from eval_trace import aggregate_metrics


_CH_ID_PATTERN = re.compile(r"CH-\d{3}")
_LEDGER_ID_PATTERN = re.compile(r"(DES|COST|INFO)-\d{3}")


@dataclass
class ArtifactReport:
    score: int = 100
    deductions: List[Dict[str, Any]] = field(default_factory=list)
    checks: Dict[str, bool] = field(default_factory=dict)
    complete: bool = False


class ArtifactScorer:
    """产物检查：大纲/正文/actions 三类存在且非空。单阈值扣分。"""

    def __init__(self, chapter_id: str, thresholds: Dict[str, int] = None):
        self.chapter_id = chapter_id
        self.thresholds = thresholds or {}

    def _chapter_path(self, base: Path) -> Path:
        num = self.chapter_id.replace("CH-", "")
        return base / "chapters" / f"chapter_{int(num)}.md"

    def _outline_path(self, base: Path) -> Path:
        return base / "planning" / "outlines" / "chapters" / f"{self.chapter_id}.md"

    def _exists_nonempty(self, path: Path) -> bool:
        return path.exists() and bool(path.read_text(encoding="utf-8").strip())

    def _check_actions(self, base: Path) -> bool:
        fin_dir = base / "planning" / "finalizations"
        names = ["ledger_actions.json", "card_actions.json", "graph_actions.json"]
        if not all((fin_dir / n).exists() for n in names):
            return False
        for n in names:
            raw = (fin_dir / n).read_text(encoding="utf-8").strip()
            if not raw:
                continue
            try:
                parsed = json.loads(raw)
            except json.JSONDecodeError:
                return False
            if parsed != []:
                return True
        return False

    def score(self, base: Path) -> ArtifactReport:
        report = ArtifactReport()
        per = self.thresholds.get("missing_artifact", 33)
        outline_ok = self._exists_nonempty(self._outline_path(base))
        chapter_ok = self._exists_nonempty(self._chapter_path(base))
        actions_ok = self._check_actions(base)
        report.checks = {"outline": outline_ok, "chapter": chapter_ok, "actions": actions_ok}
        for key, ok, label in [
            ("outline", outline_ok, "大纲缺失或为空"),
            ("chapter", chapter_ok, "正文缺失或为空"),
            ("actions", actions_ok, "actions 文件缺失或全为空数组"),
        ]:
            if not ok:
                report.score = max(0, report.score - per)
                report.deductions.append({"check": key, "amount": per, "reason": label})
        report.complete = outline_ok and chapter_ok and actions_ok
        return report


@dataclass
class MetricDeltaReport:
    score: int = 100
    skipped: bool = False
    skip_reason: str = ""
    session: Dict[str, Any] = field(default_factory=dict)
    checks: Dict[str, Any] = field(default_factory=dict)
    dryrun_check: Dict[str, Any] = field(default_factory=dict)
    by_agent: Dict[str, Any] = field(default_factory=dict)
    deductions: List[Dict[str, Any]] = field(default_factory=list)


# A 区配置：阈值 key → (指标字段, 模式 'ratio'|'diff'|'diff_drop', 阈值默认)
_A_ZONE_METRICS = [
    ("token_overage", "total_output_tokens", "ratio", 1.5),
    ("duration_overage", "total_duration_s", "ratio", 1.5),
    ("toolcall_overage", "tool_call_count", "ratio", 1.5),
    ("errorrate_overage", "tool_error_rate", "diff", 0.2),
    ("cachehit_overage", "cache_hit_rate", "diff_drop", 0.15),
    ("graphquery_overage", "graph_query_count", "ratio", 1.5),
]


class MetricDeltaScorer:
    """执行指标对比基线：A 区 six 项分 agent 逐项比 + B 区 dryrun 绝对判定。

    skip 两种语义：
      artifact_incomplete → 彻底不算不记不扣
      no_baseline        → 算并记 by_agent，但不扣分
    """

    def __init__(self, baseline_metrics: Dict[str, Any], thresholds: Dict[str, int] = None):
        self.baseline = baseline_metrics or {}
        self.thresholds = thresholds or {}

    def _has_baseline(self) -> bool:
        return bool(self.baseline)

    def score(self, session, artifact_complete: bool) -> MetricDeltaReport:
        report = MetricDeltaReport()
        # 1. 产物不完整 → 彻底跳过
        if not artifact_complete:
            report.skipped = True
            report.skip_reason = "artifact_incomplete"
            return report
        metrics = aggregate_metrics(session)
        report.session = metrics.get("session", {})
        report.by_agent = metrics.get("by_agent", {})
        # 2. 无基线 → 算并记，不扣分
        if not self._has_baseline():
            report.skipped = True
            report.skip_reason = "no_baseline"
            return report
        # 3. A 区
        base_by_agent = self.baseline.get("by_agent", {})
        for agent, actual in report.by_agent.items():
            base_agent = base_by_agent.get(agent, {})
            for thr_key, field_name, mode, _default in _A_ZONE_METRICS:
                check_key = f"{agent}.{field_name}"
                base_val = base_agent.get(field_name, 0)
                actual_val = actual.get(field_name, 0)
                deduct_amount = self.thresholds.get(thr_key, 10)
                # 基线 agent 不存在 → 跳过
                if agent not in base_by_agent:
                    report.checks[check_key] = {"actual": actual_val, "base": base_val, "passed": True, "deduct": 0, "reason": "baseline_missing_agent"}
                    continue
                # ratio 模式 base=0 → 无法算比值，跳过
                if mode == "ratio" and base_val in (0, None, 0.0):
                    report.checks[check_key] = {"actual": actual_val, "base": base_val, "passed": True, "deduct": 0, "reason": "baseline_zero"}
                    continue
                if mode == "ratio":
                    ratio = round(actual_val / base_val, 4)
                    violated = ratio > 1.5
                    entry = {"actual": actual_val, "base": base_val, "ratio": ratio, "passed": not violated, "deduct": deduct_amount if violated else 0}
                elif mode == "diff":
                    diff = round(actual_val - base_val, 4)
                    violated = diff > 0.2
                    entry = {"actual": actual_val, "base": base_val, "diff": diff, "passed": not violated, "deduct": deduct_amount if violated else 0}
                else:  # diff_drop
                    diff = round(base_val - actual_val, 4)
                    violated = diff > 0.15
                    entry = {"actual": actual_val, "base": base_val, "diff": -diff, "passed": not violated, "deduct": deduct_amount if violated else 0}
                report.checks[check_key] = entry
                if violated:
                    report.score = max(0, report.score - deduct_amount)
                    report.deductions.append({"check": check_key, "amount": deduct_amount, "reason": f"{field_name} 超/退基线"})
        # 4. B 区 dryrun
        graph_agent_metrics = report.by_agent.get("graph_agent", {})
        dryrun_count = graph_agent_metrics.get("graph_dryrun_count", 0)
        dryrun_amount = self.thresholds.get("dryrun_missing", 10)
        called = dryrun_count > 0
        passed = called
        deduct = 0 if called else dryrun_amount
        report.dryrun_check = {"called": called, "count": dryrun_count, "passed": passed, "deduct": deduct}
        if not called:
            report.score = max(0, report.score - dryrun_amount)
            report.deductions.append({"check": "graph_dryrun_missing", "amount": dryrun_amount, "reason": "未调用 dryrun_graph_actions 试落盘"})
        return report
