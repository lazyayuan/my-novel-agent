# 统一权限模型设计

- 日期：2026-06-22
- 状态：设计已确认，待写实现计划
- 范围：替换现有 `write_roots`（角色级写白名单）与 `file_source_rules` + `read_file_sources.md`（全局读白名单），收敛为单一 `config/permissions.json` 配置 + 单一求值路径，覆盖读/写、allow/deny、全局/角色四维。

## 背景与动机

当前权限模型有三个痛点：

1. **写权限只有白名单，无 deny**。`teammate_policy.py` 的 `write_roots` 是角色级 allow 白名单（路径前缀），`can_write_path` 检查目标是否落在任一 root 下。要"禁用某路径而放开其他路径"只能反向列举所有其他路径，极难配置。
2. **读权限没有角色级配置**。读完全由 `file_source_rules.py` + `prompts/sections/read_file_sources.md` 控制，是一份全局共用白名单，无法按角色区分。
3. **全局读黑名单难配置**。例如"所有角色都不要再读大纲和当前卷纲（因为提示词里已有）"——现在只能维护全局 allow 白名单，反向表达"禁读"很笨。

此外，现状是双重校验并行：`run_write`/`run_edit`/`run_read` 在顶层调 `validate_file_source_path`（全局白名单），`_write_file_for_member` 又叠加 `can_write_path`（角色 write_roots）。两套语义不统一。

## 目标

- 一份配置（`config/permissions.json`）覆盖读/写、allow/deny、全局/角色。
- 支持"禁用某路径而放开其他"（deny）。
- 支持角色级读权限与全局读 deny。
- 统一求值路径，消除双重校验。
- 权限边界前置到 prompt（动态 section），让 agent 一开始就知道能读能写哪些路径，避免反复试错。

## 非目标

- 不引入运行时条件求值（`when: current_volume` 之类）。当前卷纲用 glob `planning/outlines/volumes/*.md` 禁所有卷纲即可。
- 不引入角色对全局规则的 override（只追加，不替换）。deny 优先 + 追加语义已覆盖所有有效场景，无需额外标志。
- 不改动 lead 的工具白名单（`lead_tool_names`）。lead 仍无 `write_file` 工具，permissions.json 的 `roles.lead` 是路径级第二道闸门。
- 不改动任务权限（`can_auto_claim_task` / `can_claim_task` / `can_update_task`），仅替换路径权限。

## 决策汇总

| 决策点 | 选择 |
|---|---|
| 禁读命中返回 | 有 `reason` 返回 reason 文本，无返回默认文案"没有权限读取该文件"；写类似"没有权限写入该文件" |
| 配置载体 | 新建 `config/permissions.json` |
| 求值顺序 | deny 优先，默认拒绝 |
| 旧 `read_file_sources.md` | 迁移并删除（既是代码数据源又是 prompt section） |
| 路径匹配 | 目录前缀 + glob + 单文件三种 |
| 全局/角色组合 | global 默认 + 角色追加（不覆盖） |
| 当前卷纲 | 用 glob 禁所有卷纲 |
| 适用范围 | 所有角色含 lead |

## 设计

### 第 1 节：`config/permissions.json` 结构

```json
{
  "global": {
    "read_allow":  [ {"pattern": "..."}, ... ],
    "read_deny":   [ {"pattern": "...", "reason": "..."}, ... ],
    "write_allow": [ {"pattern": "..."}, ... ],
    "write_deny":  [ {"pattern": "...", "reason": "..."}, ... ]
  },
  "roles": {
    "lead":         { "read_allow": [], "read_deny": [], "write_allow": [], "write_deny": [] },
    "plan_agent":   { "write_allow": [ {"pattern": "."} ] },
    "writer_agent": { "write_allow": [ {"pattern": "chapters/"}, {"pattern": "planning/finalizations/"} ] },
    "graph_agent":  { "write_allow": [ {"pattern": "planning/finalizations/"} ] }
  }
}
```

- **四维数组**：每个角色和 global 都有 `read_allow` / `read_deny` / `write_allow` / `write_deny`，每条目是 `{pattern, reason?}`。`reason` 可选，仅 deny 有意义；allow 条目忽略 `reason`。
- **global 是基线，roles 追加**：某角色的某维度若缺省，视为空数组 `[]`，直接继承 global。若角色写了条目，则**追加**到 global 同维度之后（不替换）。
  - `global.read_deny` 禁读大纲后，所有角色默认都禁——对应"全局禁读大纲"诉求。
  - deny 优先 + 追加语义：deny 叠加只会更严，allow 叠加只会更宽，deny 永远压过 allow，不存在"角色想覆盖全局 deny"的有效操作，故不引入 override 标志。
