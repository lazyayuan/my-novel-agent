# 设计：writer_agent 试落盘自检（trial finalize）

- 日期：2026-06-22
- 状态：Draft（待用户审核）
- 范围：writer_agent 写完 ledger / card actions 后，自动在隔离临时区真跑一遍 apply，把报告追加到 write_file 返回值，writer 据报告自修复重试到通过。

## 1. 背景与问题

writer_agent 当前的终稿草案流程（见 [writer_agent.md](prompts/agents/writer_agent.md) 步骤 8–13）：

1. 调 `get_ledger_brief` / `read_file` 读取现状
2. 撰写 `ledger_actions` 与 `card_actions`
3. 用 `write_file` 写入 `planning/finalizations/ledger_actions.json` 和 `planning/finalizations/card_actions.json`
4. `send_message` 通知 lead

问题：写完 actions 草案后 **writer 不做任何自检**。action 的形状错误、`old` 与磁盘不符（stale）、引用不存在的 ledger/card ID、归档原因非法等问题，要到用户在 viewer 里逐条审阅或运行 `/finalize_apply` 时才暴露。此时章节已经推进，回溯成本高；用户本可在更早环节被省掉的人工审阅负担被推后了。

## 2. 目标与非目标

### 目标

- writer_agent 写入 `ledger_actions.json` / `card_actions.json` 后**自动**在隔离临时区真跑一遍 `update_ledgers` / `update_character_cards`。
- 报告追加到 `write_file` 返回值，writer 立即可见。
- 报告 FAIL 时 writer 据错误定位到具体 action 自修复、重写、重试，直到 PASS 才通知 lead。
- 临时区与真实 WORKDIR 物理隔离，apply 中途崩溃不污染真实账本/角色卡。

### 非目标

- **不动 `get_ledger_brief`**。本次只做试落盘；`get_ledger_brief` 的去留留待后续单独讨论。它返回的聚合摘要（跨 ledger 分组 + fuse warnings）目前与试落盘互补，保持原状。
- **不覆盖 graph_actions**。graph_agent 另有 `graph_dryrun.py`（库函数+测试，尚未接工具表），本次不涉及。
- **不改动工具表 / 权限模型 / 落盘审阅流程**。试落盘只读 actions + 复制两个子树到临时区跑 apply，不新增 agent 工具，不改 `config/permissions.json`，不改 `chapter_finalization.py` / `finalization_http_proxy.py`。
- **不阻断 write_file 本身**。试落盘在文件已落盘后跑，只给反馈，不拦截写入。

## 3. 现状调研

### 3.1 已有的"不写盘校验"基建

- [novel_ledgers.py](novel_ledgers.py) `validate_ledger_updates(root, chapter_id, actions)`：纯校验，返回 `{ok, planned, created_ids, warnings, errors}`，不写文件。
- [character_cards.py](character_cards.py) `validate_character_card_updates(workdir, chapter_id, actions)`：同上。已作为工具 `validate_character_card_updates` 注册，但 **writer_agent 工具列表里没有它**（见 [teammate_policy.py:31-53](teammate_policy.py)），实际用不到。
- [novel_ledgers.py](novel_ledgers.py) `update_ledgers(root, chapter_id, actions)` 内部已有 staging：先写 `root/.tmp_ledger_apply/` 再删，确保渲染可写后再动真实文件。
- [graph_dryrun.py](graph_dryrun.py) `dryrun_graph_actions(store, actions)`：显式事务回滚的图谱试执行，有测试，但**未接入任何 agent 工具表**。

这些"纯校验"路径能拦住 action 形状/冲突错误，但拦不住**落盘期**才暴露的问题（dump 渲染异常、文件移动、归档路径冲突）。本设计走"真临时落盘"以覆盖这类错误。

### 3.2 错误已带 action 索引

