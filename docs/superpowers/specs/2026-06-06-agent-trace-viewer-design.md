# Agent Trace Viewer 设计文档

## 概述

为 NovelAgent 项目添加完整的请求级可观测性能力，用于诊断缓存命中率问题。通过增强日志记录 + 独立的 Web 仪表盘，实现对每次 API 请求的完整 payload 记录和可视化分析。

## 设计目标

1. **诊断缓存问题** — 可视化每次请求的 system prompt、messages、tools 变化，定位缓存失效原因
2. **零侵入** — 原有 `.logs` 和 `log_viewer.html` 完全不变，通过开关启用追踪功能
3. **简单部署** — 单个 HTML 文件，无需构建工具或额外服务器
4. **Session/Agent 维度** — 按 session 分组、按 agent 类型分解统计

## 架构

```
┌─────────────────────────────────────────────────────────────┐
│  python s_full.py (主进程)                                   │
│  ├── REPL 主循环                                            │
│  ├── Agent 逻辑 (lead/plan/writer/finalize/subagent)        │
│  └── runtime_logging.py                                     │
│       ├── .logs/  (原有日志，不变)                           │
│       └── .traces/ (新增，仅当 NOVEL_AGENT_TRACE=1 时写入)  │
└─────────────────────────────────────────────────────────────┘
                              │
                              │ JSONL 文件
                              ▼
┌─────────────────────────────────────────────────────────────┐
│  浏览器                                                      │
│  └── trace_viewer.html (单页应用)                            │
│       ├── 选择工作区目录 (.traces/)                          │
│       ├── 手动刷新读取 JSONL 文件                            │
│       └── 可视化展示：                                       │
│            ├── Session 列表                                  │
│            ├── Agent 维度分解                                │
│            ├── 缓存命中率分析                                │
│            └── Payload Diff 高亮                             │
└─────────────────────────────────────────────────────────────┘
```

## 日志格式设计

### 存储路径

```
.traces/
├── {YYYYMMDD}/
│   ├── session_{YYYYMMDDHHMM}-{4位hex}.jsonl
│   └── ...
└── ...
```

与 `.logs` 目录结构保持一致，便于按日期查找。

### JSONL 记录格式

每条记录是一个 JSON 对象，包含以下字段：

```json
{
  "ts": "2026-06-06T12:23:45.123Z",
  "epoch_ms": 1717670625123,
  "session_id": "202606061223-0c8c",
  "seq": 42,
  "event": "trace_request",
  "agent": "lead",
  "data": {
    "request_id": "req_abc123",
    "model": "mimo-v2.5-pro",
    "system_prompt": "...完整 system prompt...",
    "messages": [...完整 messages 数组...],
    "tools": [...完整 tools 定义...],
    "metadata": {
      "system_prompt_len": 12345,
      "message_count": 8,
      "tool_count": 15,
      "estimated_tokens": 45000
    }
  }
}
```

```json
{
  "ts": "2026-06-06T12:23:47.456Z",
  "epoch_ms": 1717670627456,
  "session_id": "202606061223-0c8c",
  "seq": 43,
  "event": "trace_response",
  "agent": "lead",
  "data": {
    "request_id": "req_abc123",
    "stop_reason": "tool_use",
    "usage": {
      "input_tokens": 45000,
      "output_tokens": 1200,
      "cache_creation_input_tokens": 10000,
      "cache_read_input_tokens": 35000
    },
    "content_summary": {
      "text_blocks": 2,
      "thinking_blocks": 1,
      "tool_use_blocks": 3
    },
    "duration_ms": 2333
  }
}
```

### 事件类型

| 事件名 | 说明 | 关键字段 |
|--------|------|----------|
| `trace_request` | API 请求 | system_prompt, messages, tools |
| `trace_response` | API 响应 | usage, stop_reason, duration_ms |
| `trace_session_start` | Session 开始 | session_id, model |
| `trace_session_end` | Session 结束 | session_id, total_requests |
| `trace_context_compaction` | 上下文压缩 | before_tokens, after_tokens, tier |

### 敏感数据处理

