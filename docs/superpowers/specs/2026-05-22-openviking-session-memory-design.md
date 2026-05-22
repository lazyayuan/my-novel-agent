# OpenViking 会话记忆接入设计

状态：待 review 草案
日期：2026-05-22

## 概要

NovelAgent 将把 OpenViking 接入为长期记忆后端，但 NovelAgent 自己的运行历史和小说状态系统仍然是权威来源。

本设计复用现有 `.logs` 运行时 JSONL 日志作为本地 session transcript，不再新增独立的 `sessions/` 目录。NovelAgent session id 由本地日期时间生成，并直接复用为 OpenViking 的 `session_id`。OpenViking 只负责当前 session 的消息同步、commit/记忆提取，以及语义长期记忆检索。

本设计不使用 OpenViking 的 `get_session_context`。短期上下文仍由 NovelAgent 当前已有的 `history`、`auto_compact` 和 `context_compaction.py` 管理。

历史 session 只作为只读回放材料。写小说会改变外部状态，例如章节文件、账本、角色卡、finalization 草案和图谱事实；因此旧 session 不允许继续对话。如果用户想从不同方向修改，应新开 session。

## 目标

- 复用 `.logs` 作为本地 session transcript，不新增 `sessions/` 目录。
- 本地 NovelAgent session id 与 OpenViking session id 保持一致。
- session id 使用可读的日期时间前缀，例如 `202605221248-8f3a`。
- 新日志文件按天写入 `.logs/YYYYMMDD/`。
- OpenViking 只用于长期记忆检索和提取，不用于短期上下文管理。
- 第一阶段只自动向 lead 注入 OpenViking 记忆。
- teammate 只接收 lead 通过 task 或 message 显式传递的记忆。
- 旧 session 只读回放，不支持继续对话。

## 非目标

- 不支持从历史 session 任意回滚或继续执行。
- 不接入 `get_session_context`。
- 不替换 NovelAgent 现有的 `history`、`auto_compact` 或 `context_compaction.py`。
- 第一阶段不为 teammate 或 subagent 自动注入 OpenViking 记忆。
- OpenViking 不拥有小说 canon 权威。图谱、账本、大纲、角色卡和 finalization 仍是权威来源。

## Session 标识

session id 格式：

```text
YYYYMMDDHHMM-<4位随机后缀>
```

示例：

```text
202605221248-8f3a
```

这个 id 同时用作：

- `LOGGER.session_id`
- OpenViking `session_id`
- 命令和日志中展示的 session id

新日志路径：

```text
.logs/20260522/session_202605221248-8f3a.jsonl
```

当前 session 指针：

```text
.logs/current.json
```

示例：

```json
{
  "version": 1,
  "session_id": "202605221248-8f3a",
  "log_file": ".logs/20260522/session_202605221248-8f3a.jsonl",
  "openviking_session_id": "202605221248-8f3a",
  "created_at": "2026-05-22T12:48:00+08:00"
}
```

不需要兼容旧的 `.logs/session_*.jsonl` 日志。旧日志已被清理，后续只按本设计写入新的按天目录。

## OpenViking 职责

OpenViking 是旁路长期记忆后端。

它接收当前 session 的用户消息和最终 assistant 响应，通过 `commit_session` 提取长期记忆，并在 lead 模型请求前响应语义 `search`。

OpenViking 不决定小说事实。OpenViking 返回的内容只能作为 recalled context 或 hint。如果某条记忆会影响 canon，agent 必须通过现有权威系统验证后才能写入状态。

权威系统仍然是：

- Neo4j 图谱，通过图谱工具和 finalization 流程访问
- `ledgers/`
- `planning/outlines/`
- `characters/base/`
- `planning/finalizations/CH-###/`
- `chapters/` 下的章节文件

## OpenViking 文档来源

当前接入以本地 embedded 模式为准，应优先查阅：

```text
D:\agent-memory\OpenViking\docs\zh\getting-started\02-quickstart.md
```

需要进一步确认细节时，再查：

- `D:\agent-memory\OpenViking\docs\zh\api\05-sessions.md`
- `D:\agent-memory\OpenViking\docs\zh\api\06-retrieval.md`
- `D:\agent-memory\OpenViking\openviking\sync_client.py`

## 运行流程

### 启动

1. 运行时创建带日期前缀的 session id。
2. 运行时初始化 `.logs/YYYYMMDD/session_<session-id>.jsonl`。
3. 运行时写入 `.logs/current.json`。
4. 运行时通过 `ov.OpenViking(path=...)` 初始化本地客户端，并调用 `initialize()`。
5. 运行时调用 `get_session(session_id, auto_create=True)` 或等价的创建/恢复逻辑。
6. 运行时记录 `openviking_session_ready` 日志事件。

### 用户请求

1. REPL 收到用户输入。
2. 运行时记录 `user_input`。
3. 运行时把用户消息追加到当前 OpenViking session。
4. 在本次用户请求的第一次 lead 模型请求前，运行时调用 OpenViking `search(query, session_id=<session-id>, target_uri=...)`。
5. 运行时筛选结果，并格式化为 `<openviking_memory>`。
6. 运行时把该记忆块注入 lead prompt。
7. lead 继续执行现有模型和工具循环。
8. teammate 只接收 lead 在 task 描述或 message 中显式传递的记忆。
9. 用户请求结束后，运行时把最终 assistant 响应写入 OpenViking。
10. 运行时按策略 commit OpenViking session。