`_plan_ledger_updates` / `_plan_character_card_updates` 校验失败时抛 `ValueError(f"Action {index} ...")`（见 [novel_ledgers.py:432-457](novel_ledgers.py)、[character_cards.py:186-200](character_cards.py)），错误信息能定位到具体 action。但 `_plan_*` 遇错即 raise，**只报第一条**——本设计在 trial 模块内做"逐 action 聚合错误"以让 writer 一次修完。

### 3.3 触发点：队友工具调用路径

关键事实：现有的 `HookManager`（[hook_runtime.py](hook_runtime.py)）只跑外部 shell 命令，且 PostToolUse hook **只在 lead 的工具循环**（[s_full.py:4419](s_full.py)）里执行。**队友的工具循环不走 hook**。

队友侧 write_file 的唯一入口是 [s_full.py:2396](s_full.py) `_write_file_for_member` → `run_write(path, content, role=name)`，由 [s_full.py:2445](s_full.py) `_dispatch_tool` 在 `tool_name == "write_file"` 时调用。

因此正确的触发实现是：**在 `_write_file_for_member` 里做识别 + trial + 报告追加**，纯 Python，不碰外部 shell hook，不在队友循环新增 hook 框架。这比挂 PostToolUse hook 更简单、更可控。

### 3.4 writer_agent 权限

writer_agent 可写路径：`chapters/`、`planning/finalizations/`（见 [config/permissions.json:34-39](config/permissions.json)）。写两个 action 文件本就在权限内，无需新增。

## 4. 设计

### 4.1 触发机制

在 `_write_file_for_member(name, path, content)` 落盘成功后追加触发逻辑（不新建 hook 框架）：

**触发条件**（全满足）：

- `name == "writer_agent"`
- `path` 精确匹配 `planning/finalizations/ledger_actions.json` 或 `planning/finalizations/card_actions.json`（exact，不做前缀通配，避免误触同名文件）
- `run_write` 返回成功（非 `Error: ...`）

**不触发**：写 `chapters/`、写其它任何路径、write 失败、非 writer_agent 角色。

触发时执行 `trial_apply`，把报告追加到 `run_write` 返回字符串末尾。

### 4.2 试落盘执行体：新模块 `finalization_trial.py`

纯函数模块，不依赖工具系统，可单测。核心函数：

```python
def trial_apply(
    workdir: Path,
    ledger_root: Path,
    chapter_id: str,
    domain: str,            # "ledger" | "cards"
    actions: list[dict],
) -> dict:
    """在隔离临时区真跑一遍 update_ledgers / update_character_cards。

    返回 {ok, applied, created_ids, warnings, errors, file_diff}。
    临时区在系统 tempdir，函数返回前删除。
    """
```

**流程**：

1. `tmp = tempfile.mkdtemp(prefix="novel_trial_")`。
2. 复制真实 `ledgers/` 树 → `tmp/ledgers/`；复制真实 `characters/base/` → `tmp/characters/base/`。使用 `shutil.copytree`，源目录只读。
3. 按 `domain` 调用：
   - `ledger` → `update_ledgers(tmp / "ledgers", chapter_id, actions)`
   - `cards` → `update_character_cards(tmp, chapter_id, actions)`（该函数以 `workdir / characters/base` 定位，传 `tmp` 作 workdir）
4. 产 `file_diff`：对比 `tmp/ledgers` vs 真实 `ledgers/`、`tmp/characters/base` vs 真实 `characters/base/`，列出**文件级**新增（`+`）/删除（`-`）/修改（`M`）的相对路径清单。只列路径与状态标记，不读正文、不做 line diff。
5. `try/finally` 中 `shutil.rmtree(tmp, ignore_errors=True)`。
6. 返回报告 dict。

**错误聚合**：现有 `_plan_ledger_updates` / `_plan_character_card_updates` 遇错即 raise、只报第一条。为让 writer 一次修完所有错误，trial 模块内改为**逐条校验**：复用 `validate_action` / `validate_add_action` / `validate_non_add_action` / `_check_ledger_conflict`（ledger）与 `_validate_content`（cards）这些单条校验函数，对每条 action 单独 try/except，收集所有 `Action {index} ...` 错误。aggregation 在 trial 模块内完成，不改动现有 `update_ledgers` / `update_character_cards` / `validate_*` 的签名与整批行为。

