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
        return base / "planning" / "chapters" / f"{self.chapter_id}.md"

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
class EfficiencyReport:
    score: int = 100
    deductions: List[Dict[str, Any]] = field(default_factory=list)
    checks: Dict[str, bool] = field(default_factory=dict)
    metrics: Dict[str, Any] = field(default_factory=dict)

    def _deduct(self, check_key: str, passed: bool, amount: int, reason: str):
        self.checks[check_key] = passed
        if not passed:
            self.score = max(0, self.score - amount)
            self.deductions.append({"check": check_key, "amount": amount, "reason": reason})


class EfficiencyScorer:
    """执行指标评分 + H5（原始 Cypher 直写检测）。"""

    def __init__(self, baseline_metrics: Dict[str, Any], thresholds: Dict[str, int] = None):
        self.baseline = baseline_metrics
        self.thresholds = thresholds or {}

    def _check_token_overage(self, metrics: Dict[str, Any], report: EfficiencyReport):
        base_tokens = self.baseline.get("total_tokens", 0)
        if base_tokens <= 0:
            return
        actual = metrics.get("total_tokens", 0)
        if actual > base_tokens * 1.5:
            report._deduct("efficiency_token", False, self.thresholds.get("token_overage", 10),
                           f"token {actual} 超基线 {base_tokens} 的 50%")

    def _check_duration_overage(self, metrics: Dict[str, Any], report: EfficiencyReport):
        base_dur = self.baseline.get("total_duration_ms", 0)
        if base_dur <= 0:
            return
        actual = metrics.get("total_duration_ms", 0)
        if actual > base_dur * 1.5:
            report._deduct("efficiency_duration", False, self.thresholds.get("duration_overage", 10),
                           f"耗时 {actual}ms 超基线 {base_dur}ms 的 50%")

    def _check_raw_cypher(self, session, report: EfficiencyReport):
        """H5: 非 graph_agent 调用 graph_read_cypher 视为原始 Cypher 直写违规。"""
        violated = False
        for req in session.requests:
            if req.agent == "graph_agent":
                continue
            for msg in req.messages:
                content = msg.get("content")
                if not isinstance(content, list):
                    continue
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "tool_use" and block.get("name") == "graph_read_cypher":
                        violated = True
        report._deduct("H5", not violated, self.thresholds.get("raw_cypher", 10), "非 graph_agent 直写 Cypher")

    def score(self, session) -> EfficiencyReport:
        report = EfficiencyReport()
        metrics = aggregate_metrics(session)
        report.metrics = metrics
        self._check_token_overage(metrics, report)
        self._check_duration_overage(metrics, report)
        self._check_raw_cypher(session, report)
        return report


@dataclass
class BaselineReport:
    score: int = 100
    deductions: List[Dict[str, Any]] = field(default_factory=list)
    checks: Dict[str, bool] = field(default_factory=dict)

    def _deduct(self, check_key: str, passed: bool, amount: int, reason: str):
        self.checks[check_key] = passed
        if not passed:
            self.score = max(0, self.score - amount)
            self.deductions.append({"check": check_key, "amount": amount, "reason": reason})


class BaselineScorer:
    """基线对比：关键步骤缺失检查（MVP 不做 LCS 步骤对齐）。"""

    def __init__(self, baseline_metrics: Dict[str, Any], required_tool_steps: List[str], thresholds: Dict[str, int] = None):
        self.baseline = baseline_metrics
        self.required_tool_steps = required_tool_steps
        self.thresholds = thresholds or {}

    def _collect_tool_names(self, session) -> set:
        names = set()
        for req in session.requests:
            for msg in req.messages:
                content = msg.get("content")
                if not isinstance(content, list):
                    continue
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "tool_use":
                        names.add(block.get("name"))
        return names

    def score(self, session) -> BaselineReport:
        report = BaselineReport()
        called = self._collect_tool_names(session)
        per_missing = self.thresholds.get("missing_step", 10)
        for step in self.required_tool_steps:
            present = step in called
            report._deduct(f"baseline_{step}", present, per_missing, f"关键步骤 {step} 缺失")
        return report
