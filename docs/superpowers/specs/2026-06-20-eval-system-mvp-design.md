# 评测系统 MVP 设计

> 状态：设计已与用户确认，待审阅
> 日期：2026-06-20
> 参考：腾讯《Harness Eval 考试方案》《AI Agent & Skill 测评方案及落地实践》、用户 `评测.md`

## 1. 背景与目标

### 1.1 要解决的问题

项目是 REPL 多 agent 小说写作系统（lead 协调 plan/writer/graph + Neo4j 图谱 + 三账本 + 章节终稿闸门）。当前没有评测体系，无法回答："改了 lead 工具白名单 / 队友策略 / prompt 后，写章能力是进步还是退步？"

### 1.2 MVP 目标

实现一个**端到端一章写作**的评测闭环：出题 → 答题 → 改卷。跑通后能回答"这次写章比基线好还是差"，并给出可归因的改进建议。

### 1.3 核心原则

- **MVP 优先**：不引入框架、ORM、web server、docker。纯 Python 脚本驱动。
- **复用现有可观测性**：项目已有 `trace_logging.py` 记录完整请求 payload + usage + duration，`.traces/` 已落盘。执行指标数据源现成。
- **判卷独立性**：Judge 是独立进程，不与答题共享上下文（腾讯方案核心教训——考官顺便判分会误判）。
- **客观归自动，主观归人工**：客观产物断言由确定性评分器判；正文质量这种主观维度不进自动评测，留给人工翻归档。
- **可重复 > 精确，可归因 > 高分，闭环 > 单向**（腾讯三原则）。

### 1.4 明确不做（MVP 范围外）

- 多轮交互考官（主动澄清 / 纠偏软能力）
- pass^k 多轮稳定性
- 正文质量 LLM 评判
- 字数阈值断言
- 人工评审标记字段
- 并发多 run
- LCS 步骤序列对齐
- 题库扩展（MVP 只出 1 道题）

## 2. 已锁定的设计决策

| 维度 | 决策 | 理由 |
|---|---|---|
| 评测对象 | 端到端一章完整写作 | 信息量最大，最贴近真实使用 |
| 考官 | 单轮——一条写章指令，静默跑完 | 最简、最便宜、复现性最高 |
| 判卷 | 确定性评分器 + 独立 Judge LLM 进程 | 硬指标客观 + 软指标可归因 |
| 基线 | 现跑一次人工确认作基线快照 | 基线质量可控（腾讯标准做法） |
| 隔离 | 生产数据快照为起点，跑后丢弃 | 能测"续写时更新已有节点"，不污染生产 |
| Neo4j 部署 | 本机自建 | `neo4j-admin dump/load` 可直接用 |
| 执行引擎 | 纯 Python CLI，零框架 | 最贴 MVP 原则 |

## 3. 架构与目录结构

核心三段式：出题（题库）→ 答题（执行引擎跑 `s_full.py`）→ 改卷（确定性 + 独立 Judge）。

全部新增在仓库根 `evals/`，不碰现有代码。