**隔离保证**：

- apply 拿到的是 `tmp` 下 root/workdir，物理上无法写到真实 WORKDIR。
- 临时区在系统 tempdir（Windows `%TEMP%`），不在 WORKDIR 内，permissions 的 `rel_path` 检查不触及。
- hook 层 / `_write_file_for_member` 代码属于宿主内部，调领域函数不经 permission gate。
- `try/finally` 保证异常路径下 tmp 也被清理，不残留。

### 4.3 报告注入 write_file 返回值

`_write_file_for_member` 在 `run_write` 成功后，识别触发条件 → 解析刚写入文件 `actions` → 调 `trial_apply` → 格式化报告追加到返回值。

**报告格式**（紧凑 Markdown，可读，带 action 索引）：

```
<Wrote N bytes to planning/finalizations/ledger_actions.json>

--- Trial Apply (domain=ledger, CH-002) ---
status: FAIL
applied: []
created_ids: {0: DES-003}
warnings:
  - archive DES-001 后无新 desire 接住张力
errors:
  - Action 2 stale: note changed since draft was generated
  - Action 4 update references missing ledger: COST-009
file_diff:
  + ledgers/desire/active/DES-003.md
  M ledgers/cost/active/COST-004.md
  - ledgers/info_gap/locked/INFO-001.md
----------------------------------------
```

- `status`：`PASS`（无 errors 且 apply 未抛异常）/ `FAIL`。
- `applied` / `created_ids` / `warnings` / `errors` 转发自 trial 报告。
- `errors` 带 `Action {index}` 前缀，writer 直定位。
- PASS 时报告也很短（`status: PASS` + `file_diff`），让 writer 确认可通知 lead。

**长度约束**：报告上限 ~2000 字符。超出时 `errors` / `file_diff` 截断并附 `... (truncated, N more)`，避免 write_file 返回值膨胀污染 writer 上下文。

**chapter_id 来源**：读 `planning/finalizations/finalization.json` 的 `chapter_id`（与 [finalization_http_proxy.py:73-82](finalization_http_proxy.py) 现有逻辑一致），缺省 `CH-000`。

### 4.4 writer_agent 自修复闭环

writer_agent 写 actions → write_file 返回值含 Trial Apply 报告：

- **PASS** → writer 按**现有流程**自行 `send_message` 通知 lead。试落盘不代发消息。
- **FAIL** → writer 据报告中 `Action {i}` 错误修正对应 action → 重新 `write_file` 覆写同一文件 → 自动再触发试落盘 → 循环到 PASS。

闭环在 writer 内部，无需 lead 或人工介入。

### 4.5 权限与安全边界

- **不新增 agent 工具，不改 `config/permissions.json`**。
- `_write_file_for_member` 里的触发逻辑属宿主内部代码，不经 permission gate；permissions 模型仍只管 agent 调工具的读写路径。
- 临时区在系统 tempdir，permissions 的 `rel_path` 检查不触及。
- apply 全程只拿临时 root/workdir，不可能误写真实 WORKDIR。
- 复制源（`ledgers/`、`characters/base/`）只读，trial 全程不打开真实 WORKDIR 写句柄。
- 并发/残留：每次 trial 用唯一 `mkdtemp` 目录，`try/finally` 必删。

## 5. 改动清单

| 文件 | 改动 | 内容 |
|---|---|---|
| `finalization_trial.py` | **新建** | `trial_apply(workdir, ledger_root, chapter_id, domain, actions)` 纯函数 + 逐 action 错误聚合 + 文件级 `file_diff` + 临时区清理 |
| `s_full.py` | 修改 | `_write_file_for_member`：识别 writer_agent 写两个 action 文件 → 解析 actions → 调 `trial_apply` → 格式化报告追加到返回值（含 ~2000 字符截断） |
| `prompts/agents/writer_agent.md` | 修改 | 步骤 10 / 13 后加说明：写入 actions 文件后返回值会附 `--- Trial Apply ---` 报告；FAIL 据 `Action {i}` 错误修正重写，PASS 后再通知 lead |
| `prompts/sections/update_ledgers.md` | 修改 | 同步说明试落盘自检环节 |
| `prompts/sections/update_characters.md` | 修改 | 同步说明试落盘自检环节 |