### 内部模型请求

一次用户请求可能因为工具调用产生多次模型请求。第一阶段每个用户请求只执行一次 OpenViking search，并在本次 lead loop 内复用渲染后的记忆块。

后续可以增加刷新条件，例如请求运行时间很长，或 lead 显式要求刷新长期记忆。

## 记忆检索与注入

接入使用 OpenViking `search`，不使用 `get_session_context`。

默认检索范围优先限定在记忆路径：

```text
viking://user/memories
viking://agent/memories
```

初始筛选策略：

- 限制返回数量，例如 5 到 8 条。
- 如果 OpenViking 结果质量需要，再启用最低分数阈值。
- 控制渲染后的 token budget，例如 1500 到 3000 tokens。
- 优先使用 `memory` 结果，避免默认把宽泛 `resource` 结果塞进 prompt。
- 渲染时包含 URI、context type、score 和短 abstract/overview。

渲染块格式：

```text
<openviking_memory>
来源：OpenViking 长期记忆。以下内容是召回线索，不是小说事实权威。

1. uri=...
   type=memory
   score=...
   content=...
</openviking_memory>
```

只有实际渲染进 `<openviking_memory>` 的结果才算“已注入”。如果本地 session 对象暴露 `used(contexts=[...])`，运行时可以记录这些 URI；被筛掉或因 token budget 丢弃的 search 结果不记录为 used。

## Lead 与 Teammate 边界

第一阶段：

- lead 自动获得 OpenViking 记忆注入。
- teammate 不自动执行 OpenViking search，也不自动注入记忆。
- subagent 不自动执行 OpenViking search，也不自动注入记忆。
- lead 可以通过 task 描述或 message，把选中的记忆片段或 URI 传给 teammate。

理由：

- lead 是协调者，最适合判断哪些记忆和当前用户请求有关。
- teammate 的执行范围更窄，不应该各自拉取宽泛长期记忆。
- 如果 planner、writer、finalizer 分别自动检索，容易得到不一致的上下文。
- 这样能控制成本和 prompt 噪声。

后续可以增加任务级记忆检索开关，例如 `allow_memory_search`，但默认应关闭。

## Session 回放

`.logs` 是本地 session 回放来源。

回放只读，可以展示：

- 用户输入
- lead 和 teammate 的模型响应
- 工具调用和工具结果
- OpenViking 注入事件
- commit 事件和 task id

回放不能允许继续旧 session。继续旧 session 不安全，因为日志中的对话上下文可能对应旧项目状态，而当前项目文件、图谱、账本或角色卡已经被后续写作改变。

如果用户想走不同方向，应创建新 session，并可手动参考旧 session 的内容作为背景。

## 命令

第一阶段命令面：

```text
/session current
/session list
/session show <session-id>
/session new
/memory status
/memory commit
/memory on
/memory off
```

第一阶段不添加：

```text
/session resume <session-id>
```

`/session show <session-id>` 从 `.logs` 渲染只读视图。

`/session new` 创建新的本地 session id，并创建同名 OpenViking session id。

`/memory off` 临时关闭当前运行时的 OpenViking search 注入和同步，直到用户重新开启。

## 日志事件

现有 runtime logger 需要扩展一组聚焦 OpenViking 的事件：

- `openviking_session_ready`
- `openviking_message_synced`
- `openviking_search`
- `openviking_memory_injected`
- `openviking_session_used`
- `openviking_commit_requested`
- `openviking_commit_status`
- `openviking_error`

这些事件写入同一个 `.logs/YYYYMMDD/session_<session-id>.jsonl` 文件。

logger 继续保持 best-effort 行为：除非用户明确要求记忆系统必须可用，否则 OpenViking 或日志失败不应该导致运行时崩溃。

## Commit 策略

OpenViking commit 用于长期记忆提取和归档维护。

第一阶段支持：

- 通过 `/memory commit` 手动 commit。
- session 退出时自动 commit。
- 可选：每 N 个用户请求后自动 commit。

不要在每次内部模型请求后 commit。同步和 commit 的基本单位是用户请求，不是工具调用循环中的单次模型请求。

## 失败行为

OpenViking 接入应可降级。

- 如果启动时 OpenViking 不可用，运行时记录 `openviking_error` 并继续运行。
- 如果 `search` 失败，lead 不带 `<openviking_memory>` 继续运行。
- 如果消息同步失败，运行时记录失败并继续运行。
- 如果 commit 失败或后台任务失败，通过 `/memory status` 暴露。

任何小说状态写入都不应依赖 OpenViking 可用。

## OpenSpec 后续

实现前需要先创建 OpenSpec change。预计影响的 spec 区域是 `agent-runtime`，至少覆盖：

- 日期前缀 runtime session id 和按天 `.logs` 路径。
- OpenViking session id 与 runtime session id 一致。
- 只对 lead 自动注入长期记忆。
- 不使用 `get_session_context`。
- 历史 session 只读回放。

OpenSpec 写完并 review 之后，才能开始实现。