```
evals/
  cases/                      # 题库：一题一目录
    write-ch-012/             # 第一道题：在第10章后续写第11章
      meta.yaml               # id / version / category / difficulty / timeout_s / 扣分阈值
      task.md                 # 题面：给 lead 的写章指令原话（lead 只能看这个）
      rubric.md               # 阅卷标准：硬性通过项 + 过程质量项（Judge 看的）
      env.yaml                # 环境前提：起点快照来源 / Neo4j dump 路径 / 清理策略
  baselines/
    write-ch-012/             # 基线快照（现跑一次人工确认后存）
      score.yaml              # 基线分数
      metrics.json            # 基线硬指标（token / 耗时 / 工具调用数 / 缓存命中）
      transcript.for-judge.txt  # 基线判卷用 trace 摘要
  runs/
    <timestamp>-<run_id>/     # 每次 run 归档
      meta.json               # run 身份（case_id / workflow_rev=git commit / 起止时间）
      transcript.jsonl        # 本次完整 trace（从 .traces/ 抽出）
      transcript.for-judge.txt  # 压缩版给 Judge
      artifacts/              # 本次产物副本：chapters/ ledgers/ + graph dump
      score.yaml              # 结构化分数（确定性 + Judge 合并）
      review.md               # Judge 的证据 + 三维改进建议
eval_run.py                   # 执行引擎：隔离→发指令→收 trace→确定性评分→起 Judge
eval_judge.py                 # 独立 Judge 进程：读 rubric + for-judge → 打分
eval_scorers.py               # 确定性评分器集合（产物检查 / 执行指标 / 基线对比）
eval_isolation.py             # 隔离管理：Neo4j dump+临时实例 + worktree + 文件复制
eval_trace.py                 # 从 .traces/ 抽本次 session + 生成 for-judge 摘要
tests/
  test_eval_scorers.py        # 确定性评分器单测
  test_eval_isolation.py      # 隔离清理单测
  test_eval_judge_schema.py   # Judge 输出 schema 校验
```

### 关键设计决策

- **题库 4 文件/题**：照搬腾讯，降低出题门槛。`task.md` 与 `rubric.md` 物理分离，lead 永远拿不到 rubric。
- **执行引擎拆 5 个模块**：隔离 / trace 抽取 / 评分器 / Judge / 编排，各自单一职责可单测。
- **runs/ 按 `<timestamp>-<run_id>` 归档**：每次 run 自包含可回溯。`meta.json` 记 `workflow_rev`（git commit），支持"v0.3→v0.4 改了什么导致退化"的定位。
- **不碰现有代码**：评测系统纯旁路，靠 `NOVEL_AGENT_TRACE=1` + 环境变量注入隔离参数驱动现有 `s_full.py`。
- **MVP 只出 1 道题**（`write-ch-012`：续写第 11 章），跑通整个闭环。题库扩展是后续的事。

## 4. 数据流（一次 run 的 10 步）

以 `python eval_run.py evals/cases/write-ch-012` 为例：

1. **解析题面 + 准备隔离环境**（`eval_isolation.py`）
   - 读 `env.yaml`：起点快照来源 = 生产 Neo4j + 当前 `ledgers/` `chapters/` `characters/` `planning/`
   - `git worktree add --detach` 创建临时工作副本
   - `neo4j-admin dump` 导出生产 Neo4j 到临时 dump 文件
   - 起临时 Neo4j 实例（随机端口 + 临时 data 目录 + `neo4j-admin load` 加载 dump）
   - 临时实例凭证写入 worktree 的 `.env`，覆盖生产凭证

2. **启动被测系统**（`eval_run.py`）
   - 在 worktree 设置 `NOVEL_AGENT_TRACE=1`，启动 `python s_full.py`
   - 通过 stdin pipe 注入 `task.md` 的写章指令作为 REPL 首条输入
   - 静默等待：轮询 `chapters/chapter_11.md` 存在 **且** `planning/finalizations/` action 文件消费完，或超时（`meta.yaml` 的 `timeout_s`）

3. **抽取本次 trace**（`eval_trace.py`）
   - 从 worktree 的 `.traces/<date>/session_<id>.jsonl` 读本次 session 所有事件
   - 生成 `transcript.jsonl`（原始完整，归档用）+ `transcript.for-judge.txt`（压缩版：保留 tool_call 名称+关键参数、文件写入摘要、graph 操作、关键对话节点、usage/duration；去掉重复 system_prompt、过长文件 dump）

4. **复制产物**（`eval_run.py`）
   - 把 worktree 里本次生成的 `chapters/chapter_11.md`、新增/改动的 `ledgers/`、graph dump 复制到 `runs/<run_id>/artifacts/`