- **lead 显式配置**：四维都给空数组（或省略键视为空）。实际读写约束仍由工具白名单兜底，permissions.json 只负责路径级校验，双重保险。
- **迁移来源**：
  - `global.read_allow` 的 12 条来自现 `read_file_sources.md`（占位符简化为 glob，见第 2 节）。
  - `global.read_deny` 新增大纲/卷纲禁读（带 reason）。
  - `roles.*.write_allow` 来自现 `teammate_policy.py` 的 `write_roots`。

### 第 2 节：路径匹配语法

三种条目类型，按 pattern 字符串形态自动识别，不引入额外字段：

| pattern 形态 | 类型 | 匹配规则 | 示例 |
|---|---|---|---|
| 以 `/` 结尾 | 目录前缀 | 目标相对路径以该前缀开头（路径段对齐，非字符串前缀） | `chapters/` → 匹配 `chapters/chapter_2.md` |
| 含 `*` / `?` / `[` | glob | `fnmatch.fnmatchcase` 全路径匹配 | `planning/outlines/volumes/*.md` → 匹配 `VOL-001.md` |
| 其他 | 单文件 | 相对路径完全相等 | `planning/outlines/global.md` → 只匹配自身 |

- **目录前缀用路径段对齐**：不是裸字符串前缀。`chapters/` 匹配 `chapters/x.md`，不匹配 `chapters_extra/x.md`。实现：把目标相对路径按 `Path.parts` 比较，前 N 段与 pattern 去尾斜杠后的 `Path.parts` 逐段相等。
- **glob 全路径匹配**：用 `fnmatch.fnmatchcase`，pattern 覆盖整条相对路径。`planning/outlines/volumes/*.md` 命中 `planning/outlines/volumes/VOL-001.md`，不命中 `planning/outlines/global.md`。
- **单文件精确相等**：相对路径 POSIX 化（`\` → `/`）后与 pattern 字符串相等。
- **迁移映射**：现 `read_file_sources.md` 的带占位符规则简化为 glob：
  - `planning/outlines/volumes/<VOL-ID>.md` → `planning/outlines/volumes/VOL-*.md`
  - `planning/outlines/chapters/<CH-ID>.md` → `planning/outlines/chapters/CH-*.md`
  - `characters/base/<character_id>.md` → `characters/base/*.md`
  - `ledgers/desire/<state>/<DES-ID>.md` → `ledgers/desire/*/*.md`（state 简化为 `*`）
  - `ledgers/cost/<state>/<COST-ID>.md` → `ledgers/cost/*/*.md`
  - `ledgers/info_gap/<state>/<INFO-ID>.md` → `ledgers/info_gap/*/*.md`
  - `chapters/<chapter_file>.md` → `chapters/*.md`
  - `planning/finalizations/<CH-ID>/finalization.json` → `planning/finalizations/*/finalization.json`
  - `planning/finalizations/<CH-ID>/ledger_actions.json` → `planning/finalizations/*/ledger_actions.json`
  - `planning/finalizations/<CH-ID>/card_actions.json` → `planning/finalizations/*/card_actions.json`
  - `planning/finalizations/<CH-ID>/graph_actions.json` → `planning/finalizations/*/graph_actions.json`
  - ID 占位符一律简化为 `*`（ID 本身是字母数字加连字符，glob 的 `*` 足够，不需要保留正则精度）。
- **路径归一化**：求值前把目标路径 `resolve()` 后相对 workspace root 求 POSIX 相对路径，pattern 统一 POSIX 斜杠。逃逸 workspace 的路径在更早的 `safe_path` 已拦，权限层不再重复处理逃逸。
- **求值顺序**（每个维度独立，以 read 为例）：
  1. 取 `effective_deny = global.read_deny + roles.<role>.read_deny`，逐条匹配，命中任一 → 拒绝（有 reason 返回 reason，否则返回默认文案）。
  2. 取 `effective_allow = global.read_allow + roles.<role>.read_allow`，逐条匹配，命中任一 → 放行。
  3. 都不命中 → 拒绝（默认文案）。
  - deny 永远先判且胜出，符合"deny 优先、默认拒绝"。write 维度同理。

### 第 3 节：新模块 `permissions.py` 与调用点

**新模块 `permissions.py`（根目录，与 `file_source_rules.py` 同级）：**

```python
class PermissionConfigError(ValueError): ...

@dataclass(frozen=True)
class PermissionsConfig:
    global_rules: PermissionDimensions   # 四维
    roles: dict[str, PermissionDimensions]

@dataclass(frozen=True)
class PermissionResult:
    allowed: bool
    reason: str | None   # deny 命中时为配置 reason 或 None（调用方据此用默认文案）

def load_permissions(workdir: Path) -> PermissionsConfig
    # 读 config/permissions.json，解析为全局 + 各角色四维规则
    # 失败（文件缺失/JSON 错/缺 global 键）抛 PermissionConfigError，启动期中止

def check_permission(role: str, action: str, target_path: Path, workdir: Path) -> PermissionResult
    # action ∈ {"read", "write"}
    # 求值：deny(全局+角色) 优先 → allow(全局+角色) → 默认拒

def describe_permissions(config: PermissionsConfig, role: str) -> str
    # 返回人类可读权限边界文本，供 prompt 渲染与测试复用
```

内部纯函数（可单测）：
- `_match_prefix(rel_path, pattern)` — 目录前缀路径段对齐
- `_match_glob(rel_path, pattern)` — `fnmatchcase`
- `_match_exact(rel_path, pattern)` — POSIX 相等
- `_classify_and_match(rel_path, pattern)` — 按 pattern 形态分派
- `_effective_rules(config, role, action, which)` — 计算 global + 角色追加后的 effective allow/deny 列表（`check_permission` 与 `describe_permissions` 共用，杜绝 prompt/代码漂移）

**调用点改造（s_full.py）：**

| 现状 | 改造后 |
|---|---|
| `run_read` (s_full.py:974) 调 `validate_file_source_path("read_file", path)` | 改为 `check_permission(role, "read", path, WORKDIR)`；role 由参数传入 |
| `run_write` (s_full.py:995) 调 `validate_file_source_path("write_file", path)` | 同上，action="write" |
| `run_edit` (s_full.py:1005) 同上 | 同上，action="write" |
| `_write_file_for_member` (s_full.py:2366) 叠加 `can_write_path` | 去掉 `can_write_path`，统一由 `check_permission` 求值 |
| `_edit_file_for_member` (s_full.py:2378) 同上 | 同上 |

**role 如何传到 `run_read`/`run_write`/`run_edit`：**

给三个函数加 `role` 参数。
- 队友路径：`_write_file_for_member(name, ...)` / `_edit_file_for_member(name, ...)` 已有 name，直接传 name 作 role。
- lead 路径：`TOOL_HANDLERS` 字典（s_full.py:3265）是 lead 用的顶层无状态调度，其 `read_file`/`write_file`/`edit_file` lambda 需改为传 `role="lead"`。注意 lead 工具白名单本就不含 `write_file`/`edit_file`，故 lead 的写路径实际不会被触发，但 `read_file` 会，必须传 `role="lead"` 以命中全局 read_deny。
- `check_permission` 拿到 role 后去 `roles.<role>` 取规则，role 不在 `roles` 里则按"仅 global"求值（容错，不崩）。

**废弃与迁移：**

- `file_source_rules.py`：删除。`validate_file_source_path` / `load_file_source_rules` / `FileSourceRules` / `FileSourceRuleEntry` / `ValidatedFileSourcePath` 全部移除。
- `prompts/sections/read_file_sources.md`：删除。其 allow 内容迁入 `config/permissions.json` 的 `global.read_allow`。
- `teammate_policy.py`：`_FIXED_TEAMMATE_POLICY` 中的 `write_roots` 字段删除；`fixed_teammate_write_roots` 和 `can_write_path` 函数删除。保留 `fixed_teammate_tool_names` / `fixed_teammate_role` / `fixed_teammate_prompt` / 任务权限相关函数。
- `s_full.py` 顶部 import 清理：去掉 `can_write_path` / `fixed_teammate_write_roots` / `validate_file_source_path` 的 import，加 `check_permission` / `load_permissions`。

**启动期加载：**

`s_full.py` 启动时调 `load_permissions(WORKDIR)` 一次，结果存为模块级变量（类似现有 `WORKDIR`），`check_permission` 复用，避免每次工具调用都读 JSON。

### 第 4 节：动态权限提示 section

新增 dynamic section `permissions`，由 `prompt_runtime.py` 从 `permissions.json` 按当前角色实时渲染，替代静态 `read_file_sources` section。

**改动点：**

1. `prompt_runtime.py`：`_SUPPORTED_DYNAMIC_SECTIONS` 加 `"permissions"`；`_build_dynamic_section` 加分支调 `_render_permissions(context)`。构造函数增加可选 `permissions_config` 参数（已加载的 `PermissionsConfig` 对象），role 从 `context["agent_name"]` 取，调 `describe_permissions(config, role)` 渲染。**未传 `permissions_config` 时（如部分测试场景），`_render_permissions` 渲染为空字符串并跳过，不抛错**——保证 `dynamic: [permissions]` 在无配置环境下不崩。
2. `permissions.py` 的 `describe_permissions` 见第 3 节，与 `check_permission` 共用 `_effective_rules`。
3. agent prompt front matter 改造：`writer_agent.md` / `plan_agent.md` / `graph_agent.md` / `teammate.md` / `subagent_general.md` / `subagent_explore.md` / `lead.md` 的 `sections` 删掉 `read_file_sources`，`dynamic` 加上 `permissions`。

**渲染格式（`describe_permissions` 输出）：**

```markdown
# Permissions for writer_agent

## 可读路径（read_allow）
- planning/outlines/global.md
- planning/outlines/volumes/VOL-*.md
- planning/outlines/chapters/CH-*.md
- characters/base/*.md
- ledgers/desire/*/*.md
- ledgers/cost/*/*.md
- ledgers/info_gap/*/*.md
- chapters/*.md
- planning/finalizations/*/finalization.json
- planning/finalizations/*/ledger_actions.json
- planning/finalizations/*/card_actions.json
- planning/finalizations/*/graph_actions.json

## 禁读路径（read_deny）
- planning/outlines/global.md  — 大纲已在系统提示中，无需重复读取
- planning/outlines/volumes/*.md  — 当前卷纲已在系统提示中

## 可写路径（write_allow）
- chapters/
- planning/finalizations/

## 禁写路径（write_deny）
- （无）
```

- **deny 带 reason 时把 reason 一起渲染**，让 agent 看到"为什么禁"，减少误读。
- **动态按角色渲染**：writer 看到 writer 的 effective 规则，lead 看到 lead 的，subagent 看到 subagent 的。各角色 prompt 里只有属于自己的边界。
- **复用求值逻辑**：`describe_permissions` 与 `check_permission` 共用 `_effective_rules`，保证"提示里写的"和"代码校验的"完全一致。
- **subagent 的 role 取值**：子代理 prompt 用 `teammate.md` 或 `subagent_*.md`，role 名取 `agent_name`。子代理无独立 permissions 配置时，按"仅 global"渲染（与 `check_permission` 容错一致）。
- **静态 `read_file_sources` section 删除**：其信息已被动态 `permissions` section 的 `read_allow` 取代，且更准（带角色维度）。

### 第 5 节：测试与回归

**新增 `tests/test_permissions.py`（核心，纯单元）：**

1. 路径匹配三分派
   - `_match_prefix`：`chapters/` 命中 `chapters/x.md`，不命中 `chapters_extra/x.md`
   - `_match_glob`：`planning/outlines/volumes/*.md` 命中 `VOL-001.md`，不命中 `planning/outlines/global.md`
   - `_match_exact`：`planning/outlines/global.md` 仅命中自身
   - `_classify_and_match`：按 pattern 形态自动分派
2. 求值顺序（deny 优先、默认拒绝）
   - 同时命中 allow 和 deny → 拒绝
   - 仅命中 allow → 放行
   - 都不命中 → 拒绝
   - deny 命中且有 reason → `PermissionResult(allowed=False, reason=<配置 reason>)`
   - deny 命中且无 reason → `PermissionResult(allowed=False, reason=None)`
3. global + 角色追加
   - `global.read_deny` 禁 `global.md`，角色未配 → 角色受全局禁读影响
   - 角色 `read_allow` 追加 global 没有的条目 → 该角色可读，其他角色不可
   - `roles.<unknown>` 不存在 → 退化为仅 global，不崩
4. 配置加载
   - 合法 JSON → 正确解析
   - 文件缺失 / JSON 非法 / 缺 `global` 键 → 抛 `PermissionConfigError`
5. `describe_permissions` 渲染
   - 输出含四段
   - deny 带 reason 时 reason 出现
   - effective 规则 = global + 角色追加（与 `check_permission` 一致）

**改造现有测试：**

- `tests/test_file_source_rules.py`：删除。CLAUDE.md 测试清单同步移除 `tests.test_file_source_rules`。
- `tests/test_teammate_policy.py`：删除 `can_write_path` 用例（[tests/test_teammate_policy.py:141-147](tests/test_teammate_policy.py#L141-L147)）与 `write_roots` 断言；清理 `fixed_teammate_write_roots` 导入。保留任务权限测试。
- `tests/test_lead_tool_wiring.py`：若涉及 `can_write_path`/`validate_file_source_path` 的 lead 断言，改为针对 `check_permission("lead", ...)`；lead 不含 `write_file` 工具的断言保持不变。
- `tests/test_prompt_runtime.py`：加用例验证 `dynamic: [permissions]` 装配出权限提示文本；验证 `_SUPPORTED_DYNAMIC_SECTIONS` 含 `permissions`。

**新增集成测试：**

- `run_read`/`run_write`/`run_edit` 传 role 后，命中 deny 返回正确文案（有 reason 返回 reason，无返回默认）
- `_write_file_for_member` 用 `check_permission` 替代 `can_write_path` 后，writer 写 `chapters/` 通过、写 `ledgers/` 拒绝（等价原 `write_roots` 行为）
- lead 调 `run_read` 读 `planning/outlines/global.md`（被全局 deny）→ 返回 reason

**回归测试集（必跑）：**

```
python -m unittest tests.test_permissions -v
python -m unittest tests.test_teammate_policy -v
python -m unittest tests.test_lead_tool_wiring -v
python -m unittest tests.test_prompt_runtime -v
python -m unittest tests.test_finalization_http_proxy -v
python -m unittest tests.test_graph_dryrun -v
```

**不跑 `test_file_source_rules`**（已删除）。CLAUDE.md"改动后最少测试集"对应关系更新：`file_source_rules.py` 行移除，新增 `permissions.py`→`test_permissions`，`prompt_runtime.py` 改动→`test_prompt_runtime`。

## 风险与对策

- **双重校验去除后的等价性**：原写权限是 `validate_file_source_path`（全局白名单）+ `can_write_path`（角色 write_roots）双重。新方案统一为 `check_permission`。必须用测试证明行为等价：writer 写 `chapters/x.md` 通过、写 `ledgers/x.md` 拒绝、plan_agent 写任意非逃逸路径通过（原 `write_roots=["."]`）、graph_agent 仅写 `planning/finalizations/` 通过。
- **prompt 漂移**：`describe_permissions` 与 `check_permission` 共用 `_effective_rules`，从源头杜绝"提示说能、代码拒"。
- **lead 工具白名单未动**：lead 仍无 `write_file` 工具，`roles.lead` 是路径级第二道闸门，双重保险不冲突。
- **`read_file_sources.md` 双重角色**：它既是 `file_source_rules.py` 的数据源又是多个 agent prompt 的 section。删除前必须同步改 agent front matter（第 4 节已覆盖）。

## 受影响文件清单

新增：
- `permissions.py`
- `config/permissions.json`
- `tests/test_permissions.py`

删除：
- `file_source_rules.py`
- `prompts/sections/read_file_sources.md`
- `tests/test_file_source_rules.py`

修改：
- `s_full.py`（调用点 + import + 启动期加载）
- `teammate_policy.py`（删 `write_roots` / `can_write_path` / `fixed_teammate_write_roots`）
- `prompt_runtime.py`（新增 dynamic section `permissions`）
- `prompts/agents/lead.md` / `plan_agent.md` / `writer_agent.md` / `graph_agent.md` / `teammate.md` / `subagent_general.md` / `subagent_explore.md`（front matter：删 `read_file_sources` section，加 `permissions` dynamic）
- `tests/test_teammate_policy.py`
- `tests/test_lead_tool_wiring.py`
- `tests/test_prompt_runtime.py`
- `CLAUDE.md`（测试清单与架构描述更新）
