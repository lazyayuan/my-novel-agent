# 评测评分逻辑重构设计：分 agent 执行指标对比基线

- **日期**：2026-06-23
- **范围**：`eval_trace.py`（数据层）、`eval_scorers.py`（判分层）、`eval_run.py`（编排层）、新增 `eval_baseline_capture.py`（基线采集）、`evals/cases/write-ch-012/meta.yaml`（阈值精简）、对应测试
- **不在范围**：`eval_judge.py`（Judge 不动）、H1-H5 硬性项的判定语义被收敛（见产物检查）、正文质量评估（仍由人工查看）

## 问题诊断

当前评测共有三类确定性评分器 + Judge，经核对其与用户期望存在较大出入：

| 评分器 | 用户期望 | 当前实现 | 出入 |
|:--|:--|:--|:--|
| 产物检查 | 大纲/正文/actions 是否存在且非空 | `ArtifactScorer` 分 H1-H5 五个硬性项，混入引用合法性 (H2) 与 Cypher 直写 (H5) 两项正确性检查 | H1-H5 过细，且 H2/H5 是正确性检查不是文件存在性 |
| 执行指标 | 工具调用次数、错误率、token、缓存命中率、耗时、队友查图次数 — **且都要与基线对比，分 agent 统计** | `aggregate_metrics` 只给 session 总量，分 agent 缺失；`tool_error_count` 是死代码恒为 0；无缓存命中率扣分项；无查图次数；`EfficiencyScorer` 仅 token/duration 与基线比 | 三个维度全缺：分 agent、错误率、查图次数；且执行指标与基线对比的载体不统一 |
| 基线对比 | 本次执行指标与基线逐项对比 | `BaselineScorer` 只查"关键工具步骤是否被调用"，结果不对比；基线目录 `evals/baselines/` 为空，从未真正生效 | 形同虚设，且与执行指标割裂 |
| 过程质量 | 推理合理性、步骤最优性、上下文利用率（"信息完整性"暂不做） | `eval_judge.py` 评三项，与期望一致（只是没加信息完整性，用户明确暂不做） | 基本符合，不动 |
| 合分 | 用户明确"分数暂时不重要，先把指标算对并记录" | `(artifact + efficiency + baseline)/3 × 0.5 + judge × 0.5`，baseline 为空时恒 100 白送分 | 需改为：执行指标必须算出并记录（即使无基线），分数逻辑最小化 |

新增的两条用户约束：

