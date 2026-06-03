# Finalization Draft Viewer 设计文档

## 概述

单文件 HTML 可视化工具，用于在 `/finalize_apply` 之前审阅 finalization draft。替代直接阅读 JSON，提供结构化 diff 视图和图谱卡片流。

## 目标

- 替代人工阅读 `planning/finalizations/CH-###/finalization.json` 的 JSON
- 直观展示 ledger/card/graph 三个域的变更内容
- 支持多章节状态总览，快速定位需要审阅的章节

## 非目标

- 不支持在线编辑 draft（只读审阅）
- 不支持实时监听文件变化（手动刷新）
- 不引入外部 JS/CSS 库（零依赖单文件）

## 数据源

### 文件结构

```
planning/finalizations/
├── CH-001/
│   ├── finalization.json       ← 主文件（包含全部数据）
│   ├── ledger_actions.json     ← 域独立文件（可选，与主文件合并）
│   ├── card_actions.json       ← 域独立文件（可选）
│   └── graph_actions.json      ← 域独立文件（可选）
├── CH-002/
│   └── ...
└── CH-003.json                 ← 旧格式（兼容，直接在根目录）
```

### 数据加载

1. 使用 `showDirectoryPicker()` 选择项目根目录（和 log_viewer 相同模式）
2. 扫描 `planning/finalizations/` 下所有 `CH-*/finalization.json` 和 `CH-*.json`
3. 用 IndexedDB 持久化目录句柄，下次打开自动加载
4. Fallback：`<input webkitdirectory>` 兼容不支持 FS API 的浏览器
5. 合并逻辑：如果存在域独立文件，覆盖主文件中对应字段（与 `_merge_domain_draft_files` 逻辑一致）

### JSON 结构

主文件 `finalization.json` 的关键字段：

| 字段 | 类型 | 说明 |
|------|------|------|
| `schema_version` | number | 固定为 1 |
| `chapter_id` | string | "CH-###" |
| `summary` | string | 章节摘要 |
| `chapter_hash` | string | 章节文件 SHA-256 |
| `ledger_actions` | array | 账本操作列表 |
| `card_actions` | array | 角色卡操作列表 |
| `graph_actions` | array | 图谱操作列表 |
| `validation` | object | 三域校验结果 |
| `warnings` | string[] | 警告列表 |
| `status` | string | 总状态 |
| `ledger_status` | string | 账本域状态 |
| `card_status` | string | 角色卡域状态 |
| `graph_status` | string | 图谱域状态 |
| `created_at` | string | ISO 时间戳 |
| `updated_at` | string | ISO 时间戳 |

## 布局

采用 Tab 式详情面板（方案 A）：

```
┌──────────────────────────────────────────────────────────┐
│ 📋 Finalization Draft Viewer    [选择工作区] [清除]       │
├────────────┬─────────────────────────────────────────────┤
│ CH-001 ✅  │  CH-002 — 第二章 回声                        │
│ CH-002 ✅  │  ┌─────────┬──────────┬──────────┐          │
│ CH-003 ⏳  │  │ Ledger  │  Card    │  Graph   │          │
│ CH-004 ⚠️  │  ├─────────┴──────────┴──────────┤          │
│            │  │  Validation & Warnings 面板     │          │
│            │  ├────────────────────────────────┤          │
│            │  │                                 │          │
│            │  │  (Tab 内容区)                    │          │
│            │  │                                 │          │
│            │  └─────────────────────────────────┘          │
└────────────┴─────────────────────────────────────────────┘
```

### 左侧边栏

- 宽度 260px，固定
- 按 CH-### 数字排序
- 每行：状态图标 + 章节 ID + 状态文字
- 状态映射：
  - `finalized` → ✅
  - `draft` → ⏳
  - `stale` → ⚠️
  - `draft_invalid` → ❌
  - `needs_finalization` → ○
  - `skipped` → ⊘
  - `legacy_baseline` → ◆
- 点击切换右侧详情
- 当前选中项高亮（蓝色左边框 + 背景）

### 右侧头部

- 章节 ID + summary
- 状态 badges：`ledger_status` / `card_status` / `graph_status` 各一个彩色徽章
- 时间戳：`created_at` / `updated_at`

### Validation & Warnings 面板

位于 Tab 栏下方，可折叠：

- 三个域的 validation 状态行：图标 + 域名 + planned 数 + errors 数 + warnings 数
- 有 error 时显示红色 ❌ + 错误详情
- Warnings 默认折叠显示前 3 条，点击「展开全部」显示全部
- 有 warnings 时 Tab 标题旁显示小圆点提示

