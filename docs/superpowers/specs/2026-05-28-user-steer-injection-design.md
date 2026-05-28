# 用户引导消息注入（User Steer Injection）设计

**日期**：2026-05-28
**状态**：Draft

## 1. 背景与动机

当前 novel-agent 的 REPL 主循环在 `agent_loop` 执行期间完全阻塞。用户发出一条指令后，必须等待 lead agent 完成整个多轮模型调用+工具执行循环才能再次输入。这意味着用户无法在 agent 执行过程中纠正方向、补充信息或调整优先级。

## 2. 目标

- 用户在 agent 执行期间可以随时输入引导消息
- 引导消息在下一次模型请求前注入到 messages 中
- 不打断正在执行的工具或模型调用
- 仅影响 lead loop，不影响固定队友的独立循环

## 3. 非目标

- 实时中断正在执行的工具或模型调用
- 向固定队友（plan_agent/writer_agent/finalize_agent）的循环注入消息
- 支持多行消息输入（单行回车即发送）

## 4. 方案选型

考虑了两种方案：

| 方案 | 描述 | 优点 | 缺点 |
|---|---|---|---|
| A: UserSteerQueue 单例 | 内联队列 + daemon 线程，agent_loop 自己管理生命周期 | 改动集中、自包含 | 终端状态管理需细心 |
| B: 独立 UserSteerPoller 类 | 仿照 LeadInboxPoller，独立类 + pause/resume | 模式一致 | 单一队列场景过度抽象 |

选择方案 A。理由：单一队列、单一消费点，不需要 pause/resume 语义。

## 5. 详细设计

### 5.1 UserSteerQueue 组件

新增 `UserSteerQueue` 类，放在 `s_full.py` 的类定义区域（`LeadInboxPoller` 附近）。

职责：在 agent 执行期间从 stdin 读取用户输入，排队并在被消费时返回。

```
class UserSteerQueue:
    __init__()          # 初始化 Queue、thread、running 标志、saved_attrs
    start()             # 启动后台 stdin 读取线程 + 保存/切换终端状态
    stop()              # 停止线程 + 恢复终端状态
    drain() -> list     # 非阻塞取出所有已排队消息
    _read_loop()        # 后台循环：readline → strip → 入队
    _save_terminal()    # 保存终端属性，切换到 canonical + echo 模式
    _restore_terminal() # 恢复原始终端属性
```

线程安全：使用 `queue.Queue`（标准库，线程安全）。

生命周期：`agent_loop` 启动时 `start()`，所有 return 路径前 `stop()`，用 `try/finally` 保证。

全局实例：在 `global_instances` 区域（与 `TODO`、`BUS`、`TEAM` 等同级）创建 `USER_STEER_QUEUE = UserSteerQueue()`。

### 5.2 agent_loop 集成点

在 `agent_loop` 的 `while True` 循环中，注入点位于背景通知检查和 inbox 检查之后、模型请求之前：

```
# 现有顺序：
# 1. drain background notifications (BG.drain)
# 2. check lead inbox (BUS.read_inbox)
# 3. >>> 新增：drain user steer queue <<<
# 4. LLM call
```

新增逻辑：
- 调用 `USER_STEER_QUEUE.drain()` 获取排队消息
- 如有消息，用 `<user-steer>` XML 标签包裹后作为 user message 追加到 messages
- 记录 `log_event("user_steer_injected", ...)`
- 输出进度播报

消息格式示例：
```
<user-steer>
先把角色卡部分完成，图谱更新放到后面
</user-steer>
```

### 5.3 终端状态处理

问题：`agent_loop` 运行在 `patch_stdout()` 上下文内，终端可能处于 raw 模式，`sys.stdin.readline()` 无法正常行缓冲。

解决方案：
- `start()` 时：保存终端属性，切换到 canonical + echo 模式（Unix 用 termios）
- `stop()` 时：恢复原始终端属性
- Windows：终端本身支持行缓冲，不调用 termios
- 非 TTY（管道）：跳过终端切换

用户交互提示：`start()` 时打印黄色提示行：
```
[提示] agent 执行中，可输入引导消息后回车发送
```

## 6. 测试策略

### 6.1 单元测试（tests/test_user_steer_queue.py）

- start/stop 生命周期
- drain 空队列返回空列表
- drain 取出后队列清空
- 多条消息排队后 drain 全部取出（FIFO 顺序）
- 非 TTY 环境降级行为

### 6.2 集成验证

- 队列中有消息时，验证在模型请求前被注入为 `<user-steer>` 格式
- 验证 log_event 被正确调用
- 验证 agent_loop 结束后 stop() 被调用

## 7. 边界情况

| 场景 | 处理方式 |
|---|---|
| 用户输入空行 | strip 后跳过，不入队 |
| agent_loop 快速结束（1轮返回） | start/stop 紧挨，drain 无消息，无副作用 |
| 多轮请求期间用户输入多条 | 队列累积，drain 一次性取出合并为一条消息 |
| 终端非 TTY | 跳过 termios 操作 |
| Windows 平台 | 不调用 termios，行缓冲默认可用 |
| stdin EOF | _read_loop 退出，不影响主循环 |

## 8. 改动范围

| 文件 | 改动 |
|---|---|
| s_full.py | 新增 UserSteerQueue 类 + 全局实例 + agent_loop 集成 |
| tests/test_user_steer_queue.py | 新增单元测试 |
