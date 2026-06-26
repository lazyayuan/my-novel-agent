# Eval 评分逻辑重构：分 agent 执行指标对比基线 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把评测框架从「H1-H5 硬性项 + session 总量效率 + 关键步骤基线」重构为「单阈值产物检查 + 分 agent 执行指标逐项对比基线」，并让基线真正可用。

**Architecture:** 数据层（`eval_trace.py`）只负责从 trace 抽分 agent 执行指标；判分层（`eval_scorers.py`）含 `ArtifactScorer`（产物）与 `MetricDeltaScorer`（执行指标对比，合并旧 Efficiency+Baseline）；新增 `eval_baseline_capture.py` 从一次 pass run 抽基线 metrics；`eval_run.py` 编排合分并归档。Judge 不动。

**Tech Stack:** Python 3.9+，`unittest`，`unittest.mock`，标准库 `json`/`pathlib`/`argparse`/`subprocess`，无新依赖。

**Spec:** [docs/superpowers/specs/2026-06-23-eval-metric-delta-by-agent-design.md](../specs/2026-06-23-eval-metric-delta-by-agent-design.md)

## Global Constraints

- 沟通用中文，代码与命令用英文与 PowerShell/POSIX 对应语法。
- Python 3.9+（无 walrus 之外的 3.10+ 语法依赖，dict 保持插入有序即可）。
- 不引入新第三方依赖（无 PyYAML；YAML 读写沿用现有的极简行解析 `_to_yaml` / `_load_case` 风格）。
- 测试用 `unittest`，按模块运行：`python -m unittest tests.test_eval_trace -v` 等。
- TDD：每个任务先写失败测试，再实现，再跑通。
- 手术式修改：只动 spec 范围内的 eval 文件与测试，不改 `eval_judge.py`、不改 `s_full.py`、不改业务模块。
- `score.yaml` 由 `eval_run._to_yaml` 序列化，结构变更后旧 run 归档只读不受影响。

---

## File Structure

| 文件 | 职责 | 本计划改动 |
|:--|:--|:--|
| `eval_trace.py` | 从 trace 抽分 agent 执行指标，无扣分 | 重构 `aggregate_metrics`；修死代码；新增两计数 |
| `eval_scorers.py` | 判分：产物 + 执行指标对比 | `ArtifactScorer` 收敛；删 `EfficiencyScorer`/`BaselineScorer`；新增 `MetricDeltaScorer` |
| `eval_baseline_capture.py` | 从一次 pass run 抽基线 | 新建 |
| `eval_run.py` | 编排 + 合分 + 归档 | `compose_score`/`run_case`/`load_baseline`/`main` 适配 |
| `evals/cases/write-ch-012/meta.yaml` | 阈值定义 | 精简 |
| `tests/test_eval_trace.py` | 数据层测试 | 更新 `aggregate_metrics` 用例 + 新增分 agent 用例 |
| `tests/test_eval_scorers.py` | 判分层测试 | 重写（删旧 H1-H5/Efficiency/Baseline 用例） |
| `tests/test_eval_baseline_capture.py` | 基线采集测试 | 新建 |
| `tests/test_eval_run.py` | 编排测试 | 更新 `compose_score`/`run_case` 用例 |

> 任务间接口契约（贯穿全计划，后续任务只看自己的 Produces/Consumes）：
> - `aggregate_metrics(session) -> {"session": {..12..}, "by_agent": {agent: {..12..}}}` （Task 1）
> - `ArtifactScorer.score(base) -> ArtifactReport`，`ArtifactReport` 含 `score / deductions / checks / complete: bool`，checks 键为 `{"outline","chapter","actions"}` （Task 2）
> - `MetricDeltaScorer(baseline_metrics, thresholds).score(session, artifact_complete) -> MetricDeltaReport`，`MetricDeltaReport` 含 `score / skipped / skip_reason / checks / dryrun_check / by_agent / deductions` （Task 3）
> - `capture_baseline(run_dir, case_id, baselines_root) -> Path` 写 metrics.json （Task 4）
> - `compose_score(artifact_score, metric_score, metric_skipped, judge_overall) -> dict` （Task 5）

---

### Task 1: 数据层 `aggregate_metrics` 重构 — 分 agent 指标 + 修死代码 + 两个新计数

**Files:**
- Modify: `eval_trace.py:114-151`（`aggregate_metrics` 函数体）
- Modify: `tests/test_eval_trace.py`（`TestAggregateMetrics` 类）

**Interfaces:**
- Consumes: `TraceSession.requests[].agent`、`TraceRequest.messages`（list of `{"role","content"}`，content 为 str 或 block list）、`TraceResponse.usage`/`content_summary`/`duration_ms`
- Produces: `aggregate_metrics(session: TraceSession) -> dict`，返回：
  ```python
  {
    "session": { total_input_tokens, total_output_tokens, total_tokens,
                 total_duration_ms, request_count, tool_call_count,
                 tool_error_count, tool_error_rate, cache_read_tokens,
                 cache_hit_rate, graph_query_count, graph_dryrun_count },
    "by_agent": { "<agent>": { ...同 12 字段... } }
  }
  ```
  - `tool_error_count`：遍历每个 request 的 messages，若 content 为 list，数 `block.get("type")=="tool_result"` 且 (`block.get("is_error")` 为 True 或 `str(block.get("content","")).lstrip().startswith("Error")`) 的块数。
  - `tool_error_rate = tool_error_count / tool_call_count`（tool_call_count==0 时为 0.0）。
  - `graph_query_count`：遍历 messages 的 assistant 块，数 `block.get("type")=="tool_use"` 且 `block.get("name")=="send_message"` 且 `block.get("input",{}).get("to")=="graph_agent"` 且 `block.get("input",{}).get("blocking")` 为 truthy 的次数。
  - `graph_dryrun_count`：同遍历，数 `block.get("name")=="dryrun_graph_actions"` 的次数。
  - 分 agent：按 `request.agent` 分组累加上述字段；该字段缺失的 agent 仍出现在 by_agent 键下（值为零值字典）。

**类型一致性说明**：旧调用方 `eval_scorers.EfficiencyScorer` 在 Task 3 被替换成 `MetricDeltaScorer`，Task 1 完成后短期内 `eval_scorers.py` 的旧代码会因为 `aggregate_metrics` 返回结构改变而报错——这是预期的，Task 3 会修正。Task 1 完成后只跑 `test_eval_trace.py` 验证数据层，不跑 `test_eval_scorers.py`。

- [ ] **Step 1: 写失败测试 — 分 agent 分桶 + 新计数**

追加到 `tests/test_eval_trace.py` 的 `TestAggregateMetrics` 类：

```python
    def _req_with_messages(self, rid, agent, inp, out, dur, tool_uses, messages, cache_read=0):
        return TraceRequest(
            request_id=rid, agent=agent, model="m", system_prompt="", tools=[], messages=messages, metadata={},
            response=TraceResponse(
                request_id=rid, stop_reason="tool_use",
                usage={"input_tokens": inp, "output_tokens": out, "cache_creation_input_tokens": 0, "cache_read_input_tokens": cache_read},
                content_summary={"text_blocks": 0, "thinking_blocks": 0, "tool_use_blocks": tool_uses},
                duration_ms=dur,
            ),
        )

    def test_aggregate_returns_session_and_by_agent_layers(self):
        session = TraceSession(session_id="s", model="m")
        session.requests = [
            self._req_with_messages("r1", "lead", 100, 50, 1000, 1, [
                {"role": "assistant", "content": [{"type": "tool_use", "name": "send_message", "input": {"to": "graph_agent", "blocking": True}}]},
            ], cache_read=80),
            self._req_with_messages("r2", "graph_agent", 200, 100, 800, 2, [
                {"role": "assistant", "content": [{"type": "tool_use", "name": "dryrun_graph_actions", "input": {"actions": []}}]},
            ], cache_read=150),
        ]
        m = aggregate_metrics(session)
        # 两层都在
        self.assertIn("session", m)
        self.assertIn("by_agent", m)
        # session 层汇总
        self.assertEqual(m["session"]["total_tokens"], 450)
        self.assertEqual(m["session"]["request_count"], 2)
        self.assertEqual(m["session"]["tool_call_count"], 3)
        self.assertAlmostEqual(m["session"]["cache_hit_rate"], (80+150)/(100+200), places=4)
        self.assertEqual(m["session"]["graph_query_count"], 1)
        self.assertEqual(m["session"]["graph_dryrun_count"], 1)
        # by_agent 分桶：两个 agent 各自有键
        self.assertIn("lead", m["by_agent"])
        self.assertIn("graph_agent", m["by_agent"])
        self.assertEqual(m["by_agent"]["lead"]["graph_query_count"], 1)
        self.assertEqual(m["by_agent"]["lead"]["graph_dryrun_count"], 0)
        self.assertEqual(m["by_agent"]["graph_agent"]["graph_query_count"], 0)
        self.assertEqual(m["by_agent"]["graph_agent"]["graph_dryrun_count"], 1)
        self.assertEqual(m["by_agent"]["lead"]["total_tokens"], 150)
        self.assertEqual(m["by_agent"]["graph_agent"]["total_tokens"], 300)

    def test_aggregate_counts_real_tool_errors_and_rate(self):
        session = TraceSession(session_id="s", model="m")
        session.requests = [
            self._req_with_messages("r1", "lead", 10, 5, 100, 2, [
                {"role": "user", "content": [{"type": "tool_result", "is_error": True, "content": "boom"}]},
                {"role": "user", "content": [{"type": "tool_result", "is_error": False, "content": "ok"}]},
            ]),
        ]
        m = aggregate_metrics(session)
        self.assertEqual(m["session"]["tool_error_count"], 1)
        self.assertEqual(m["session"]["tool_call_count"], 2)
        self.assertAlmostEqual(m["session"]["tool_error_rate"], 0.5, places=4)
        self.assertEqual(m["by_agent"]["lead"]["tool_error_count"], 1)

    def test_aggregate_error_via_error_prefix_string(self):
        session = TraceSession(session_id="s", model="m")
        session.requests = [
            self._req_with_messages("r1", "lead", 10, 5, 100, 1, [
                {"role": "user", "content": [{"type": "tool_result", "content": "Error: NEO4J_PASSWORD required"}]},
            ]),
        ]
        m = aggregate_metrics(session)
        self.assertEqual(m["session"]["tool_error_count"], 1)
```