## Tab 1: Ledger Diff

展示 `ledger_actions` 的 old → new 变化。

### 卡片结构

每条 action 渲染为一个卡片：

- **头部**：`[op]` 标签 + ID + title（如果 op 是 `add`，绿色标签；`update`，蓝色标签）
- **字段 diff**：
  - 对 `update` 操作：如果存在 old/new 结构，逐字段对比显示 diff
  - 对 `add` 操作：所有字段显示为纯新增（绿色背景）
  - 没有 old 数据时标注 "old 数据不可用"
- **特殊字段**：
  - `graph_refs`：蓝色标签列表
  - `linked.characters` / `linked.events`：紫色标签列表
  - `exposure_policy`：用 ✓/✗ 展示四个布尔值
  - `usage` / `taboo`：列表展示
- **note diff**：核心审阅内容，逐行 diff 高亮

### 底部汇总

```
共 N 条操作: X update + Y add | Z validation errors
```

## Tab 2: Card Diff

展示 `card_actions` 的角色卡变化。

### 角色选择器

顶部横向排列角色名 chip，点击切换显示对应角色卡。

### Diff 视图

- 对 `card_actions[].content` 的完整 Markdown 做逐行 diff
- 新增行：绿色背景 `+`
- 删除行：红色背景 `-`（带删除线）
- 未变行：正常显示
- 简单 Markdown 渲染：标题加粗、列表缩进、粗体高亮

### Evolution History 优化

- 如果 diff 检测到新增行集中在 `## Evolution History` 区域，自动展开该区域，其余折叠
- 用户可手动展开/折叠各 section

### 底部汇总

```
共 N 个角色卡更新: id_1 / id_2 / ...
```

## Tab 3: Graph Flow

用嵌套卡片展示 graph_actions 的结构化视图。

### 层级结构

从 `graph_actions` 中提取节点和关系，构建层级树：

```
Chapter CH-002 "第二章 回声"
├── Scene SCN-002-01 "早晨返回晚晴咖啡"
│   ├── TimePoint TP-002-01 [第二天早晨, estimated]
│   ├── Event EVT-002-01 "林暮晨主动返回" [action, ★5, confirmed]
│   ├── Event EVT-002-02 "苏晚晴抹去心形" [action, ★5, confirmed]
│   └── ...
├── Scene SCN-002-02 "办公室午后的记忆触发"
│   └── ...
└── ...
```

### Event 卡片详情

展开时显示：

- ID + type 标签 + importance 星级 + confirmed 标记
- title 和 summary
- source_quote（引用原文，斜体灰色）
- 关系列表：`→ 目标ID [关系类型]`，带颜色标签

### 关系颜色编码

| 关系类别 | 颜色 | 示例 |
|----------|------|------|
| 结构关系 | 灰色 | HAS_SCENE, HAS_EVENT, HAS_TIMEPOINT |
| 时空关系 | 蓝色 | AT_TIME, OCCURS_AT |
| 角色参与 | 紫色 | INVOLVES |
| 因果关系 | 橙色 | DIRECT_CAUSE, ENABLES, MOTIVATES |
| 账本关联 | 绿色 | INTENSIFIES_LEDGER, CREATES_LEDGER |
| Truth/Belief | 青色 | OF_CHARACTER, KNOWN_BY, ESTABLISHED_AT |

### 非节点操作

折叠显示，按类型分组：

- `replace_current_state` → 显示 subject_id + type + value
- `record_belief` → 显示 holder_id + summary + confidence
- `record_info_gap` → 显示 question + status
- `link_ledger_ref` → 显示 event_id → ledger_id + relationship

### 底部汇总

```
N nodes | M relationships | X states | Y beliefs | Z info_gaps | W ledger_refs
```

## 样式

- 复用 log_viewer 的暗色主题 CSS 变量
- 响应式：左侧 260px 固定，右侧自适应
- 卡片圆角 8px，hover 边框变亮
- 状态颜色：green=成功, orange=警告, red=错误, blue=信息, purple=角色, teal=图谱

## 技术约束

- 单文件 HTML，零外部依赖
- 纯 JS + CSS，不用框架
- Diff 算法：逐行 LCS，JS 实现
- Markdown 渲染：正则匹配标题、粗体、列表、代码块
- 文件读取：File System Access API + IndexedDB 持久化
- 浏览器兼容：Chrome/Edge 86+（FS API），Safari/Fallback 用 webkitdirectory

## 输出文件

`finalization_viewer.html`，放在项目根目录（和 `log_viewer.html` 同级）。