- **API Key** — 不记录，从 system prompt 中移除
- **完整记录** — 所有内容完整记录，不进行截断（用于精确分析缓存变化）
- **工具输出** — 完整记录

## 前端功能设计

### 页面布局

```
┌─────────────────────────────────────────────────────────────┐
│  Trace Viewer                                    [刷新]      │
├─────────────────────────────────────────────────────────────┤
│  Session: [选择 Session ▼]    Agent: [全部 ▼]               │
├─────────────────────────────────────────────────────────────┤
│  ┌─────────────────────────────────────────────────────────┐│
│  │ 缓存命中率统计                                           ││
│  │ 总请求: 42  命中率: 78%  平均 cache_read: 35k tokens    ││
│  │ [趋势图]                                                 ││
│  └─────────────────────────────────────────────────────────┘│
├─────────────────────────────────────────────────────────────┤
│  请求列表                                                    │
│  ┌─────┬────────┬──────────┬──────────┬──────────┬─────────┐│
│  │ #   │ Agent  │ 时间     │ Input    │ Cache %  │ 操作    ││
│  ├─────┼────────┼──────────┼──────────┼──────────┼─────────┤│
│  │ 1   │ lead   │ 12:23:45 │ 45k      │ 78%      │ [详情]  ││
│  │ 2   │ plan   │ 12:23:50 │ 32k      │ 95%      │ [详情]  ││
│  │ ... │ ...    │ ...      │ ...      │ ...      │ ...     ││
│  └─────┴────────┴──────────┴──────────┴──────────┴─────────┘│
└─────────────────────────────────────────────────────────────┘
```

### 详情视图（点击"详情"后展开）

```
┌─────────────────────────────────────────────────────────────┐
│  请求详情 #42 — lead — 12:23:45                             │
├─────────────────────────────────────────────────────────────┤
│  [System Prompt] [Tools] [Messages] [Response] [Diff]       │
├─────────────────────────────────────────────────────────────┤
│  System Prompt:                                             │
│  ┌─────────────────────────────────────────────────────────┐│
│  │ 你是 NovelAgent 的 lead agent...                        ││
│  │ (完整 system prompt，可折叠)                             ││
│  └─────────────────────────────────────────────────────────┘│
│                                                             │
│  Tools (15 个):                                             │
│  ┌─────────────────────────────────────────────────────────┐│
│  │ - read_file                                             ││
│  │ - write_file                                            ││
│  │ - ask_graph_explorer                                    ││
│  │ ...                                                     ││
│  └─────────────────────────────────────────────────────────┘│
│                                                             │
│  Messages (8 条):                                           │
│  ┌─────────────────────────────────────────────────────────┐│
│  │ [1] user: 请帮我规划下一章...                            ││
│  │ [2] assistant: 好的，让我先查看...                       ││
│  │ [3] tool_result: (read_file output)                     ││
│  │ ...                                                     ││
│  └─────────────────────────────────────────────────────────┘│
└─────────────────────────────────────────────────────────────┘
```

### Diff 视图（与上一次请求对比）

```
┌─────────────────────────────────────────────────────────────┐
│  与请求 #41 对比                                            │
├─────────────────────────────────────────────────────────────┤
│  System Prompt: 无变化 ✓                                    │
│                                                             │
│  Tools: 无变化 ✓                                            │
│                                                             │
│  Messages 变化:                                             │
│  ┌─────────────────────────────────────────────────────────┐│
│  │ + [8] user: 继续写下一节...                              ││
│  │ ~ [7] tool_result: (内容变化)                            ││
│  └─────────────────────────────────────────────────────────┘│
│                                                             │
│  缓存影响:                                                  │
│  - 新增内容: ~2000 tokens (未缓存)                          │
│  - 命中内容: ~43000 tokens (已缓存)                         │
└─────────────────────────────────────────────────────────────┘
```

### Agent 维度分解

