"""确定性评分器：产物检查 / 执行指标 / 基线对比。负分制 100 分。"""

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

    def _deduct(self, check_key: str, passed: bool, amount: int, reason: str):
        self.checks[check_key] = passed
        if not passed:
            self.score = max(0, self.score - amount)
            self.deductions.append({"check": check_key, "amount": amount, "reason": reason})


class ArtifactScorer:
    """检查本次 run 的产物文件（H1~H4，H5 由执行指标侧检测原始 Cypher）。"""

    def __init__(self, chapter_id: str, thresholds: Dict[str, int] = None):
        self.chapter_id = chapter_id
        self.thresholds = thresholds or {}

    def _chapter_path(self, base: Path) -> Path:
        num = self.chapter_id.replace("CH-", "")
        return base / "chapters" / f"chapter_{int(num)}.md"

    def _planning_chapter_path(self, base: Path, ch_id: str) -> Path:
        return base / "planning" / "chapters" / f"{ch_id}.md"

    def _check_chapter_exists_nonempty(self, base: Path) -> bool:
        path = self._chapter_path(base)
        if not path.exists():
            return False
        return bool(path.read_text(encoding="utf-8").strip())

    def _check_references(self, base: Path) -> List[str]:
        """返回章节正文里引用但不存在的 CH-### 列表。"""
        path = self._chapter_path(base)
        if not path.exists():
            return []
        content = path.read_text(encoding="utf-8")
        referenced = set(_CH_ID_PATTERN.findall(content))
        referenced.discard(self.chapter_id)
        missing = []
        for ch_id in referenced:
            if not self._planning_chapter_path(base, ch_id).exists():
                missing.append(ch_id)
        return missing

    def _check_ledgers(self, base: Path) -> bool:
        ledger_root = base / "ledgers"
        if not ledger_root.exists():
            return False
        valid_types = {"desire", "cost", "info_gap"}
        valid_states = {"active", "locked", "archived"}
        found = False
        for t in valid_types:
            for s in valid_states:
                d = ledger_root / t / s
                if d.exists():
                    if any(d.iterdir()):
                        found = True
                    else:
                        return False  # 路径存在但空目录视为不规范
        return found

    def _check_finalization(self, base: Path) -> bool:
        fin_dir = base / "planning" / "finalizations"
        required = ["finalization.json", "ledger_actions.json", "card_actions.json", "graph_actions.json"]
        return all((fin_dir / name).exists() for name in required)

    def score(self, base: Path) -> ArtifactReport:
        report = ArtifactReport()
        t = self.thresholds

        # H1: 章节文件存在且非空
        h1_ok = self._check_chapter_exists_nonempty(base)
        report._deduct("H1", h1_ok, t.get("missing_chapter", 100), "章节文件缺失或为空")

        # H2: 引用校验
        missing_refs = self._check_references(base) if h1_ok else []
        per_ref = t.get("invalid_ref", 5)
        ref_cap = t.get("invalid_ref_cap", 30)
        h2_ok = len(missing_refs) == 0
        report.checks["H2"] = h2_ok
        if not h2_ok:
            total = min(len(missing_refs) * per_ref, ref_cap)
            report.score = max(0, report.score - total)
            report.deductions.append({"check": "H2", "amount": total, "reason": f"引用不存在: {missing_refs}"})

        # H3: 三账本落盘
        h3_ok = self._check_ledgers(base)
        report._deduct("H3", h3_ok, t.get("bad_ledger_path", 10), "三账本未按规范路径落盘")

        # H4: 终稿闸门
        h4_ok = self._check_finalization(base)
        report._deduct("H4", h4_ok, t.get("missing_finalization", 20), "终稿闸门文件缺失")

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