**不改动**：`teammate_policy.py`、`config/permissions.json`、`chapter_finalization.py`、`finalization_http_proxy.py`、`get_ledger_brief` 相关代码、`s_full.py` 工具表与 `TOOLS` schema。

## 6. 测试

### 6.1 新增 `tests/test_finalization_trial.py`

- `trial_apply` ledger 域 PASS：add + update + archive 全成功，`file_diff` 正确（新增 / 修改 / 删除三类标记）
- `trial_apply` ledger 域 FAIL：stale `old`、引用缺失 ID、非法 `archive_reason`，错误**全部聚合**到 `errors`
- `trial_apply` cards 域 PASS：add 新卡 + update 已有卡
- `trial_apply` cards 域 FAIL：update 不存在的 cid、add 已存在的 cid
- **隔离不变**：trial 后真实 `ledgers/` 与 `characters/base/` 文件内容/mtime 不变
- **异常清理**：apply 抛异常时 `tmp` 仍被 rmtree
- **逐 action 聚合**：3 条 actions 第 1、3 条都错，报告里两条错误都出现
- **空 actions**：传入 `[]`，`status: PASS`，`applied: []`，`file_diff` 为空

### 6.2 扩展 `tests/test_hook_runtime.py` / 队友工具测试

- writer_agent 经 `_write_file_for_member` 写 `ledger_actions.json`：返回值含 `--- Trial Apply ---` 段
- writer_agent 经 `_write_file_for_member` 写 `card_actions.json`：同上
- writer_agent 写 `chapters/CH-002.md`：不触发，返回值无 Trial 段
- 非 writer_agent 角色（plan_agent）写 `ledger_actions.json`：不触发
- write 失败（路径越权）：返回 `Error: ...`，不触发 trial

### 6.3 回归

按 [CLAUDE.md](CLAUDE.md)，改 `s_full.py` 队友路径与新增 trial 模块跑：

```powershell
python -m unittest tests.test_finalization_trial -v
python -m unittest tests.test_teammate_policy -v
python -m unittest tests.test_lead_tool_wiring -v
python -m unittest tests.test_chapter_finalization -v
python -m unittest tests.test_hook_runtime -v
python -m unittest tests.test_permissions -v
```

## 7. 风险

- **逐 action 聚合与现有 `_plan_ledger_updates` 语义差异**：trial 里逐条校验需复用 `validate_action` / `validate_add_action` / `validate_non_add_action` / `_check_ledger_conflict` 这些单条函数，而非整批 `_plan_ledger_updates`。要注意"add 预占 ID"的 `reserved` 逻辑在逐条模式下需要复刻，否则多条同类型 add 的 ID 分配会与真实 apply 不一致。这点在实现计划里要专门处测试覆盖。
- **`file_diff` 误报**：复制阶段若 `ledgers/` 或 `characters/base/` 不存在（首次运行，无任何 ledger），`copytree` 需 `dirs_exist_ok=True` 或先建空目录，否则抛异常。trial 要处理"源目录缺失"的退化情形。
- **报告膨胀**：长 `errors` 列表仍可能逼近 2000 字符上限被截断，writer 可能漏看被截断的错误。截断时附 `(truncated, N more)` 计数，并在 prompt 里提示 writer 关注计数。

## 8. 不在本设计内（后续可单独讨论）

- `get_ledger_brief` 是否取消（本次明确保留）
- `graph_dryrun.py` 接入 graph_agent 工具表
- 试落盘扩展到 `graph_actions` 域
- PASS 后系统代发 inbox 给 lead（本次明确保持 writer 自行通知）