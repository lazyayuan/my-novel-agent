# 会话持久化与恢复设计

日期：2026-06-17

## 问题

当前 `python s_full.py` 每次启动时 `history = []`，之前的对话历史完全丢失。`/session new` 只清空历史并开启新日志。用户需要：

1. **并行会话切换** — 在 REPL 内切换到之前的会话继续对话
2. **异常退出恢复** — 程序崩溃或 Ctrl+C 后，重启能恢复到断点继续

## 方案

在 `.sessions/` 目录下为每个会话维护独立的历史快照文件。每轮对话增量写入，重启时从快照恢复。会话名取用户第一句话的前 50 字符。

## 数据模型

### 目录结构

```
.sessions/
  <session_id>/
    meta.json          # 会话元信息
    history.jsonl      # 完整对话消息，每行一条 API message 对象
```

### meta.json

```json
{
  "session_id": "20260617-1430-a1b2",
  "name": "开始写第三章",
  "created_at": "2026-06-17T14:30:00",
  "model": "claude-sonnet-4-6",
  "history_turns": 12,
  "last_active_at": "2026-06-17T15:20:00"
}
```

### history.jsonl

每行是与内存中 `history` 列表元素完全一致的 JSON 对象：

```jsonl
{"role": "user", "content": "开始写第三章"}
{"role": "assistant", "content": [...]}
```

## 写入时机

1. **user 消息** — `history.append()` 时同时 append 到 `history.jsonl`
2. **assistant 消息**（含 tool_use/tool_result 块）— `agent_loop` 轮次结束后写入
3. 每次写入后更新 `meta.json` 的 `history_turns` 和 `last_active_at`

## 新增模块 `session_store.py`

```python
class SessionStore:
    def __init__(self, workdir: Path): ...
    def create(self, session_id: str, name: str, model: str) -> dict: ...
    def append_messages(self, session_id: str, messages: list[dict]) -> None: ...
    def load(self, session_id: str) -> tuple[list[dict], dict]:  # (history, meta)
    def list_sessions(self) -> list[dict]: ...                   # 按时间倒序
    def update_meta(self, session_id: str, **fields) -> None: ...
    def set_name(self, session_id: str, name: str) -> None: ...
    def current_session_path(self) -> Optional[Path]: ...         # 读 .logs/.current_session 指针
```

## 恢复流程

### 启动时恢复

在 `main()` 入口：

1. 读取 `.logs/.current_session`（现有机制），获取 session_id
2. 检查 `.sessions/<session_id>/history.jsonl` 是否存在
3. 若存在且 `history_turns > 0` → 提示用户是否恢复
4. 恢复时：加载 history 列表 + 完整回放到控制台（把每条消息按 REPL 中的显示格式打印）
5. 若不存在 → 正常空 history 启动

### 异常退出恢复提示

```
[session] 检测到未关闭的会话 "20260617-1430-a1b2" (12轮) — 开始写第三章
是否恢复？[Y/n]
```

- **Y / 回车**：完整回放历史并继续
- **n**：清空 history 从头开始

## 控制台回放

恢复时把 history 中每条消息完整打印到控制台，确保用户能看到之前说过什么、助手回复了什么。工具调用简要显示（工具名 + 状态），工具结果截断显示。用户消息和助手文本完整显示。

## 会话切换命令

扩展 `/session` 命令：

| 命令 | 作用 |
|------|------|
| `/session list` | 列出所有会话（含名称、时间、轮次数）|
| `/session switch <id>` | 保存当前会话 → 加载目标会话 → 完整回放到控制台 |
| `/session current` | 显示当前会话信息 |
| `/session new` | 保存当前并开始新会话 |
| `/session show <id>` | 查看指定会话日志摘要（保留现有功能）|

### `/session switch` 流程

1. 将当前 history 写入磁盘（确保不丢失）
2. 重置内存中的 history
3. 加载目标会话的 history.jsonl → `history`
4. 完整回放到控制台
5. 更新 `.logs/.current_session` 指针
6. 重启 RuntimeLogger（保持日志连续性）

会话名规则：用户第一条消息的前 50 字符。如果用户还没发消息就 `/session switch`，会话名为 `(空会话)`。

## 文件变更清单

| 文件 | 变更 |
|------|------|
| `session_store.py` | **新增** — 会话存储模块，含 SessionStore 类 |
| `s_full.py` | 修改 `main()` 增加启动恢复检测；修改 `_start_repl_session()` 初始化 SessionStore；修改 REPL 主循环在 history 变更时写入；修改 `_handle_repl_session_commands()` 增加 switch 命令；修改 agent_loop 后写入 assistant 消息 |
| `repl_commands.py` | 新增 `/session switch` 命令定义 |
| `tests/test_session_store.py` | **新增** — SessionStore 单元测试 |