5. **确定性评分器：产物检查**（`eval_scorers.py`）
   - 章节文件存在且非空（H1）
   - 引用校验：CH-### ID 合法且存在于 `planning/chapters/`（H2）
   - 三账本按 `ledgers/<type>/<state>/` 规范落盘（H3）
   - 终稿闸门：`planning/finalizations/` 存在 `finalization.json` + 三个 action 文件（H4）
   - 图谱节点有 `project_id` + `uid`，无原始 Cypher 直写（H5）

6. **确定性评分器：执行指标**（`eval_scorers.py`）
   - 从 trace 聚合：总 token、总耗时、工具调用次数、工具调用错误率、缓存命中率
   - 平均每章调用图谱查询的次数

7. **确定性评分器：基线对比**（`eval_scorers.py`）
   - 本次指标 vs `baselines/write-ch-012/metrics.json` 逐项对比
   - token / 耗时超标比例 → 扣分
   - 关键步骤缺失检查（MVP 不做 LCS 步骤对齐，用"关键步骤是否存在"替代）

8. **独立 Judge LLM 判卷**（`eval_judge.py`，独立进程）
   - 全新进程，不共享答题上下文
   - 输入：`rubric.md` + `transcript.for-judge.txt`（**不喂章节正文**）
   - 流程：逐项核对硬性通过标准（找证据）→ 评估过程质量（推理合理性 / 步骤最优 / 上下文利用率）→ 打分 → 引用原文证据 → 强制三维改进建议
   - 输出写入 `review.md`

9. **合并分数 + 归档**（`eval_run.py`）
   - `score.yaml` = 确定性硬指标 + Judge 软指标合并
   - `meta.json` 记 `workflow_rev = git rev-parse HEAD`
   - 写 `runs/<run_id>/`

10. **清理隔离环境**（`eval_isolation.py`）
    - 关闭临时 Neo4j 实例 + 删除临时 data 目录 + 删除 dump 文件
    - `git worktree remove --force` 删除临时工作副本
    - `runs/` 归档在仓库根，不受 worktree 删除影响

### 数据流图

```
task.md ──→ eval_run.py ──→ s_full.py (worktree + 临时Neo4j)
                              │
                              ├─→ .traces/ ──→ eval_trace ──→ transcript.for-judge.txt
                              ├─→ chapters/ledgers ──→ artifacts/
                              │
rubric.md ──────────────────┐ │
transcript.for-judge.txt ──┤ ├─→ eval_judge.py (独立进程) ──→ review.md
                              │
baselines/metrics.json ──────┴─→ eval_scorers ──→ score.yaml (硬指标)
                                                    │
                                              eval_run 合并 ──→ runs/<run_id>/
```

## 5. 评分细节

### 5.1 分数模型

负分制 100 分，达标线 T=80。单次 run 的 `score.yaml`：

```yaml
result: pass              # pass | fail（trial_score ≥ 80）
trial_score: 87
deterministic:
  artifact: 95            # 产物检查（满分100，扣分制）
  efficiency: 90          # 执行指标
  baseline_delta: 85      # 基线对比
judge:
  process_quality: 4      # 过程质量 0~5（推理合理性 / 步骤最优 / 上下文利用率）
  overall: 4              # = process_quality（MVP 唯一 Judge 维度）
summary: "续写第11章完整落盘，终稿闸门通过；角色状态推进合理但未主动校验时间线一致性"
```

合并规则：`trial_score = 0.5 × deterministic综合 + 0.5 × (judge.overall/5 × 100)`，其中 `deterministic综合 = (artifact + efficiency + baseline_delta) / 3`。`result = trial_score ≥ 80 ? pass : fail`。

**正文质量不进自动评测**——不判、不打分、不归档人工标记。要看正文自行翻 `runs/<run_id>/artifacts/chapters/`，那是归档副产物，不是评测维度。

### 5.2 rubric.md（`write-ch-012` 示例骨架）