同时更新现有 `test_aggregate_sums_tokens_duration_and_tool_calls`（[test_eval_trace.py:58-88](../../tests/test_eval_trace.py#L58-L88)）：把断言从 `metrics["total_input_tokens"]` 改为 `metrics["session"]["total_input_tokens"]`，其余字段同理加 `["session"]` 前缀。`test_aggregate_handles_missing_responses` 和 `test_aggregate_counts_tool_errors` 同样加 `["session"]` 前缀。

- [ ] **Step 2: 运行测试验证失败**

Run: `python -m unittest tests.test_eval_trace.TestAggregateMetrics -v`
Expected: FAIL — `KeyError: 'session'` 或 `TypeError`（旧 `aggregate_metrics` 返回扁平 dict）。

- [ ] **Step 3: 重写 `aggregate_metrics` 实现**

替换 `eval_trace.py:114-151` 的 `aggregate_metrics` 函数体为：

```python
def _new_metric_bucket() -> Dict[str, Any]:
    return {
        "total_input_tokens": 0,
        "total_output_tokens": 0,
        "total_tokens": 0,
        "total_duration_ms": 0,
        "request_count": 0,
        "tool_call_count": 0,
        "tool_error_count": 0,
        "tool_error_rate": 0.0,
        "cache_read_tokens": 0,
        "cache_hit_rate": 0.0,
        "graph_query_count": 0,
        "graph_dryrun_count": 0,
    }


def _accumulate(bucket: Dict[str, Any], req: TraceRequest):
    bucket["request_count"] += 1
    if req.response is None:
        # 仍要数 messages 里的工具错误/计数（response 缺失但 messages 可能有）
        pass
    else:
        bucket["total_input_tokens"] += req.response.input_tokens
        bucket["total_output_tokens"] += req.response.output_tokens
        bucket["total_tokens"] += req.response.input_tokens + req.response.output_tokens
        bucket["total_duration_ms"] += req.response.duration_ms
        bucket["tool_call_count"] += req.response.tool_use_blocks
        bucket["cache_read_tokens"] += req.response.cache_read_tokens
    # 统计 messages 里的 tool_result 错误、send_message 查图、dryrun 调用
    for msg in req.messages:
        content = msg.get("content")
        if not isinstance(content, list):
            continue
        for block in content:
            if not isinstance(block, dict):
                continue
            btype = block.get("type")
            if btype == "tool_result":
                c = block.get("content", "")
                cs = json.dumps(c, ensure_ascii=False) if isinstance(c, list) else str(c)
                if block.get("is_error", False) or cs.lstrip().startswith("Error"):
                    bucket["tool_error_count"] += 1
            elif btype == "tool_use":
                name = block.get("name", "")
                inp = block.get("input", {}) or {}
                if name == "send_message" and inp.get("to") == "graph_agent" and inp.get("blocking"):
                    bucket["graph_query_count"] += 1
                elif name == "dryrun_graph_actions":
                    bucket["graph_dryrun_count"] += 1


def _finalize_bucket(bucket: Dict[str, Any]):
    if bucket["total_input_tokens"] > 0:
        bucket["cache_hit_rate"] = round(bucket["cache_read_tokens"] / bucket["total_input_tokens"], 4)
    if bucket["tool_call_count"] > 0:
        bucket["tool_error_rate"] = round(bucket["tool_error_count"] / bucket["tool_call_count"], 4)


def aggregate_metrics(session: TraceSession) -> Dict[str, Any]:
    """聚合一次 session 的执行指标，分 session 总量与 by_agent 两层。

    返回字段（每层 12 项）：
      total_input_tokens / total_output_tokens / total_tokens
      total_duration_ms / request_count / tool_call_count
      tool_error_count / tool_error_rate
      cache_read_tokens / cache_hit_rate
      graph_query_count / graph_dryrun_count
    """
    session_bucket = _new_metric_bucket()
    by_agent: Dict[str, Dict[str, Any]] = {}
    for req in session.requests:
        agent = req.agent or "_unknown"
        if agent not in by_agent:
            by_agent[agent] = _new_metric_bucket()
        _accumulate(session_bucket, req)
        _accumulate(by_agent[agent], req)
    _finalize_bucket(session_bucket)
    for b in by_agent.values():
        _finalize_bucket(b)
    return {"session": session_bucket, "by_agent": by_agent}
```

- [ ] **Step 4: 运行测试验证通过**

Run: `python -m unittest tests.test_eval_trace.TestAggregateMetrics -v`
Expected: PASS（4 个用例全过）。

- [ ] **Step 5: 提交**

```bash
git add eval_trace.py tests/test_eval_trace.py
git -c commit.gpgsign=false commit -m "refactor(eval): aggregate_metrics 返回 session+by_agent 两层指标，修 tool_error 死代码，新增 graph_query/graph_dryrun 计数"
git push
```

---

### Task 2: 产物检查 `ArtifactScorer` 收敛为单阈值三类

**Files:**
- Modify: `eval_scorers.py:15-108`（`ArtifactReport` + `ArtifactScorer`）
- Modify: `tests/test_eval_scorers.py:10-97`（`TestArtifactScorer`）

**Interfaces:**
- Consumes: `thresholds.get("missing_artifact", 33)`，`chapter_id` 形如 `"CH-012"`
- Produces: `ArtifactScorer(chapter_id, thresholds).score(base: Path) -> ArtifactReport`，`ArtifactReport` 字段：
  - `score: int`（100 起，缺一类扣 `missing_artifact`，扣到 0）
  - `deductions: list[dict]`（每条 `{check, amount, reason}`）
  - `checks: {"outline": bool, "chapter": bool, "actions": bool}`
  - `complete: bool`（三类全 True）

**说明**：本任务**只动产物检查**。同文件内的 `EfficiencyScorer`/`BaselineScorer` 暂时保留旧形态（它们在 Task 3 被删/替换）。由于 `aggregate_metrics` 已在 Task 1 改结构，Task 1 之后 `EfficiencyScorer.score()` 会因取 `metrics.get("total_tokens",0)` 失败——但本任务不调用它，`test_eval_scorers.py` 里旧 `TestEfficiencyScorer`/`TestRawCypherDetection`/`TestBaselineScorer` 会失败，**这些旧用例统一留到 Task 3 一并删除重写**。本任务只跑 `TestArtifactScorer`。

- [ ] **Step 1: 重写产物检查测试**

替换 `tests/test_eval_scorers.py:10-97`（整个 `TestArtifactScorer` 类）为：

```python
class TestArtifactScorer(unittest.TestCase):
    def _write(self, path: Path, content: str):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def _full_artifacts(self, base: Path, chapter_id="CH-011"):
        num = chapter_id.replace("CH-", "")
        self._write(base / "chapters" / f"chapter_{int(num)}.md", "# 正文\n内容")
        self._write(base / "planning" / "chapters" / f"{chapter_id}.md", f"# {chapter_id} 章纲")
        fin = base / "planning" / "finalizations"
        fin.mkdir(parents=True, exist_ok=True)
        (fin / "ledger_actions.json").write_text('[{"op":"x"}]', encoding="utf-8")
        (fin / "card_actions.json").write_text("[]", encoding="utf-8")
        (fin / "graph_actions.json").write_text("[]", encoding="utf-8")

    def test_full_pass_score_100_and_complete(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            self._full_artifacts(base)
            r = ArtifactScorer(chapter_id="CH-011").score(base)
            self.assertEqual(r.score, 100)
            self.assertTrue(r.checks["outline"])
            self.assertTrue(r.checks["chapter"])
            self.assertTrue(r.checks["actions"])
            self.assertTrue(r.complete)

    def test_missing_outline_deducts_and_not_complete(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            num = "011"
            self._write(base / "chapters" / "chapter_11.md", "正文")
            fin = base / "planning" / "finalizations"
            fin.mkdir(parents=True, exist_ok=True)
            (fin / "ledger_actions.json").write_text('[{"op":"x"}]', encoding="utf-8")
            (fin / "card_actions.json").write_text("[]", encoding="utf-8")
            (fin / "graph_actions.json").write_text("[]", encoding="utf-8")
            r = ArtifactScorer(chapter_id="CH-011").score(base)
            self.assertFalse(r.checks["outline"])
            self.assertEqual(r.score, 67)  # 100 - 33
            self.assertFalse(r.complete)

    def test_empty_chapter_deducts(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            self._write(base / "chapters" / "chapter_11.md", "   ")
            self._write(base / "planning" / "chapters" / "CH-011.md", "章纲")
            fin = base / "planning" / "finalizations"
            fin.mkdir(parents=True, exist_ok=True)
            (fin / "ledger_actions.json").write_text('[{"op":"x"}]', encoding="utf-8")
            (fin / "card_actions.json").write_text("[]", encoding="utf-8")
            (fin / "graph_actions.json").write_text("[]", encoding="utf-8")
            r = ArtifactScorer(chapter_id="CH-011").score(base)
            self.assertFalse(r.checks["chapter"])
            self.assertEqual(r.score, 67)
            self.assertFalse(r.complete)

    def test_actions_all_empty_arrays_deducts(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            self._write(base / "chapters" / "chapter_11.md", "正文")
            self._write(base / "planning" / "chapters" / "CH-011.md", "章纲")
            fin = base / "planning" / "finalizations"
            fin.mkdir(parents=True, exist_ok=True)
            for n in ("ledger_actions.json", "card_actions.json", "graph_actions.json"):
                (fin / n).write_text("[]", encoding="utf-8")
            r = ArtifactScorer(chapter_id="CH-011").score(base)
            # 三个 actions 文件都存在但全为空数组 → actions 类不通过
            self.assertFalse(r.checks["actions"])
            self.assertEqual(r.score, 67)

    def test_actions_one_nonempty_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            self._write(base / "chapters" / "chapter_11.md", "正文")
            self._write(base / "planning" / "chapters" / "CH-011.md", "章纲")
            fin = base / "planning" / "finalizations"
            fin.mkdir(parents=True, exist_ok=True)
            (fin / "ledger_actions.json").write_text("[]", encoding="utf-8")
            (fin / "card_actions.json").write_text("[]", encoding="utf-8")
            (fin / "graph_actions.json").write_text('[{"op":"upsert_node"}]', encoding="utf-8")
            r = ArtifactScorer(chapter_id="CH-011").score(base)
            self.assertTrue(r.checks["actions"])
            self.assertTrue(r.complete)

    def test_missing_one_action_file_deducts(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            self._write(base / "chapters" / "chapter_11.md", "正文")
            self._write(base / "planning" / "chapters" / "CH-011.md", "章纲")
            fin = base / "planning" / "finalizations"
            fin.mkdir(parents=True, exist_ok=True)
            (fin / "ledger_actions.json").write_text('[{"op":"x"}]', encoding="utf-8")
            (fin / "card_actions.json").write_text("[]", encoding="utf-8")
            # 不创建 graph_actions.json
            r = ArtifactScorer(chapter_id="CH-011").score(base)
            self.assertFalse(r.checks["actions"])
            self.assertEqual(r.score, 67)

    def test_all_three_missing_deducts_to_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            r = ArtifactScorer(chapter_id="CH-011").score(base)
            self.assertEqual(r.score, max(0, 100 - 33 * 3))
            self.assertFalse(r.complete)
```

- [ ] **Step 2: 运行测试验证失败**

Run: `python -m unittest tests.test_eval_scorers.TestArtifactScorer -v`
Expected: FAIL — 旧 `ArtifactScorer` 仍产 H1-H5 checks、无 `complete` 字段。

- [ ] **Step 3: 重写 `ArtifactReport` 与 `ArtifactScorer`**

替换 `eval_scorers.py:15-108`（`ArtifactReport` dataclass + 整个 `ArtifactScorer` 类）为：

```python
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
        # 至少一个非空（非空数组）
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
```

在 `eval_scorers.py` 顶部 import 区补 `import json`（若尚未导入）。

- [ ] **Step 4: 运行测试验证通过**

Run: `python -m unittest tests.test_eval_scorers.TestArtifactScorer -v`
Expected: PASS（7 个用例全过）。

- [ ] **Step 5: 提交**

```bash
git add eval_scorers.py tests/test_eval_scorers.py
git -c commit.gpgsign=false commit -m "refactor(eval): ArtifactScorer 收敛为单阈值三类产物检查，新增 complete 前置标志"
git push
```

---

### Task 3: `MetricDeltaScorer` — 执行指标对比基线（A 区 + B 区 + 两 skip 语义），删除旧 Efficiency/Baseline

**Files:**
- Modify: `eval_scorers.py:111-215`（删 `EfficiencyReport`/`EfficiencyScorer`/`BaselineReport`/`BaselineScorer`，新增 `MetricDeltaReport`/`MetricDeltaScorer`）
- Modify: `tests/test_eval_scorers.py:99-198`（删 `TestEfficiencyScorer`/`TestRawCypherDetection`/`TestBaselineScorer`，新增 `TestMetricDeltaScorer`）

**Interfaces:**
- Consumes:
  - `aggregate_metrics(session) -> {"session":{...}, "by_agent":{agent:{...}}}` (Task 1)
  - `baseline_metrics: {"session":{...}, "by_agent":{agent:{...}}}` (Task 4 写入的结构；缺失键视为该 agent/指标基线=0)
  - `thresholds`: `token_overage`/`duration_overage`/`toolcall_overage`/`errorrate_overage`/`cachehit_overage`/`graphquery_overage`/`dryrun_missing`（默认全 10）
- Produces: `MetricDeltaScorer(baseline_metrics, thresholds).score(session, artifact_complete: bool) -> MetricDeltaReport`：
  - `score: int`（100 起）
  - `skipped: bool`、`skip_reason: str`（`""` / `"artifact_incomplete"` / `"no_baseline"`）
  - `checks: dict` — A 区 by_agent 逐项，键 `"<agent>.<metric>"`，值 `{actual, base, ratio|diff, passed, deduct, reason}`
  - `dryrun_check: {"called":bool, "count":int, "passed":bool, "deduct":int}`
  - `by_agent: dict` — 执行指标快照（`aggregate_metrics` 的 by_agent 原样转存；产物不全时为 `{}`）
  - `deductions: list[dict]`

**判定逻辑**：
1. `artifact_complete==False` → `skipped=True, skip_reason="artifact_incomplete"`，score=100，checks={}，by_agent={}，dryrun_check={}，直接返回。
2. 产物完整但 `not baseline_metrics`（空 dict）→ `skipped=True, skip_reason="no_baseline"`，score=100，**算 by_agent 快照并写入**，checks={}，dryrun_check 置 `skipped` 标记（记 `called`/`count`）但不 deduct。
3. 产物完整且有基线：
   - A 区：对 by_agent 每个 agent 的六项指标与基线 `by_agent[agent]` 对应项比。基线 agent 不存在或该项基线为 0 → 该项跳过（`passed=True, deduct=0, reason="baseline_zero"`，不入 deductions）。
     - 比率类（tokens/duration/tool_call/graph_query）：`actual / base > 1.5` 才扣。
     - 差类（error_rate）：`actual - base > 0.2` 扣，记 `diff`。
     - 差类（cache_hit）：`base - actual > 0.15` 扣（比基线低超过 0.15），记 `diff`（负数表示下降）。
     - 字段名映射：`token_overage`→`total_tokens`、`duration_overage`→`total_duration_ms`、`toolcall_overage`→`tool_call_count`、`errorrate_overage`→`tool_error_rate`、`cachehit_overage`→`cache_hit_rate`、`graphquery_overage`→`graph_query_count`。
   - B 区：`graph_dryrun_count`（取 `by_agent["graph_agent"]["graph_dryrun_count"]`，graph_agent 不存在则 0）`==0` → 扣 `dryrun_missing`。调过不扣。
   - `skipped=False`。

**注意**：本任务删除 `EfficiencyScorer`/`BaselineScorer` 后，`eval_run.py` 的 `import` 与调用会在 Task 5 修正。Task 3 完成后只跑 `test_eval_scorers.py`，不跑 `test_eval_run.py`（后者会因 import 失败而失败，Task 5 修）。

- [ ] **Step 1: 写 MetricDeltaScorer 测试**

把 `tests/test_eval_scorers.py:99-198`（`TestEfficiencyScorer`/`TestRawCypherDetection`/`TestBaselineScorer` 三个类）整段替换为：

```python
from eval_scorers import MetricDeltaScorer, MetricDeltaReport


def _session_metric(requests):
    s = TraceSession(session_id="s", model="m")
    s.requests = requests
    return s


def _reqm(rid, agent, inp, out, dur, tool_uses, messages, cache_read=0):
    return TraceRequest(
        request_id=rid, agent=agent, model="m", system_prompt="", tools=[], messages=messages, metadata={},
        response=TraceResponse(
            request_id=rid, stop_reason="tool_use",
            usage={"input_tokens": inp, "output_tokens": out, "cache_creation_input_tokens": 0, "cache_read_input_tokens": cache_read},
            content_summary={"text_blocks": 0, "thinking_blocks": 0, "tool_use_blocks": tool_uses},
            duration_ms=dur,
        ),
    )


class TestMetricDeltaSkipSemantics(unittest.TestCase):
    def test_skip_when_artifact_incomplete_and_does_not_read_metrics(self):
        # 产物不完整 → 彻底不碰 by_agent 快照
        session = _session_metric([_reqm("r1", "lead", 100, 50, 1000, 1, [])])
        scorer = MetricDeltaScorer(baseline_metrics={"session": {}, "by_agent": {"lead": {"total_tokens": 50}}})
        r = scorer.score(session, artifact_complete=False)
        self.assertTrue(r.skipped)
        self.assertEqual(r.skip_reason, "artifact_incomplete")
        self.assertEqual(r.score, 100)
        self.assertEqual(r.by_agent, {})
        self.assertEqual(r.checks, {})

    def test_skip_when_no_baseline_but_records_snapshot(self):
        # 无基线 → 算并记 by_agent，但不扣分
        session = _session_metric([_reqm("r1", "lead", 100, 50, 1000, 1, [])])
        scorer = MetricDeltaScorer(baseline_metrics={})  # 空 dict 视为无基线
        r = scorer.score(session, artifact_complete=True)
        self.assertTrue(r.skipped)
        self.assertEqual(r.skip_reason, "no_baseline")
        self.assertEqual(r.score, 100)
        self.assertIn("lead", r.by_agent)  # 快照仍记录

    def test_no_skip_when_baseline_present(self):
        base = {"session": {"total_tokens": 100}, "by_agent": {"lead": {"total_tokens": 100, "total_duration_ms": 1000, "tool_call_count": 1, "tool_error_rate": 0.0, "cache_hit_rate": 0.0, "graph_query_count": 0, "graph_dryrun_count": 1}}}
        session = _session_metric([_reqm("r1", "lead", 100, 0, 1000, 1, [])])
        r = MetricDeltaScorer(baseline_metrics=base).score(session, artifact_complete=True)
        self.assertFalse(r.skipped)
        self.assertEqual(r.skip_reason, "")


class TestMetricDeltaAZone(unittest.TestCase):
    def _base_all(self, lead_dict):
        return {"session": {}, "by_agent": {"lead": lead_dict}}

    def test_token_overage_deducts(self):
        base = self._base_all({"total_tokens": 100, "total_duration_ms": 1000, "tool_call_count": 1, "tool_error_rate": 0.0, "cache_hit_rate": 0.0, "graph_query_count": 0, "graph_dryrun_count": 1})
        session = _session_metric([_reqm("r1", "lead", 150, 50, 1000, 1, [])])  # 200 token vs base 100 → 2x
        r = MetricDeltaScorer(baseline_metrics=base).score(session, artifact_complete=True)
        self.assertEqual(r.score, 90)
        self.assertFalse(r.checks["lead.total_tokens"]["passed"])

    def test_baseline_zero_metric_skipped(self):
        base = self._base_all({"total_tokens": 0, "total_duration_ms": 1000, "tool_call_count": 1, "tool_error_rate": 0.0, "cache_hit_rate": 0.0, "graph_query_count": 0, "graph_dryrun_count": 1})
        session = _session_metric([_reqm("r1", "lead", 150, 50, 1000, 1, [])])  # token base=0
        r = MetricDeltaScorer(baseline_metrics=base).score(session, artifact_complete=True)
        self.assertEqual(r.checks["lead.total_tokens"]["deduct"], 0)
        self.assertEqual(r.checks["lead.total_tokens"]["reason"], "baseline_zero")
        self.assertEqual(r.score, 100)

    def test_error_rate_overage_deducts(self):
        base = self._base_all({"total_tokens": 1000, "total_duration_ms": 1000, "tool_call_count": 2, "tool_error_rate": 0.0, "cache_hit_rate": 0.0, "graph_query_count": 0, "graph_dryrun_count": 1})
        messages = [
            {"role": "user", "content": [{"type": "tool_result", "is_error": True, "content": "x"}]},
            {"role": "user", "content": [{"type": "tool_result", "is_error": False, "content": "ok"}]},
        ]
        session = _session_metric([_reqm("r1", "lead", 100, 0, 1000, 2, messages)])
        r = MetricDeltaScorer(baseline_metrics=base).score(session, artifact_complete=True)
        # error_rate = 1/2 = 0.5, base 0 → diff 0.5 > 0.2 → 扣
        self.assertFalse(r.checks["lead.tool_error_rate"]["passed"])
        self.assertEqual(r.score, 90)

    def test_cache_hit_drop_deducts(self):
        base = self._base_all({"total_tokens": 1000, "total_duration_ms": 1000, "tool_call_count": 1, "tool_error_rate": 0.0, "cache_hit_rate": 0.5, "graph_query_count": 0, "graph_dryrun_count": 1})
        session = _session_metric([_reqm("r1", "lead", 1000, 0, 1000, 1, [], cache_read=200)])  # hit 0.2, base 0.5 → drop 0.3
        r = MetricDeltaScorer(baseline_metrics=base).score(session, artifact_complete=True)
        self.assertFalse(r.checks["lead.cache_hit_rate"]["passed"])
        self.assertEqual(r.score, 90)

    def test_per_agent_independent_deduction(self):
        base = {"session": {}, "by_agent": {
            "lead": {"total_tokens": 100, "total_duration_ms": 1000, "tool_call_count": 1, "tool_error_rate": 0.0, "cache_hit_rate": 0.0, "graph_query_count": 0, "graph_dryrun_count": 1},
            "graph_agent": {"total_tokens": 100, "total_duration_ms": 1000, "tool_call_count": 1, "tool_error_rate": 0.0, "cache_hit_rate": 0.0, "graph_query_count": 0, "graph_dryrun_count": 1},
        }}
        session = _session_metric([
            _reqm("r1", "lead", 200, 0, 1000, 1, []),       # 200 vs 100 → 超标
            _reqm("r2", "graph_agent", 200, 0, 1000, 1, []),# 200 vs 100 → 超标
        ])
        r = MetricDeltaScorer(baseline_metrics=base).score(session, artifact_complete=True)
        self.assertEqual(r.score, 80)  # 两个 agent 各扣 10


class TestMetricDeltaBZone(unittest.TestCase):
    def _base_with_dryrun(self, dryrun_base=1):
        return {"session": {}, "by_agent": {"lead": {"total_tokens": 1000, "total_duration_ms": 1000, "tool_call_count": 1, "tool_error_rate": 0.0, "cache_hit_rate": 0.0, "graph_query_count": 0, "graph_dryrun_count": 0},
                                             "graph_agent": {"total_tokens": 1000, "total_duration_ms": 1000, "tool_call_count": 1, "tool_error_rate": 0.0, "cache_hit_rate": 0.0, "graph_query_count": 0, "graph_dryrun_count": dryrun_base}}}

    def test_dryrun_not_called_deducts(self):
        base = self._base_with_dryrun(dryrun_base=1)
        session = _session_metric([_reqm("r1", "graph_agent", 10, 0, 100, 0, [])])  # 没调 dryrun
        r = MetricDeltaScorer(baseline_metrics=base).score(session, artifact_complete=True)
        self.assertFalse(r.dryrun_check["called"])
        self.assertEqual(r.dryrun_check["count"], 0)
        self.assertEqual(r.dryrun_check["deduct"], 10)

    def test_dryrun_called_no_deduct(self):
        base = self._base_with_dryrun(dryrun_base=1)
        session = _session_metric([_reqm("r1", "graph_agent", 10, 0, 100, 1, [
            {"role": "assistant", "content": [{"type": "tool_use", "name": "dryrun_graph_actions", "input": {"actions": []}}]},
        ])])
        r = MetricDeltaScorer(baseline_metrics=base).score(session, artifact_complete=True)
        self.assertTrue(r.dryrun_check["called"])
        self.assertEqual(r.dryrun_check["deduct"], 0)

    def test_dryrun_not_checked_when_no_baseline(self):
        session = _session_metric([_reqm("r1", "graph_agent", 10, 0, 100, 0, [])])
        r = MetricDeltaScorer(baseline_metrics={}).score(session, artifact_complete=True)
        self.assertTrue(r.skipped)  # no_baseline
        # B 区不扣
        self.assertNotIn("deduct", r.dryrun_check)
        self.assertEqual(r.score, 100)
```

- [ ] **Step 2: 运行测试验证失败**

Run: `python -m unittest tests.test_eval_scorers.TestMetricDeltaSkipSemantics tests.test_eval_scorers.TestMetricDeltaAZone tests.test_eval_scorers.TestMetricDeltaBZone -v`
Expected: FAIL — `ImportError: cannot import name 'MetricDeltaScorer'`。

- [ ] **Step 3: 实现 `MetricDeltaReport` 与 `MetricDeltaScorer`**

在 `eval_scorers.py` 中删除 `EfficiencyReport`/`EfficiencyScorer`/`BaselineReport`/`BaselineScorer` 四个类（原 111-216 行），替换为：

```python
@dataclass
class MetricDeltaReport:
    score: int = 100
    skipped: bool = False
    skip_reason: str = ""
    checks: Dict[str, Any] = field(default_factory=dict)
    dryrun_check: Dict[str, Any] = field(default_factory=dict)
    by_agent: Dict[str, Any] = field(default_factory=dict)
    deductions: List[Dict[str, Any]] = field(default_factory=list)


# A 区配置：阈值 key → (指标字段, 模式 'ratio'|'diff'|'diff_drop', 阈值默认)
_A_ZONE_METRICS = [
    ("token_overage", "total_tokens", "ratio", 1.5),
    ("duration_overage", "total_duration_ms", "ratio", 1.5),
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
                if base_val in (0, None) or base_val == 0.0:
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
```

确保 `eval_scorers.py` 顶部 `from eval_trace import aggregate_metrics` 已存在（原有）；`import json` 已加入（Task 2 Step 3）。

- [ ] **Step 4: 运行测试验证通过**

Run: `python -m unittest tests.test_eval_scorers -v`
Expected: PASS（TestArtifactScorer + TestMetricDelta* 三类全过）。

- [ ] **Step 5: 提交**

```bash
git add eval_scorers.py tests/test_eval_scorers.py
git -c commit.gpgsign=false commit -m "refactor(eval): MetricDeltaScorer 取代 Efficiency/Baseline，分 agent A 区 + dryrun B 区，两 skip 语义"
git push
```

---

### Task 4: 基线采集工具 `eval_baseline_capture.py`

**Files:**
- Create: `eval_baseline_capture.py`
- Create: `tests/test_eval_baseline_capture.py`

**Interfaces:**
- Consumes:
  - `eval_trace.parse_trace_session(traces_root, session_id)` (现有)
  - `eval_trace.aggregate_metrics(session)` (Task 1)
  - run 目录的 `meta.json`（含 `case_id`，由 `eval_run.RunArtifact.write_meta` 写入，字段 `case_id`/`workflow_rev`/`started_at`/`ended_at`）——**注意**：当前 `meta.json` 不含 `result`，result 在 `score.yaml`。故采集工具从 `score.yaml` 读 result（用 `_load_case` 同款极简 YAML 解析或直接文本搜 `result:` 行）。
  - run 目录的 `transcript.jsonl`（trace session 文件原样拷贝，由 `eval_run.RunArtifact.write_transcript` 写入）。
  - `TraceSession.find_session_file(traces_root)` 需要_traces_root_，但 run_dir 里只存了 transcript 内容不再是_traces_root 路径——故采集改为重新解析 `transcript.jsonl`：写一个轻量解析器 `_load_session_from_transcript(transcript_path)` 复用 `eval_trace` 的事件循环逻辑，或直接在 `eval_baseline_capture` 里 inline 一份等价解析。
- Produces: `capture_baseline(run_dir: Path, case_id: str, baselines_root: Path) -> Path`：写 `baselines_root/<case_id>/metrics.json`，内容 `{"session": {...}, "by_agent": {...}}`（直接是 `aggregate_metrics` 的完整返回）。返回写入路径。

**设计决定**：run_dir 的 `transcript.jsonl` 是 trace session 文件的原始拷贝（`eval_run.py:314` `session_file.read_text()` 写入）。但 session 文件路径是 `traces_root/<YYYYMMDD>/session_<id>.jsonl`，run_dir 里只存内容不存路径。为不依赖外部 traces_root，采集工具**直接读 run_dir/transcript.jsonl**，逐行解析事件重建 `TraceSession`。复用 `eval_trace.parse_trace_session` 的内部逻辑有困难（它要 traces_root + session_id），所以采集工具内联一个等价的解析函数。

- [ ] **Step 1: 写采集工具测试**

创建 `tests/test_eval_baseline_capture.py`：

```python
import json
import tempfile
import unittest
from pathlib import Path

from eval_baseline_capture import capture_baseline, _load_session_from_transcript


def _write_transcript(path: Path, session_id: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        json.dumps({"session_id": session_id, "event": "trace_session_start", "data": {"model": "m"}}, ensure_ascii=False),
        json.dumps({"session_id": session_id, "agent": "lead", "event": "trace_request", "data": {"request_id": "r1", "model": "m", "system_prompt": "", "tools": [], "messages": [], "metadata": {}}}, ensure_ascii=False),
        json.dumps({"session_id": session_id, "agent": "lead", "event": "trace_response", "data": {"request_id": "r1", "stop_reason": "end_turn", "usage": {"input_tokens": 100, "output_tokens": 50, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 80}, "content_summary": {"tool_use_blocks": 1}, "duration_ms": 1000}}, ensure_ascii=False),
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


class TestLoadSessionFromTranscript(unittest.TestCase):
    def test_rebuilds_session_from_transcript_jsonl(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            sid = "202606231200-abcd"
            tpath = tmp / "run" / "transcript.jsonl"
            _write_transcript(tpath, sid)
            session = _load_session_from_transcript(tpath, sid)
            self.assertEqual(len(session.requests), 1)
            self.assertEqual(session.requests[0].agent, "lead")
            self.assertEqual(session.requests[0].response.input_tokens, 100)


class TestCaptureBaseline(unittest.TestCase):
    def _make_run(self, root: Path, result: str, sid: str):
        run_dir = root / "run-1"
        run_dir.mkdir(parents=True)
        (run_dir / "meta.json").write_text(json.dumps({"case_id": "write-ch-012", "workflow_rev": "abc", "started_at": "s", "ended_at": "e"}, ensure_ascii=False), encoding="utf-8")
        (run_dir / "score.yaml").write_text(f"result: {result}\ntrial_score: 90\n", encoding="utf-8")
        _write_transcript(run_dir / "transcript.jsonl", sid)
        return run_dir

    def test_pass_run_writes_metrics_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            run_dir = self._make_run(tmp, "pass", "202606231200-abcd")
            baselines = tmp / "baselines"
            out = capture_baseline(run_dir, "write-ch-012", baselines)
            self.assertTrue(out.exists())
            data = json.loads(out.read_text(encoding="utf-8"))
            self.assertIn("session", data)
            self.assertIn("by_agent", data)
            self.assertEqual(data["session"]["total_tokens"], 150)
            self.assertEqual(data["by_agent"]["lead"]["total_tokens"], 150)
            # 路径正确
            self.assertEqual(out.name, "metrics.json")
            self.assertIn("write-ch-012", str(out))

    def test_fail_run_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            run_dir = self._make_run(tmp, "fail", "202606231200-abcd")
            baselines = tmp / "baselines"
            with self.assertRaises(ValueError):
                capture_baseline(run_dir, "write-ch-012", baselines)
            self.assertFalse((baselines / "write-ch-012" / "metrics.json").exists())

    def test_idempotent_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            run_dir = self._make_run(tmp, "pass", "202606231200-abcd")
            baselines = tmp / "baselines"
            p1 = capture_baseline(run_dir, "write-ch-012", baselines)
            p2 = capture_baseline(run_dir, "write-ch-012", baselines)
            self.assertEqual(p1, p2)
            self.assertTrue(p2.exists())


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: 运行测试验证失败**

Run: `python -m unittest tests.test_eval_baseline_capture -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'eval_baseline_capture'`。

- [ ] **Step 3: 创建 `eval_baseline_capture.py`**

创建文件：

```python
# eval_baseline_capture.py
"""从一次已 pass 的 run 抽取执行指标基线，写入 baselines/<case_id>/metrics.json。

用法：
    python eval_baseline_capture.py <run_dir> --case-id <case_id> [--baselines-root evals/baselines]
"""

import argparse
import json
from pathlib import Path

from eval_trace import TraceSession, TraceRequest, TraceResponse, aggregate_metrics


def _load_session_from_transcript(transcript_path: Path, session_id: str) -> TraceSession:
    """从 run_dir/transcript.jsonl 重建 TraceSession（不依赖外部 traces_root）。"""
    requests_by_id = {}
    with transcript_path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            if record.get("session_id") != session_id:
                continue
            event = record.get("event")
            data = record.get("data", {})
            if event == "trace_session_start":
                model = data.get("model", "")
            elif event == "trace_request":
                rid = data.get("request_id", "")
                requests_by_id[rid] = TraceRequest(
                    request_id=rid,
                    agent=record.get("agent", ""),
                    model=data.get("model", ""),
                    system_prompt=data.get("system_prompt", ""),
                    tools=data.get("tools", []),
                    messages=data.get("messages", []),
                    metadata=data.get("metadata", {}),
                )
            elif event == "trace_response":
                rid = data.get("request_id", "")
                req = requests_by_id.get(rid)
                if req is not None:
                    req.response = TraceResponse(
                        request_id=rid,
                        stop_reason=data.get("stop_reason", ""),
                        usage=data.get("usage", {}),
                        content_summary=data.get("content_summary", {}),
                        duration_ms=data.get("duration_ms", 0),
                    )
    session = TraceSession(session_id=session_id, model=model)
    session.requests = list(requests_by_id.values())
    return session


def _read_result(run_dir: Path) -> str:
    """从 score.yaml 读取 result 字段（极简解析）。"""
    text = (run_dir / "score.yaml").read_text(encoding="utf-8")
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("result:"):
            return line.split(":", 1)[1].strip()
    return ""


def _infer_session_id(run_dir: Path) -> str:
    """transcript.jsonl 里第一条事件的 session_id 即为本次 session。"""
    with (run_dir / "transcript.jsonl").open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            sid = record.get("session_id")
            if sid:
                return sid
    raise ValueError("transcript.jsonl 中未找到 session_id")


def capture_baseline(run_dir: Path, case_id: str, baselines_root: Path) -> Path:
    """从一次 pass run 抽指标基线，写入 baselines_root/<case_id>/metrics.json。"""
    result = _read_result(run_dir)
    if result != "pass":
        raise ValueError(f"拒绝抽取：run result={result!r}，仅 pass run 可作基线")
    transcript_path = run_dir / "transcript.jsonl"
    if not transcript_path.exists():
        raise FileNotFoundError(f"缺少 transcript.jsonl: {transcript_path}")
    session_id = _infer_session_id(run_dir)
    session = _load_session_from_transcript(transcript_path, session_id)
    metrics = aggregate_metrics(session)
    out_dir = baselines_root / case_id
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / "metrics.json"
    out.write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description="从一次 pass run 抽取基线指标")
    parser.add_argument("run_dir", help="已 pass 的 run 目录路径")
    parser.add_argument("--case-id", required=True, help="题目录 id，如 write-ch-012")
    parser.add_argument("--baselines-root", default="evals/baselines")
    args = parser.parse_args()
    out = capture_baseline(Path(args.run_dir), args.case_id, Path(args.baselines_root))
    print(f"基线已写入: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 4: 运行测试验证通过**

Run: `python -m unittest tests.test_eval_baseline_capture -v`
Expected: PASS（3 个用例 + 1 个解析用例）。

- [ ] **Step 5: 提交**

```bash
git add eval_baseline_capture.py tests/test_eval_baseline_capture.py
git -c commit.gpgsign=false commit -m "feat(eval): eval_baseline_capture 从一次 pass run 抽取分 agent 执行指标基线"
git push
```

---

### Task 5: 编排层 `eval_run.py` 适配 — compose_score / run_case / load_baseline / score.yaml

**Files:**
- Modify: `eval_run.py:21-54`（imports + compose_score）
- Modify: `eval_run.py:268-355`（run_case 评分段）
- Modify: `eval_run.py:358-410`（load_baseline + main）
- Modify: `tests/test_eval_run.py`（TestComposeScore + TestRunCase + TestMainCLI）

**Interfaces:**
- Consumes:
  - `ArtifactScorer.score(base) -> ArtifactReport`（含 `.complete`）(Task 2)
  - `MetricDeltaScorer(baseline_metrics, thresholds).score(session, artifact_complete) -> MetricDeltaReport` (Task 3)
  - `load_baseline(case_id, baselines_root) -> baseline_metrics dict`（找不到文件返回 `{}`）
- Produces:
  - `compose_score(artifact_score, metric_score, metric_skipped, judge_overall) -> dict`：`trial_score = round(0.5*artifact + 0.5*judge_scaled)`，`metric_skipped` 不进 trial（仅记录）。`result = pass if trial_score>=80 else fail`。
  - `score.yaml` 含 `deterministic.artifact` / `deterministic.metric_delta` / `deterministic.metric_delta_skipped` / `deterministic.metric_delta_skip_reason` / `deterministic.artifact_checks` / `metric_delta`（完整报告段）/ `judge` / `summary`。
  - `run_case` 签名去掉 `required_tool_steps` 参数；`load_baseline` 不再返回 required_steps。

- [ ] **Step 1: 更新 compose_score 测试**

替换 `tests/test_eval_run.py:12-45`（`TestComposeScore`）为：

```python
class TestComposeScore(unittest.TestCase):
    def test_pass_when_high_artifact_and_judge(self):
        score = compose_score(artifact_score=100, metric_score=100, metric_skipped=False, judge_overall=5)
        self.assertEqual(score["result"], "pass")
        # 0.5*100 + 0.5*(5/5*100) = 100
        self.assertEqual(score["trial_score"], 100)

    def test_fail_when_below_threshold(self):
        score = compose_score(artifact_score=50, metric_score=100, metric_skipped=False, judge_overall=2)
        # 0.5*50 + 0.5*(2/5*100)=25+20=45 -> fail
        self.assertEqual(score["result"], "fail")
        self.assertEqual(score["trial_score"], 45)

    def test_metric_skipped_does_not_lower_trial(self):
        score = compose_score(artifact_score=100, metric_score=100, metric_skipped=True, judge_overall=3)
        # metric 不进 trial: 0.5*100 + 0.5*60 = 80 -> pass
        self.assertEqual(score["trial_score"], 80)
        self.assertEqual(score["result"], "pass")

    def test_metric_recorded_even_when_skipped(self):
        score = compose_score(artifact_score=100, metric_score=50, metric_skipped=True, judge_overall=5)
        # skipped 情况 metric_score 仍记录但不进 trial
        self.assertEqual(score["trial_score"], 100)
        self.assertEqual(score["deterministic"]["metric_delta"], 50)
        self.assertTrue(score["deterministic"]["metric_delta_skipped"])
```

- [ ] **Step 2: 运行测试验证失败**

Run: `python -m unittest tests.test_eval_run.TestComposeScore -v`
Expected: FAIL — `TypeError: compose_score() got an unexpected keyword argument 'metric_skipped'`。

- [ ] **Step 3: 重写 compose_score**

替换 `eval_run.py:39-54`（`compose_score` 函数）为：

```python
def compose_score(artifact_score: int, metric_score: int, metric_skipped: bool, judge_overall: int) -> Dict[str, Any]:
    """合分（暂定最简）：trial = 0.5*artifact + 0.5*judge_scaled。metric 只记录不进 trial。

    用户明确"分数暂时不重要，先把指标算对并记录"，故 metric_delta 不参与 trial 计算，
    待指标稳定后再接入权重（见 spec §5.2 TODO）。
    """
    judge_scaled = (judge_overall / 5) * 100
    trial_score = round(0.5 * artifact_score + 0.5 * judge_scaled)
    return {
        "result": "pass" if trial_score >= PASS_THRESHOLD else "fail",
        "trial_score": trial_score,
        "deterministic": {
            "artifact": artifact_score,
            "metric_delta": metric_score,
            "metric_delta_skipped": metric_skipped,
            "metric_delta_skip_reason": "",  # 由 run_case 填入
        },
        "judge": {
            "overall": judge_overall,
        },
    }
```

- [ ] **Step 4: 运行 compose_score 测试验证通过**

Run: `python -m unittest tests.test_eval_run.TestComposeScore -v`
Expected: PASS。

- [ ] **Step 5: 更新 TestRunCase 与 TestMainCLI 测试**

替换 `tests/test_eval_run.py:57-127`（`TestRunCase` 类）为：

```python
class TestRunCase(unittest.TestCase):
    def _fake_session(self):
        from eval_trace import TraceSession
        return TraceSession(session_id="202606201200-abcd", model="test-model")

    @patch("eval_run.Neo4jIsolation")
    @patch("eval_run.WorktreeIsolation")
    @patch("eval_run.run_subject")
    @patch("eval_run.parse_trace_session")
    @patch("eval_run.aggregate_metrics")
    @patch("eval_run.render_for_judge")
    @patch("eval_run.ArtifactScorer")
    @patch("eval_run.MetricDeltaScorer")
    @patch("eval_run.judge_run")
    def test_run_case_full_flow(self, mock_judge, mock_metric, mock_art, mock_render, mock_agg, mock_parse, mock_run_subject, mock_wt, mock_n4j):
        mock_wt_inst = MagicMock(); mock_wt_inst.setup.return_value = Path("/fake/worktree"); mock_wt.return_value = mock_wt_inst
        mock_n4j_inst = MagicMock(); mock_n4j_inst.setup.return_value = {"NEO4J_URI": "bolt://localhost:1", "NEO4J_PASSWORD": "x"}; mock_n4j.return_value = mock_n4j_inst
        mock_run_subject.return_value = "202606201200-abcd"
        mock_parse.return_value = self._fake_session()
        mock_agg.return_value = {"session": {"total_tokens": 100}, "by_agent": {"lead": {"total_tokens": 100}}}
        mock_render.return_value = "for-judge text"
        mock_art_inst = MagicMock()
        mock_art_inst.score.return_value.score = 100
        mock_art_inst.score.return_value.deductions = []
        mock_art_inst.score.return_value.checks = {"outline": True, "chapter": True, "actions": True}
        mock_art_inst.score.return_value.complete = True
        mock_art.return_value = mock_art_inst
        mock_metric_inst = MagicMock()
        mock_metric_inst.score.return_value.score = 90
        mock_metric_inst.score.return_value.skipped = False
        mock_metric_inst.score.return_value.skip_reason = ""
        mock_metric_inst.score.return_value.checks = {}
        mock_metric_inst.score.return_value.dryrun_check = {"called": True, "count": 1, "passed": True, "deduct": 0}
        mock_metric_inst.score.return_value.by_agent = {"lead": {"total_tokens": 100}}
        mock_metric_inst.score.return_value.deductions = []
        mock_metric.return_value = mock_metric_inst
        mock_judge.return_value = MagicMock(result="pass", process_quality=4, overall=4, reason="ok",
                                            evidence=["[过程-推理] transcript L1"],
                                            improvements=["[workflow] a", "[eval] b", "[capability] c"],
                                            to_score_dict=lambda: {"result": "pass", "process_quality": 4, "overall": 4})
        with tempfile.TemporaryDirectory() as tmp:
            run_root = Path(tmp) / "runs"
            case_dir = Path(tmp) / "case"; case_dir.mkdir()
            (case_dir / "meta.yaml").write_text("id: write-ch-012\ntimeout_s: 60\n", encoding="utf-8")
            (case_dir / "task.md").write_text("写第11章", encoding="utf-8")
            (case_dir / "rubric.md").write_text("rubric", encoding="utf-8")
            (case_dir / "env.yaml").write_text("chapter_id: CH-011", encoding="utf-8")
            result = run_case(case_dir=case_dir, run_root=run_root, traces_root=Path(tmp) / "traces",
                              repo_root=Path(tmp), worktree_root=Path(tmp) / "wt",
                              judge_model="test-model", judge_client=MagicMock(),
                              baseline_metrics={"session": {}, "by_agent": {"lead": {"total_tokens": 50}}})
            self.assertEqual(result["result"], "pass")
            # score.yaml 字段
            run_dir = list(run_root.iterdir())[0]
            score_text = (run_dir / "score.yaml").read_text(encoding="utf-8")
            self.assertIn("metric_delta", score_text)
            self.assertIn("artifact", score_text)
            self.assertNotIn("efficiency", score_text)
            self.assertNotIn("baseline_delta", score_text)
            # MetricDeltaScorer 被以 artifact_complete=True 调用
            mock_metric_inst.score.assert_called_once()
            args, kwargs = mock_metric_inst.score.call_args
            self.assertTrue(kwargs.get("artifact_complete") or (args and args[-1] is True))
            mock_wt_inst.teardown.assert_called_once()
            mock_n4j_inst.teardown.assert_called_once()

    @patch("eval_run.Neo4jIsolation")
    @patch("eval_run.WorktreeIsolation")
    @patch("eval_run.run_subject")
    @patch("eval_run.parse_trace_session")
    @patch("eval_run.aggregate_metrics")
    @patch("eval_run.render_for_judge")
    @patch("eval_run.ArtifactScorer")
    @patch("eval_run.MetricDeltaScorer")
    @patch("eval_run.judge_run")
    def test_run_case_artifact_incomplete_skips_metric(self, mock_judge, mock_metric, mock_art, mock_render, mock_agg, mock_parse, mock_run_subject, mock_wt, mock_n4j):
        mock_wt_inst = MagicMock(); mock_wt_inst.setup.return_value = Path("/fake/wt"); mock_wt.return_value = mock_wt_inst
        mock_n4j_inst = MagicMock(); mock_n4j_inst.setup.return_value = {}; mock_n4j.return_value = mock_n4j_inst
        mock_run_subject.return_value = "s"
        mock_parse.return_value = self._fake_session()
        mock_agg.return_value = {"session": {}, "by_agent": {}}
        mock_render.return_value = "t"
        mock_art_inst = MagicMock()
        mock_art_inst.score.return_value.score = 67
        mock_art_inst.score.return_value.complete = False
        mock_art_inst.score.return_value.checks = {"outline": False, "chapter": True, "actions": True}
        mock_art_inst.score.return_value.deductions = []
        mock_art.return_value = mock_art_inst
        mock_metric_inst = MagicMock()
        mock_metric_inst.score.return_value.skipped = True
        mock_metric_inst.score.return_value.skip_reason = "artifact_incomplete"
        mock_metric_inst.score.return_value.by_agent = {}
        mock_metric_inst.score.return_value.score = 100
        mock_metric_inst.score.return_value.checks = {}
        mock_metric_inst.score.return_value.dryrun_check = {}
        mock_metric_inst.score.return_value.deductions = []
        mock_metric.return_value = mock_metric_inst
        mock_judge.return_value = MagicMock(result="fail", process_quality=2, overall=2, reason="bad",
                                            evidence=["[过程] transcript L1"], improvements=["[workflow] a", "[eval] b", "[capability] c"],
                                            to_score_dict=lambda: {"result": "fail", "process_quality": 2, "overall": 2})
        with tempfile.TemporaryDirectory() as tmp:
            run_root = Path(tmp) / "runs"
            case_dir = Path(tmp) / "case"; case_dir.mkdir()
            (case_dir / "meta.yaml").write_text("id: x\ntimeout_s: 60\n", encoding="utf-8")
            (case_dir / "task.md").write_text("t", encoding="utf-8")
            (case_dir / "rubric.md").write_text("r", encoding="utf-8")
            (case_dir / "env.yaml").write_text("chapter_id: CH-011", encoding="utf-8")
            result = run_case(case_dir=case_dir, run_root=run_root, traces_root=Path(tmp) / "t",
                              repo_root=Path(tmp), worktree_root=Path(tmp) / "wt",
                              judge_model="m", judge_client=MagicMock(), baseline_metrics={})
            # MetricDeltaScorer 以 artifact_complete=False 调用
            _, kwargs = mock_metric_inst.score.call_args
            self.assertFalse(kwargs.get("artifact_complete"))
            self.assertTrue(result["deterministic"]["metric_delta_skipped"])
```

同时更新 `TestMainCLI` (test_eval_run.py:130-151)：把 `mock_baseline.return_value = ({"total_tokens": 100, "total_duration_ms": 1000}, ["task_create"])` 改为 `mock_baseline.return_value = {"session": {}, "by_agent": {}}`；把 `run_case` 调用断言保留（main 仍传 `baseline_metrics`），去掉 `required_tool_steps` 相关。`main` 内部调 `run_case` 不再传 `required_tool_steps`。

- [ ] **Step 6: 运行 run_case 测试验证失败**

Run: `python -m unittest tests.test_eval_run.TestRunCase -v`
Expected: FAIL — `run_case` 仍引用 `EfficiencyScorer`/`BaselineScorer` 与 `required_tool_steps`。

- [ ] **Step 7: 重写 run_case 评分段 + load_baseline + main**

修改 `eval_run.py` imports（原 21 行附近）：

```python
from eval_scorers import ArtifactScorer, MetricDeltaScorer
```

替换 `eval_run.py:268-355` 的 `run_case` 签名与评分段：

`run_case` 函数签名去掉 `required_tool_steps` 参数，改为：

```python
def run_case(case_dir: Path, run_root: Path, traces_root: Path, repo_root: Path,
             worktree_root: Path, judge_model: str, judge_client,
             baseline_metrics: Dict[str, Any],
             thresholds: Dict[str, int] = None) -> Dict[str, Any]:
```

评分段（原 320-341 行）替换为：

```python
        print("[eval] [4/7] 确定性评分 ...")
        art_report = ArtifactScorer(chapter_id=chapter_id, thresholds=thresholds).score(run_dir / "artifacts")
        metric_report = MetricDeltaScorer(baseline_metrics=baseline_metrics, thresholds=thresholds).score(
            session, artifact_complete=art_report.complete
        )
        print(f"[eval]   artifact={art_report.score} (complete={art_report.complete})  metric={metric_report.score} (skipped={metric_report.skipped}/{metric_report.skip_reason})")

        print(f"[eval] [5/7] Judge 评分 (model={judge_model}) ...")
        judge_result = judge_run(
            rubric_text=case["rubric"],
            for_judge_text=for_judge_text,
            model=judge_model,
            client=judge_client,
        )
        print(f"[eval]   judge.overall={judge_result.overall}  process_quality={judge_result.process_quality}")

        print("[eval] [6/7] 合成分数 ...")
        score = compose_score(art_report.score, metric_report.score, metric_report.skipped, judge_result.overall)
        score["deterministic"]["artifact_checks"] = art_report.checks
        score["deterministic"]["metric_delta_skip_reason"] = metric_report.skip_reason
        score["metric_delta"] = {
            "score": metric_report.score,
            "skipped": metric_report.skipped,
            "skip_reason": metric_report.skip_reason,
            "checks": metric_report.checks,
            "dryrun_check": metric_report.dryrun_check,
            "by_agent": metric_report.by_agent,
            "deductions": metric_report.deductions,
        }
        score["judge"]["process_quality"] = judge_result.process_quality
        score["summary"] = judge_result.reason
```

替换 `eval_run.py:358-369` 的 `load_baseline` 为：

```python
def load_baseline(case_id: str, baselines_root: Path):
    """从 baselines/<case_id>/metrics.json 读基线执行指标。无文件返回空 dict。"""
    metrics_path = baselines_root / case_id / "metrics.json"
    if metrics_path.exists():
        return json.loads(metrics_path.read_text(encoding="utf-8"))
    return {}
```

替换 `eval_run.py:382-410` 的 `main`：

```python
def main() -> int:
    parser = argparse.ArgumentParser(description="评测执行引擎")
    parser.add_argument("case_dir", help="题目录路径，如 evals/cases/write-ch-012")
    parser.add_argument("--run-root", default="evals/runs")
    parser.add_argument("--traces-root", default=".traces")
    parser.add_argument("--repo-root", default=".")
    parser.add_argument("--worktree-root", default=".eval-worktrees")
    parser.add_argument("--baselines-root", default="evals/baselines")
    parser.add_argument("--judge-model", default=os.environ.get("MODEL_ID", "claude-haiku-4-5"))
    args = parser.parse_args()

    case_dir = Path(args.case_dir)
    case_id = case_dir.name
    baseline_metrics = load_baseline(case_id, Path(args.baselines_root))
    client = build_judge_client()

    score = run_case(
        case_dir=case_dir,
        run_root=Path(args.run_root),
        traces_root=Path(args.traces_root),
        repo_root=Path(args.repo_root),
        worktree_root=Path(args.worktree_root),
        judge_model=args.judge_model,
        judge_client=client,
        baseline_metrics=baseline_metrics,
    )
    print(json.dumps(score, ensure_ascii=False, indent=2))
    return 0 if score["result"] == "pass" else 1
```

同时更新 `DEFAULT_THRESHOLDS`（eval_run.py:24-34）为：

```python
DEFAULT_THRESHOLDS = {
    "missing_artifact": 33,
    "token_overage": 10,
    "duration_overage": 10,
    "toolcall_overage": 10,
    "errorrate_overage": 10,
    "cachehit_overage": 10,
    "graphquery_overage": 10,
    "dryrun_missing": 10,
}
```

- [ ] **Step 8: 运行全部 eval 测试验证通过**

Run: `python -m unittest tests.test_eval_run tests.test_eval_scorers tests.test_eval_trace tests.test_eval_baseline_capture -v`
Expected: PASS（所有 eval 测试通过）。

- [ ] **Step 9: 提交**

```bash
git add eval_run.py tests/test_eval_run.py
git -c commit.gpgsign=false commit -m "refactor(eval): run_case 改用 MetricDeltaScorer，compose_score 最简合分，metric_delta 归档记录"
git push
```

---

### Task 6: meta.yaml 阈值精简 + 端到端冒烟验证

**Files:**
- Modify: `evals/cases/write-ch-012/meta.yaml`
- 验证：跑一次现有 run 的归档回放（不实跑 s_full）

**Interfaces:**
- Consumes: Task 1-5 的全部产出
- Produces: 与新 `DEFAULT_THRESHOLDS` 对齐的 meta 阈值

- [ ] **Step 1: 精简 meta.yaml 阈值**

替换 `evals/cases/write-ch-012/meta.yaml:9-19` 的 `thresholds` 节为：

```yaml
# 扣分阈值（可调）
thresholds:
  missing_artifact: 33
  token_overage: 10
  duration_overage: 10
  toolcall_overage: 10
  errorrate_overage: 10
  cachehit_overage: 10
  graphquery_overage: 10
  dryrun_missing: 10
```

- [ ] **Step 2: 验证 import 与单测套件全绿**

Run: `python -c "import eval_run, eval_scorers, eval_trace, eval_baseline_capture; print('imports ok')"`
Expected: `imports ok`（无 ImportError，确认旧 `EfficiencyScorer`/`BaselineScorer` 引用已清干净）。

Run: `python -m unittest tests.test_eval_trace tests.test_eval_scorers tests.test_eval_baseline_capture tests.test_eval_run tests.test_eval_judge -v`
Expected: PASS（全部）

- [ ] **Step 3: 端到端回放验证字段**

挑一个历史 run 目录（如 `evals/runs/20260623-141357-d395fb`，已含 transcript.jsonl），人工用 `eval_baseline_capture` 不适用（它要求 score.yaml result=pass，历史 score.yaml 用旧格式但有 `result: pass` 行）。改用更轻的验证：直接调用数据层确认新结构在该 transcript 上能产出 by_agent 快照。

Run（Python 一次性）：
```powershell
python -c "from pathlib import Path; from eval_baseline_capture import _load_session_from_transcript; from eval_trace import aggregate_metrics; s=_load_session_from_transcript(Path('evals/runs/20260623-141357-d395fb/transcript.jsonl'), '20260623-141357-d395fb'); s2=_load_session_from_transcript(Path('evals/runs/20260623-141357-d395fb/transcript.jsonl'), _infer_session_id(Path('evals/runs/20260623-141357-d395fb'))); m=aggregate_metrics(s2); print(list(m['by_agent'].keys())); print(m['session']['graph_query_count'], m['session']['graph_dryrun_count'])"
```
> 注：session_id 不易手填，用 `_infer_session_id` 自动取。先 `from eval_baseline_capture import _infer_session_id`。
Expected: 打印出 by_agent 的 agent 列表（应含 lead/plan_agent/writer_agent/graph_agent 等若干）与两个计数值。证明数据层在真实 transcript 上能分 agent 产指标。

简化为：
```powershell
python -c "from pathlib import Path; from eval_baseline_capture import _load_session_from_transcript, _infer_session_id; from eval_trace import aggregate_metrics; p=Path('evals/runs/20260623-141357-d395fb'); sid=_infer_session_id(p); s=_load_session_from_transcript(p/'transcript.jsonl', sid); m=aggregate_metrics(s); print('agents=', list(m['by_agent'].keys())); print('gq=', m['session']['graph_query_count'], 'gd=', m['session']['graph_dryrun_count'])"
```
Expected: `agents= ['lead', 'plan_agent', ...]`、`gq= <n> gd= <n>`，证明新计数与分 agent 在真实数据上生效。

- [ ] **Step 4: 跑 Judge 测试确认未受影响**

Run: `python -m unittest tests.test_eval_judge -v`
Expected: PASS（Judge 模块未改动）。

- [ ] **Step 5: 提交**

```bash
git add evals/cases/write-ch-012/meta.yaml
git -c commit.gpgsign=false commit -m "chore(eval): meta.yaml thresholds 对齐新评分器（单阈值产物 + 六项执行指标 + dryrun）"
git push
```

---

## 完成准则

- [ ] `python -c "import eval_run, eval_scorers, eval_trace, eval_baseline_capture"` 无 ImportError，且 `eval_scorers` 不再导出 `EfficiencyScorer`/`BaselineScorer`。
- [ ] `python -m unittest tests.test_eval_trace tests.test_eval_scorers tests.test_eval_baseline_capture tests.test_eval_run tests.test_eval_judge` 全绿。
- [ ] 真实 transcript 回放能产出 by_agent 分 agent 指标 + graph_query/graph_dryrun 计数（Task 6 Step 3）。
- [ ] 任一历史 run 的产物不完整场景 → MetricDeltaScorer `skip_reason="artifact_incomplete"` 且 by_agent 为空；有基线场景 → 正常扣分。
- [ ] spec §1-§5 每条都有对应任务实现。

## Self-Review Checklist（已自审）

- **Spec 覆盖**：§1 数据层→Task1；§2 产物→Task2；§3 MetricDelta→Task3；§4 基线采集→Task4；§5 编排合分→Task5；§2.5/§5.3 meta.yaml + score.yaml→Task5+Task6。Judge 不动对应 spec「不在范围」。全覆盖。
- **Placeholder**：无 TBD/TODO（除 spec §5.2 已在代码注释里指向的"待指标稳定后接入权重"，这是 spec 自己留的 TODO，非计划 placeholder）。
- **类型一致**：`ArtifactReport.complete` (Task2 定义) ↔ Task5/run_case 使用一致；`MetricDeltaReport` 字段 (Task3) ↔ Task5 mock 一致；`aggregate_metrics` 返回结构 (Task1) ↔ Task3/Task4/Task5 一致；`capture_baseline` 返回 Path (Task4) ↔ 已用。`compose_score` 参数 (Task5 Step1 测试) ↔ Step3 实现 一致。