```
┌─────────────────────────────────────────────────────────────┐
│  Agent 统计                                                 │
├─────────────────────────────────────────────────────────────┤
│  ┌────────────┬────────┬──────────┬──────────┬─────────────┐│
│  │ Agent      │ 请求数 │ 平均输入 │ Cache %  │ 平均耗时    ││
│  ├────────────┼────────┼──────────┼──────────┼─────────────┤│
│  │ lead       │ 25     │ 42k      │ 75%      │ 2.3s        ││
│  │ plan_agent │ 8      │ 28k      │ 92%      │ 1.8s        ││
│  │ writer     │ 6      │ 35k      │ 88%      │ 3.1s        ││
│  │ subagent   │ 3      │ 15k      │ 45%      │ 1.2s        ││
│  └────────────┴────────┴──────────┴──────────┴─────────────┘│
└─────────────────────────────────────────────────────────────┘
```

## 代码改动

### 1. 新增 `trace_logging.py`

独立的追踪日志模块，与 `runtime_logging.py` 并列：

```python
class TraceLogger:
    """记录完整的请求 payload 用于缓存分析"""

    def __init__(self, enabled: bool = False):
        self.enabled = enabled
        self.log_dir = Path(".traces")
        # ...

    def log_request(self, agent: str, request_id: str, payload: dict):
        """记录完整的 API 请求"""
        if not self.enabled:
            return
        # 写入 JSONL

    def log_response(self, agent: str, request_id: str, response: dict):
        """记录 API 响应和 usage"""
        if not self.enabled:
            return
        # 写入 JSONL
```

### 2. 修改 `s_full.py`

在 API 调用前后添加 trace 记录：

```python
# 在 stream_messages_create 调用前
request_id = f"req_{uuid.uuid4().hex[:8]}"
TRACE.log_request(agent=current_agent, request_id=request_id, payload={
    "system_prompt": system_prompt,
    "tools": tools,
    "messages": messages,
    "metadata": {
        "system_prompt_len": len(system_prompt),
        "tool_count": len(tools),
        "message_count": len(messages),
    }
})

# 在 stream_messages_create 调用后
TRACE.log_response(agent=current_agent, request_id=request_id, response={
    "stop_reason": response.stop_reason,
    "usage": {
        "input_tokens": response.usage.input_tokens,
        "output_tokens": response.usage.output_tokens,
        "cache_creation_input_tokens": response.usage.cache_creation_input_tokens,
        "cache_read_input_tokens": response.usage.cache_read_input_tokens,
    },
    "duration_ms": elapsed_ms,
})
```

### 3. 新增 `trace_viewer.html`

单页 HTML 应用，包含：
- 文件选择器（选择 `.traces/` 目录）
- 刷新按钮
- Session/Agent 过滤器
- 缓存统计图表（使用 Chart.js 或原生 Canvas）
- 请求列表表格
- 详情展开面板
- Diff 高亮视图

### 4. 环境变量

```bash
NOVEL_AGENT_TRACE=1        # 启用追踪日志
NOVEL_AGENT_TRACE_DIR=.traces  # 自定义追踪日志目录（可选）
```

## 实施计划

### Phase 1: 日志增强
1. 创建 `trace_logging.py`
2. 在 `s_full.py` 中集成 trace 记录
3. 测试日志输出格式

### Phase 2: 前端仪表盘
1. 创建 `trace_viewer.html` 基础框架
2. 实现文件读取和解析
3. 实现 Session/Agent 过滤
4. 实现缓存统计图表
5. 实现请求详情视图
6. 实现 Diff 高亮

### Phase 3: 测试和优化
1. 测试完整流程
2. 性能优化（大文件处理）
3. 文档更新

## 验证标准

1. **日志格式正确** — `.traces/` 中的 JSONL 可被正确解析
2. **缓存分析准确** — 命中率计算与 Anthropic API 返回一致
3. **Diff 高亮正确** — 能准确识别 system prompt、messages、tools 的变化
4. **性能可接受** — 读取 1000 条记录 < 2 秒
5. **原有功能不受影响** — `.logs` 和 `log_viewer.html` 行为不变

## 未来扩展

- **实时推送** — 如果需要，可以添加 SSE/WebSocket 支持
- **成本计算** — 根据 token 数量估算费用
- **导出功能** — 导出 CSV/JSON 供进一步分析
- **告警规则** — 当缓存命中率低于阈值时高亮提示