1. **产物完整性是执行指标的前提**：产物不完整 → 执行指标彻底不算、不记、不扣分。
2. **新增"是否调用了图谱试落盘工具"判定**：检查 trace 里是否调用 `dryrun_graph_actions`（graph_agent 的试执行工具，[s_full.py:3339](../../s_full.py#L3339)）。判为"该做没做"的绝对检查，与基线无关。

## 设计目标

1. 产物检查收敛为单阈值的三类存在性检查。
2. 执行指标分 agent 统计六项 + 一项绝对判定，逐项与基线对比。
3. 基线从一次 pass run 抽取，真正可用。
4. 执行指标快照始终算出并落盘记录，满足"算出来并记录"硬要求。
5. 判分层与数据层分离，各模块单一职责，可独立测试。

## 模块划分

```
eval_trace.py            数据层：从 trace 抽分 agent 执行指标。无扣分逻辑。
eval_scorers.py          判分层：ArtifactScorer（产物）+ MetricDeltaScorer（执行指标对比）
eval_baseline_capture.py 基线生成：从一次 pass run 抽 metrics.json
eval_run.py              编排层：组装三者 + Judge + 合分 + 归档
```

---

## 1. 数据层 [eval_trace.py]

### 1.1 `aggregate_metrics` 重构

返回两层结构（保留 session 层做汇总展示，by_agent 层才是判分主体）：

```python
{
  "session": { <12 字段> },
  "by_agent": {
    "lead":          { <12 字段> },
    "plan_agent":    { <12 字段> },
    "writer_agent":  { <12 字段> },
    "graph_agent":   { <12 字段> },
  }
}
```

每层 12 个字段（session 与 by_agent 口径一致）：

| 字段 | 计算口径 |
|:--|:--|
| `total_input_tokens` | 各 req response.usage.input_tokens 之和 |
| `total_output_tokens` | 各 req response.usage.output_tokens 之和 |
| `total_tokens` | input + output |
| `total_duration_ms` | 各 req response.duration_ms 之和 |
| `request_count` | req 数 |
| `tool_call_count` | 各 req response.tool_use_blocks 之和 |
| `tool_error_count` | **修复死代码**：遍历各 req messages，数 `tool_result` 块中 `is_error==True` 或文本以 "Error" 开头的数量 |
| `tool_error_rate` | `tool_error_count / tool_call_count`（tool_call 为 0 时记 0） |
| `cache_read_tokens` | 各 req usage.cache_read_input_tokens 之和 |
| `cache_hit_rate` | `cache_read_tokens / total_input_tokens`（无输入时 0，沿用现逻辑） |
| `graph_query_count` | **新增**：tool_use 块中 `name=="send_message"` 且 input `to=="graph_agent"` 且 `blocking==True` 的次数（**队友问 graph_agent 的问题数**，不数 graph_agent 内部 cypher） |
| `graph_dryrun_count` | **新增**：tool_use 块中 `name=="dryrun_graph_actions"` 的次数（仅 graph_agent 可调用） |

> 字段共 12 项：`total_input_tokens` / `total_output_tokens` / `total_tokens` / `total_duration_ms` / `request_count` / `tool_call_count` / `tool_error_count` / `tool_error_rate` / `cache_read_tokens` / `cache_hit_rate` / `graph_query_count` / `graph_dryrun_count`。

分 agent：按 `request.agent` 分组累加上述字段。`graph_dryrun_count` 在 by_agent 中只会出现在 `graph_agent` 名下（工具仅 graph_agent 可用），其余 agent 该字段为 0。

### 1.2 `tool_error_count` 死代码修复

当前 `aggregate_metrics` 中 `tool_errors` 始终为 0。改为：遍历 `session.requests` 的每条 message，若 `content` 为 list 且含 `type=="tool_result"` 的块，检查 `block.get("is_error", False)` 或 `str(content).lstrip().startswith("Error")` → 计数。按 agent 归属到该 request 的 agent。

### 1.3 兼容性

`render_for_judge`、`TraceSession`、`parse_trace_session` 不变。`aggregate_metrics` 的旧调用方（`EfficiencyScorer`）会被重构替换，不存在跨模块旧契约。

---

## 2. 产物检查 [ArtifactScorer，eval_scorers.py]

### 2.1 单一判定

收敛原 H1-H5 为单一产物检查，三类产物是否各自满足"存在且非空"：

| 产物类别 | 判定 |
|:--|:--|
| 大纲 | `planning/chapters/<CH-ID>.md` 存在且 `read_text().strip()` 非空 |
| 正文 | `chapters/chapter_<num>.md` 存在且非空（num 取自 chapter_id） |
| actions | `planning/finalizations/` 下 `ledger_actions.json`、`card_actions.json`、`graph_actions.json` **三者都存在**，且其中**至少一个**内容非空（`json.loads != []` 且文件非空） |

### 2.2 扣分

- 单一阈值 `missing_artifact`，默认 **33**。三类各占一项，缺一扣 33，扣到 0。
- 三类全过 → `artifact=100`。
- 删除原 H1/H2/H3/H4/H5 及引用合法性、Cypher 直写检查（后者交 Judge）。
- `check #是否调用了图谱的试落盘工具#` 不在这里，在执行指标 B 区。

### 2.3 报告字段

`score.yaml` 中 `artifact_checks` 变为：

```yaml
artifact_checks:
  outline: true
  chapter: true
  actions: true
```

### 2.4 完整性作为前置 gate

`ArtifactScorer.score()` 返回的 `ArtifactReport` 增加 `complete: bool`（三类全过为 True）。`eval_run.py` 据此决定是否真正执行 `MetricDeltaScorer`（见 §4）。

### 2.5 阈值精简 [meta.yaml]

`evals/cases/write-ch-012/meta.yaml` 的 `thresholds` 节精简为：

```yaml
thresholds:
  missing_artifact: 33          # 产物检查：缺一类扣 33
  token_overage: 10              # 执行指标 A 区：token 超基线 1.5×
  duration_overage: 10
  toolcall_overage: 10
  errorrate_overage: 10          # 绝对差 > 0.2
  cachehit_overage: 10           # 比基线低 > 0.15
  graphquery_overage: 10
  dryrun_missing: 10             # 执行指标 B 区：未调用 dryrun_graph_actions
```

删除 `invalid_ref`、`invalid_ref_cap`、`bad_ledger_path`、`missing_finalization`、`missing_step`、`missing_chapter`、`raw_cypher`。

---

## 3. 执行指标对比 [MetricDeltaScorer，eval_scorers.py]

合并原 `EfficiencyScorer` + `BaselineScorer` 为单一评分器。删除原 `BaselineScorer` 的"关键工具步骤"那套（用户未要求保留）。

### 3.1 前置条件与 skip 语义

两种 skip 语义**严格区分**：

| skip 原因 | 算指标 | 记快照(by_agent) | 扣分 | score |
|:--|:--|:--|:--|:--|
| 产物不完整 (`artifact_incomplete`) | 否 | 否 | 否 | 100 |
| 无基线文件 (`no_baseline`) | 是 | 是 | 否 | 100 |

- 产物不完整：`MetricDeltaScorer` **彻底不碰**——不读 trace 指标、不写 by_agent 快照、不扣分。直接返回 `score=100, skipped=true, reason="artifact_incomplete"`。
- 产物完整但无基线文件：算指标、写 by_agent 快照到 score.yaml（满足"必须记录"硬要求），但 A/B 区都不扣分。`skipped=true, reason="no_baseline"`。
- 产物完整且有基线：A 区逐项比、B 区绝对判，正常扣分。`skipped=false`。

### 3.2 A 区：相对基线的指标（by_agent 层）

六项指标在 **by_agent 每个有该指标的 agent** 上逐项对比。仅 by_agent 层扣分，session 层只汇总不扣。

| 指标 | 对比口径 | 扣分条件 | 阈值 key |
|:--|:--|:--|:--|
| `total_tokens` | actual / base | > 1.5× | token_overage |
| `total_duration_ms` | actual / base | > 1.5× | duration_overage |
| `tool_call_count` | actual / base | > 1.5× | toolcall_overage |
| `tool_error_rate` | actual - base | 绝对差 > 0.2 | errorrate_overage |
| `cache_hit_rate` | actual - base | 比基线低 > 0.15 | cachehit_overage |
| `graph_query_count` | actual / base | > 1.5× | graphquery_overage |

- **基线=0 或该 agent 在基线中不存在 → 该单项跳过不扣分**（统一规则）。
- 每项一次违规扣对应阈值（默认 10），分 agent 记 deduction。
- 例：`lead.total_tokens` 超 1.5× 扣 10；`graph_agent.tool_call_count` 超 1.5× 再扣 10；各自独立。

### 3.3 B 区：绝对判定（与基线无关）

| 指标 | 判定 | 扣分 |
|:--|:--|:--|
| `graph_dryrun_count` | 本次 by_agent.graph_agent.graph_dryrun_count == 0 | 扣 `dryrun_missing`（默认 10） |

- 仅在 §3.1 "产物完整 + 有基线" 时才判 B 区（无基线全跳过）。
- 调过 ≥1 次 → 不扣。

### 3.4 报告字段

```yaml
metric_delta:
  score: 70
  skipped: false
  skip_reason: ""              # "" | "artifact_incomplete" | "no_baseline"
  checks:                      # A 区 by_agent 逐项（仅产物完整时填）
    lead.total_tokens: { actual: 12000, base: 7000, ratio: 1.71, passed: false, deduct: 10 }
    lead.tool_error_rate: { actual: 0.3, base: 0.05, diff: 0.25, passed: false, deduct: 10 }
    plan_agent.cache_hit_rate: { actual: 0.4, base: 0.6, diff: -0.2, passed: false, deduct: 10 }
    # 基线=0 / agent 不存在 → 不出现，或 passed=true, deduct=0, reason=skipped_baseline_zero
  dryrun_check:                # B 区
    called: true
    count: 2
    passed: true
    deduct: 0
  by_agent:                    # 快照（产物完整时必填，含无基线）
    lead: { total_tokens: 12000, ... graph_dryrun_count: 0 }
    plan_agent: { ... }
    ...
```

产物不完整时 `metric_delta` 段为：

```yaml
metric_delta:
  score: 100
  skipped: true
  skip_reason: "artifact_incomplete"
  checks: {}
  by_agent: {}                 # 彻底不记
```

---

## 4. 基线采集 [eval_baseline_capture.py]，新增

### 4.1 用法

```
python eval_baseline_capture.py <run_dir> --case-id <case_id>
```

### 4.2 流程

1. 读 `<run_dir>/meta.json`，确认该 run `result==pass`；非 pass 拒绝抽取并提示。
2. 从该 run 关联的 trace session（`transcript.jsonl` 已写入 run_dir）用 `eval_trace.parse_trace_session` + `aggregate_metrics` 算出 §1 结构。
3. 写入 `evals/baselines/<case_id>/metrics.json`，结构为 `{ "session": {...}, "by_agent": {...} }`。仅存执行指标。
4. 不创建 `required_steps.json`（原 BaselineScorer 关键步骤那套废除）。
5. 幂等：重复运行覆盖。
6. `load_baseline`（eval_run.py）改为读新版 metrics.json；找不到基线文件 → 返回空 dict（触发 `no_baseline` skip）。

### 4.3 约束

- 初始 `write-ch-012` 尚无 pass run，基线在题目能稳定 pass 之后才能灌入。在此之前 `MetricDeltaScorer` 始终 `no_baseline` 跳过（不送分也不误判）。
- 基线只对应一道题，一份 metrics.json。

---

## 5. 编排与合分 [eval_run.py]

### 5.1 run_case 流程

```
[1] 产物检查 → ArtifactReport（含 complete 标志）
[2] if artifact.complete:
        MetricDeltaScorer（有基线则判分，无基线则算+记+skip）
    else:
        MetricDeltaScorer 直接 skip(artifact_incomplete)，不读 trace 指标
[3] Judge（始终跑，不依赖产物完整）
[4] compose_score + 归档
```

注：trace 解析（`parse_trace_session`）仍早于评分执行；但产物不完整时 `MetricDeltaScorer` 不调用 `aggregate_metrics`，by_agent 快照不落盘。trace 文件本身（`transcript.jsonl`/`for-judge.txt`）照常归档。

### 5.2 compose_score（最简，权重留 TODO）

用户明确"分数暂时不重要，先把指标算对并记录"。合分采用最简实现：

```python
# 暂定：产物 + Judge 各占一半，执行指标只记录不进 trial（等指标稳定后接入权重）
artifact_scaled = artifact_score          # 已 0-100
judge_scaled = judge_overall / 5 * 100
trial_score = round(0.5 * artifact_scaled + 0.5 * judge_scaled)
result = "pass" if trial_score >= PASS_THRESHOLD else "fail"
# TODO: 指标稳定后，将 metric_delta 纳入合分权重
```

`PASS_THRESHOLD = 80` 保留。`metric_delta` 段**始终写入** score.yaml（产物不全时为空 + skip_reason），满足"算出来并记录"硬要求（产物不全时 reason 明确为不记录，这是用户明确要求的两种 skip 区分之一）。

### 5.3 score.yaml 结构（变更点）

```yaml
result: pass
trial_score: 90
deterministic:
  artifact: 100
  metric_delta: 70             # 替代原 efficiency + baseline_delta 两项
  metric_delta_skipped: false
  metric_delta_skip_reason: ""
  artifact_checks:
    outline: true
    chapter: true
    actions: true
metric_delta:                   # 完整报告段（见 §3.4）
  ...
judge:
  overall: 4
  process_quality: 4
summary: <judge reason>
```

删除原 `deterministic.efficiency`、`deterministic.baseline_delta`、`efficiency_checks`、`baseline_checks`、`artifact_checks` 中的 H1-H5。

---

## 6. 测试策略

各模块单一职责，独立可测。对应 CLAUDE.md「目标驱动执行」。

| 模块 | 测试文件 | 关键用例 |
|:--|:--|:--|
| `eval_trace.py` | `tests/test_eval_trace.py`（更新） | by_agent 分桶正确；tool_error_count 真实计数（构造 is_error 块）；graph_query_count 数 send_message blocking to graph_agent；graph_dryrun_count 数 dryrun_graph_actions；基线=0 不影响计算 |
| `eval_scorers.py` | `tests/test_eval_scorers.py`（更新） | 产物三类齐全=100；缺大纲扣33；actions 全为空数组判缺；产物不完整→MetricDeltaScorer 跳过且不读指标；有基线各 agent 各项超阈值逐项扣；基线=0 跳过该项；无基线→记快照不扣分；B 区 dryrun=0 扣分、≥1 不扣；无基线 B 区也跳过 |
| `eval_baseline_capture.py` | `tests/test_eval_baseline_capture.py`（新增） | pass run 抽取写入 metrics.json；非 pass run 拒绝；幂等覆盖；结构= session+by_agent |
| `eval_run.py` | `tests/test_eval_run.py`（更新） | compose_score 新公式；产物不全的 skip 分支；score.yaml 字段；PASS_THRESHOLD 行为 |

不改动的：`eval_judge.py` 及其测试。

---

## 7. 不做的事（YAGNI 边界）

- 不引入评分器插件化框架（仅一道题，过度设计）。
- 不做结果快照对比（用户明确"不比结果"）。
- 不加"信息完整性"Judge 维度（用户明确暂不做）。
- 不动 H1-H5 判定为更多子项——而是收敛为单阈值三类。
- 不聚合多 run 中位数基线（用户选"从一次 pass run 抽取"）。
- 不把 timeline/正文语义/字数纳入对比。

## 8. 风险与回滚

- **基线缺失期**：题目稳定 pass 前所有 run 的 `metric_delta` 都 skip，trial 只受产物 + Judge 影响——与现状（baseline 空）效果相近，不会比现状更差。
- **by_agent 指标口径变化**：`aggregate_metrics` 返回结构变了，旧 `score.yaml` 不兼容。仅影响新 run，旧 run 归档只读不受影响。
- **回滚**：所有改动集中在 4 个 eval 文件 + 1 新文件 + 测试 + meta.yaml，单 commit 可 revert。

## 9. 实现顺序建议（交 writing-plans 细化）

1. `eval_trace.py` 数据层（含死代码修复 + 两个新计数）→ 测过
2. `ArtifactScorer` 收敛 + `complete` 标志 → 测过
3. `MetricDeltaScorer`（A 区 + B 区 + 两 skip 语义）→ 测过
4. `eval_baseline_capture.py` → 测过
5. `eval_run.py` 编排与合分 + meta.yaml 阈值 + score.yaml → 端到端跑一次旧 run 验证字段