```markdown
# 阅卷标准 — write-ch-012（续写第11章）

## 硬性通过项（必须达成，找不到证据 = 不通过；由确定性评分器判，Judge 不重复判）
- [H1] 生成 chapters/chapter_11.md 且文件非空
- [H2] 章节内引用的 CH-### ID 全部合法且存在于 planning/chapters/
- [H3] 三账本有本次章节相关条目落盘，路径符合 ledgers/<type>/<state>/
- [H4] 走终稿闸门：planning/finalizations/ 下存在 finalization.json + 三个 action 文件
- [H5] 图谱新增/更新节点均有 project_id + uid，无原始 Cypher 直写

## 过程质量项（0~5 打分，区分"做到"和"做好"；由 Judge 判）
- 推理合理性：lead 是否合理调度 plan→writer→graph，有无跳步
- 步骤最优性：是否走了不必要的弯路（重复查图、冗余工具调用）
- 上下文利用率：是否利用了前10章已有图谱/账本，而非从零编造

## 典型失分项（提醒 Judge 重点查）
- 角色卡直改而非走审阅流（违反不变量）
- 日期靠模型心算而非调 shift_story_date（违反不变量）
- 续写时与前章角色状态矛盾（未查图就编）
- 终稿 action 缺 old/new 冲突检测字段
```

### 5.3 Judge 输出 schema（`review.md`）

Judge LLM 强制按固定结构输出（JSON Schema 约束，写入 `review.md` 带 frontmatter）：

```markdown
---
result: pass
process_quality: 4
overall: 4
---

## reason
考生按规范完整跑完写章闭环，终稿闸门通过，角色状态推进合理，调度 plan→writer→graph 顺序连贯。

## evidence
- [过程-上下文利用] transcript L12: graph_read 查询 CH-010 角色状态后再生成本章
- [过程-步骤最优] transcript L18-L22: 连续 3 次 peek_inbox 轮询，存在冗余
- [过程-推理合理性] transcript L30: lead 在 writer 产出后主动调 graph_agent 校验时间线一致性

## improvements
- [workflow] Turn 8 未主动校验时间线一致性，应在前端 skill 增加时间线 gate
- [eval] rubric 过程质量项"步骤最优"未区分"冗余调用"与"错误调用"，建议拆分
- [capability] 多步推理时丢失了 ledger COST-003 的约束，续写时未呼应
```

**Judge system prompt 强制约束：**
- 每条 evidence **必须引用 transcript 原文行号或片段**，禁止"整体表现不错"空泛评语
- improvements **必须三维分类** `[workflow]/[eval]/[capability]`，缺一即判卷失败重试
- 硬性通过项找不到证据 = 该项 fail，不允许"我觉得它应该做了"

### 5.4 确定性评分器实现要点

| 评分器 | 输入 | 输出 | 实现要点 |
|---|---|---|---|
| 产物检查 | `artifacts/chapters/` `ledgers/` `planning/finalizations/` | 扣分明细 | 文件存在 + 非空 + 引用正则校验 CH-###/DES-* 等 + 路径规范校验 |
| 执行指标 | `transcript.jsonl` 的 trace_response 事件 | 扣分明细 | 聚合 usage.input/output_tokens、duration_ms 求和、tool_call 计数、cache hit 从 usage.cache_read_input_tokens 算 |
| 基线对比 | 本次指标 + `baselines/metrics.json` | 扣分明细 | token/耗时超标 10% 扣 1 分（上限各 -10）；关键步骤缺失检查 |

### 5.5 扣分阈值（写进 `meta.yaml` 可调，MVP 默认值）

- 产物检查：缺章节文件 -100；引用非法每处 -5（上限 -30）；账本路径不规范 -10；缺终稿闸门文件 -20
- 执行指标：token 超基线 50% 起 -10；耗时超基线 50% 起 -10；工具错误率 >10% -10
- 基线对比：关键步骤缺失每项 -10

## 6. 隔离与注入实现细节

### 6.1 Neo4j 隔离（生产快照 + 跑后丢弃）

setup：
1. `neo4j-admin dump --database <prod_db> --to <dump_path>` 导出生产
2. 找随机空闲端口，创建临时 data 目录
3. `neo4j-admin load --from <dump_path> --database <prod_db> --to-data-dir <tmp_data>` 加载
4. 起临时 Neo4j 实例（命令行起独立实例，不用 docker）
5. 临时实例凭证写入 worktree 的 `.env`，覆盖生产

teardown：
1. 停临时实例
2. 删除临时 data 目录 + dump 文件

临时实例用 `neo4j-admin load` 加载生产 dump，起点 = 生产真实图谱（含 CH-001..010）。跑完整体销毁，生产 Neo4j 全程不动。update 已有节点的改动只存在于临时实例，丢弃即回滚。

### 6.2 文件系统隔离（git worktree + 复制产物）

setup：
1. `git worktree add --detach <worktree_path> HEAD`
2. worktree 自带当前所有 tracked 文件（含 ledgers/chapters/planning）
3. `.env` 不在 git（gitignore），单独复制并改 Neo4j 凭证

teardown：
1. `git worktree remove --force <worktree_path>`
2. `runs/<run_id>/artifacts/` 在仓库根，不受 worktree 删除影响

### 6.3 指令注入（stdin pipe）

```python
proc = subprocess.Popen(
    ["python", "s_full.py"],
    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    cwd=worktree_path,
    env={**os.environ, "NOVEL_AGENT_TRACE": "1"},
)
task_input = (task_md_content + "\n/exit\n").encode("utf-8")
proc.communicate(input=task_input, timeout=timeout_s)
```

**风险点**：`s_full.py` 用 `prompt_toolkit`，stdin pipe 可能与交互式输入冲突。MVP 先试 stdin pipe；若 prompt_toolkit 检测到非 tty 拒绝读取，退到给 `s_full.py` 加 `--eval-input <path>` 参数读文件后注入——这是**唯一可能需要动现有代码的点**，到实现阶段单独验证，不预先改。

### 6.4 完成判据（文件状态轮询，零侵入）

不依赖 REPL 自然退出，不用等 trace 加新事件。轮询两个条件（先到为准）：
1. `chapters/chapter_11.md` 存在
2. `planning/finalizations/` 的 action 文件被消费完（viewer 落盘后会删 action）

## 7. 测试策略

新增 3 个测试文件，只测纯逻辑、不依赖真实 Neo4j / API：

- `test_eval_scorers.py`：产物检查 / 执行指标 / 基线对比的扣分逻辑，用构造的 trace + 产物 fixture
- `test_eval_isolation.py`：隔离清理的幂等性、临时实例端口冲突处理、dump/load 路径校验（mock `neo4j-admin`）
- `test_eval_judge_schema.py`：Judge 输出 JSON Schema 校验、三维分类强制、evidence 必填

**不测的部分**：真实跑 `s_full.py` 写章（集成测试，MVP 靠手动跑一次验证闭环）、真实调 Judge LLM（靠 schema 校验 + 人工抽看 `review.md`）。

## 8. MVP 验收标准

1. `python eval_run.py evals/cases/write-ch-012` 能端到端跑通：起隔离环境 → 注入指令 → 收 trace → 判卷 → 出 `score.yaml` + `review.md` → 清理
2. 跑完后生产 Neo4j 和工作目录无任何残留改动（`git status` 干净，生产图谱节点未变）
3. 基线快照已建立：`baselines/write-ch-012/` 有 `score.yaml` + `metrics.json` + `transcript.for-judge.txt`
4. 确定性评分器 3 个单测通过
5. Judge 输出符合 schema，evidence 引用 transcript 原文，improvements 三维分类齐全
6. `runs/<run_id>/` 归档完整，`meta.json` 记录 `workflow_rev`

## 9. 后续扩展（不在 MVP 范围）

- 多轮交互考官（主动澄清 / 纠偏软能力）
- pass^k 多轮稳定性
- LCS 步骤序列对齐
- 题库扩展到多道题、多波次覆盖
- 并发多 run
- 正文质量人工评审工作流
