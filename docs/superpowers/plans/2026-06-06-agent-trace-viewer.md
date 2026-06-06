# Agent Trace Viewer 实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 为 NovelAgent 添加完整的请求级可观测性，通过独立的 trace 日志和 Web 仪表盘诊断缓存命中率问题

**Architecture:** 独立进程架构 — Python 主进程写 JSONL 到 `.traces/` 目录，浏览器单页应用读取并可视化。原有 `.logs` 完全不受影响。

**Tech Stack:** Python 3.9+ (trace_logging.py), 原生 HTML/CSS/JavaScript (trace_viewer.html), Canvas API (图表)

---

## 文件结构

| 文件 | 操作 | 职责 |
|------|------|------|
| `trace_logging.py` | 新增 | 追踪日志模块，记录完整请求 payload |
| `s_full.py:4090-4110` | 修改 | 在 API 调用前后集成 trace 记录 |
| `tests/test_trace_logging.py` | 新增 | trace_logging 单元测试 |
| `trace_viewer.html` | 新增 | 单页仪表盘，可视化分析 trace 数据 |

---

## Task 1: 创建 trace_logging.py 基础框架

**Files:**
- Create: `trace_logging.py`
- Test: `tests/test_trace_logging.py`

- [ ] **Step 1: 编写 TraceLogger 基础测试**

```python
# tests/test_trace_logging.py
"""trace_logging.py 单元测试"""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from trace_logging import TraceLogger


class TestTraceLoggerInit(unittest.TestCase):
    """TraceLogger 初始化测试"""

    def test_disabled_by_default(self):
        """默认禁用"""
        with tempfile.TemporaryDirectory() as tmpdir:
            logger = TraceLogger(log_dir=tmpdir)
            self.assertFalse(logger.enabled)

    def test_enabled_via_parameter(self):
        """通过参数启用"""
        with tempfile.TemporaryDirectory() as tmpdir:
            logger = TraceLogger(enabled=True, log_dir=tmpdir)
            self.assertTrue(logger.enabled)

    def test_enabled_via_env_var(self):
        """通过环境变量启用"""
        with tempfile.TemporaryDirectory() as tmpdir:
            with patch.dict(os.environ, {"NOVEL_AGENT_TRACE": "1"}):
                logger = TraceLogger(log_dir=tmpdir)
                self.assertTrue(logger.enabled)

    def test_log_dir_created(self):
        """启用时创建日志目录"""
        with tempfile.TemporaryDirectory() as tmpdir:
            log_dir = os.path.join(tmpdir, "traces")
            logger = TraceLogger(enabled=True, log_dir=log_dir)
            self.assertTrue(os.path.exists(log_dir))


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: 运行测试验证失败**

```bash
python -m unittest tests/test_trace_logging.py -v
```

预期输出：`ModuleNotFoundError: No module named 'trace_logging'`

- [ ] **Step 3: 实现 TraceLogger 基础框架**

```python
# trace_logging.py
"""追踪日志模块 — 记录完整的请求 payload 用于缓存分析"""

import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional


class TraceLogger:
    """记录完整的请求 payload 用于缓存分析

    与 runtime_logging.py 独立，写入 .traces/ 目录。
    通过 NOVEL_AGENT_TRACE=1 环境变量或 enabled 参数启用。
    """

    def __init__(
        self,
        enabled: Optional[bool] = None,
        log_dir: str = ".traces",
    ):
        if enabled is None:
            enabled = os.environ.get("NOVEL_AGENT_TRACE", "").lower() in ("1", "true", "yes")
        self.enabled = enabled
        self.log_dir = Path(log_dir)
        self._session_id: Optional[str] = None
        self._seq: int = 0
        self._file = None

        if self.enabled:
            self.log_dir.mkdir(parents=True, exist_ok=True)

    def start_session(self, session_id: str, model: str) -> None:
        """开始新的 trace session"""
        if not self.enabled:
            return

        self._session_id = session_id
        self._seq = 0

        # 创建 session 文件
        date_str = datetime.now().strftime("%Y%m%d")
        date_dir = self.log_dir / date_str
        date_dir.mkdir(parents=True, exist_ok=True)

        filename = f"session_{session_id}.jsonl"
        self._file = open(date_dir / filename, "w", encoding="utf-8")

        self._write_event("trace_session_start", {
            "session_id": session_id,
            "model": model,
        })

    def end_session(self, total_requests: int) -> None:
        """结束 trace session"""
        if not self.enabled or not self._file:
            return

        self._write_event("trace_session_end", {
            "session_id": self._session_id,
            "total_requests": total_requests,
        })

        self._file.close()
        self._file = None

    def _write_event(self, event: str, data: Dict[str, Any]) -> None:
        """写入一条 JSONL 记录"""
        if not self._file:
            return

        self._seq += 1
        now = datetime.now(timezone.utc)

        record = {
            "ts": now.isoformat(),
            "epoch_ms": int(now.timestamp() * 1000),
            "session_id": self._session_id,
            "seq": self._seq,
            "event": event,
            "data": data,
        }

        self._file.write(json.dumps(record, ensure_ascii=False) + "\n")
        self._file.flush()


if __name__ == "__main__":
    # 简单的手动测试
    logger = TraceLogger(enabled=True, log_dir=".traces_test")
    logger.start_session("test-session", "test-model")
    logger.end_session(0)
    print("TraceLogger 基础测试通过")
```

- [ ] **Step 4: 运行测试验证通过**

```bash
python -m unittest tests/test_trace_logging.py -v
```

预期输出：`OK`（4 个测试全部通过）

- [ ] **Step 5: 提交**

```bash
git add trace_logging.py tests/test_trace_logging.py
git commit -m "feat(trace): add TraceLogger basic framework with session lifecycle"
```

---

## Task 2: 添加请求/响应日志方法

**Files:**
- Modify: `trace_logging.py`
- Modify: `tests/test_trace_logging.py`

- [ ] **Step 1: 编写请求/响应日志测试**

```python
# 在 tests/test_trace_logging.py 中添加

class TestTraceLoggerRequestResponse(unittest.TestCase):
    """请求/响应日志测试"""

    def _create_logger(self, tmpdir):
        """创建启用的 logger"""
        logger = TraceLogger(enabled=True, log_dir=tmpdir)
        logger.start_session("test-session", "test-model")
        return logger

    def _read_events(self, tmpdir):
        """读取所有事件"""
        events = []
        for path in Path(tmpdir).rglob("*.jsonl"):
            with open(path, "r", encoding="utf-8") as f:
                for line in f:
                    if line.strip():
                        events.append(json.loads(line))
        return events

    def test_log_request(self):
        """记录 API 请求"""
        with tempfile.TemporaryDirectory() as tmpdir:
            logger = self._create_logger(tmpdir)

            logger.log_request(
                agent="lead",
                request_id="req_001",
                payload={
                    "system_prompt": "你是 lead agent",
                    "tools": [{"name": "read_file"}],
                    "messages": [{"role": "user", "content": "你好"}],
                    "metadata": {
                        "system_prompt_len": 10,
                        "tool_count": 1,
                        "message_count": 1,
                    },
                },
            )

            events = self._read_events(tmpdir)
            request_events = [e for e in events if e["event"] == "trace_request"]
            self.assertEqual(len(request_events), 1)

            event = request_events[0]
            self.assertEqual(event["agent"], "lead")
            self.assertEqual(event["data"]["request_id"], "req_001")
            self.assertEqual(event["data"]["system_prompt"], "你是 lead agent")
            self.assertEqual(len(event["data"]["tools"]), 1)
            self.assertEqual(len(event["data"]["messages"]), 1)

    def test_log_response(self):
        """记录 API 响应"""
        with tempfile.TemporaryDirectory() as tmpdir:
            logger = self._create_logger(tmpdir)

            logger.log_response(
                agent="lead",
                request_id="req_001",
                response={
                    "stop_reason": "tool_use",
                    "usage": {
                        "input_tokens": 45000,
                        "output_tokens": 1200,
                        "cache_creation_input_tokens": 10000,
                        "cache_read_input_tokens": 35000,
                    },
                    "content_summary": {
                        "text_blocks": 2,
                        "thinking_blocks": 1,
                        "tool_use_blocks": 3,
                    },
                    "duration_ms": 2333,
                },
            )

            events = self._read_events(tmpdir)
            response_events = [e for e in events if e["event"] == "trace_response"]
            self.assertEqual(len(response_events), 1)

            event = response_events[0]
            self.assertEqual(event["agent"], "lead")
            self.assertEqual(event["data"]["request_id"], "req_001")
            self.assertEqual(event["data"]["usage"]["cache_read_input_tokens"], 35000)

    def test_request_response_pair(self):
        """请求和响应通过 request_id 关联"""
        with tempfile.TemporaryDirectory() as tmpdir:
            logger = self._create_logger(tmpdir)

            logger.log_request(
                agent="lead",
                request_id="req_002",
                payload={"system_prompt": "test", "tools": [], "messages": [], "metadata": {}},
            )
            logger.log_response(
                agent="lead",
                request_id="req_002",
                response={"stop_reason": "end_turn", "usage": {}, "content_summary": {}, "duration_ms": 100},
            )

            events = self._read_events(tmpdir)
            request_ids = [e["data"]["request_id"] for e in events if "request_id" in e.get("data", {})]
            self.assertEqual(len(request_ids), 2)
            self.assertEqual(request_ids[0], request_ids[1])

    def test_disabled_no_write(self):
        """禁用时不写入文件"""
        with tempfile.TemporaryDirectory() as tmpdir:
            logger = TraceLogger(enabled=False, log_dir=tmpdir)
            logger.log_request(agent="lead", request_id="req_003", payload={})

            events = self._read_events(tmpdir)
            self.assertEqual(len(events), 0)
```

- [ ] **Step 2: 运行测试验证失败**

```bash
python -m unittest tests.test_trace_logging.TestTraceLoggerRequestResponse -v
```

预期输出：`AttributeError: 'TraceLogger' object has no attribute 'log_request'`

- [ ] **Step 3: 实现请求/响应日志方法**

```python
# 在 trace_logging.py 的 TraceLogger 类中添加

    def log_request(self, agent: str, request_id: str, payload: Dict[str, Any]) -> None:
        """记录完整的 API 请求

        Args:
            agent: agent 名称 (lead/plan_agent/writer_agent/subagent)
            request_id: 请求唯一 ID
            payload: 完整请求 payload，包含 system_prompt, tools, messages, metadata
        """
        if not self.enabled:
            return

        self._write_event("trace_request", {
            "request_id": request_id,
            "agent": agent,
            "model": payload.get("model", "unknown"),
            "system_prompt": payload.get("system_prompt", ""),
            "tools": payload.get("tools", []),
            "messages": payload.get("messages", []),
            "metadata": payload.get("metadata", {}),
        })

    def log_response(self, agent: str, request_id: str, response: Dict[str, Any]) -> None:
        """记录 API 响应和 usage

        Args:
            agent: agent 名称
            request_id: 请求唯一 ID（与 log_request 对应）
            response: 响应数据，包含 stop_reason, usage, content_summary, duration_ms
        """
        if not self.enabled:
            return

        self._write_event("trace_response", {
            "request_id": request_id,
            "agent": agent,
            "stop_reason": response.get("stop_reason", "unknown"),
            "usage": response.get("usage", {}),
            "content_summary": response.get("content_summary", {}),
            "duration_ms": response.get("duration_ms", 0),
        })
```

- [ ] **Step 4: 运行测试验证通过**

```bash
python -m unittest tests.test_trace_logging -v
```

预期输出：`OK`（8 个测试全部通过）

- [ ] **Step 5: 提交**

```bash
git add trace_logging.py tests/test_trace_logging.py
git commit -m "feat(trace): add log_request and log_response methods"
```

---

## Task 3: 添加上下文压缩事件

**Files:**
- Modify: `trace_logging.py`
- Modify: `tests/test_trace_logging.py`

- [ ] **Step 1: 编写上下文压缩事件测试**

```python
# 在 tests/test_trace_logging.py 中添加

class TestTraceLoggerCompaction(unittest.TestCase):
    """上下文压缩事件测试"""

    def test_log_context_compaction(self):
        """记录上下文压缩事件"""
        with tempfile.TemporaryDirectory() as tmpdir:
            logger = TraceLogger(enabled=True, log_dir=tmpdir)
            logger.start_session("test-session", "test-model")

            logger.log_context_compaction(
                agent="lead",
                before_tokens=480000,
                after_tokens=120000,
                tier=3,
                summary="压缩了 360k tokens 的历史消息",
            )

            # 读取事件
            events = []
            for path in Path(tmpdir).rglob("*.jsonl"):
                with open(path, "r", encoding="utf-8") as f:
                    for line in f:
                        if line.strip():
                            events.append(json.loads(line))

            compaction_events = [e for e in events if e["event"] == "trace_context_compaction"]
            self.assertEqual(len(compaction_events), 1)

            event = compaction_events[0]
            self.assertEqual(event["agent"], "lead")
            self.assertEqual(event["data"]["before_tokens"], 480000)
            self.assertEqual(event["data"]["after_tokens"], 120000)
            self.assertEqual(event["data"]["tier"], 3)
```

- [ ] **Step 2: 运行测试验证失败**

```bash
python -m unittest tests.test_trace_logging.TestTraceLoggerCompaction -v
```

预期输出：`AttributeError: 'TraceLogger' object has no attribute 'log_context_compaction'`

- [ ] **Step 3: 实现上下文压缩事件方法**

```python
# 在 trace_logging.py 的 TraceLogger 类中添加

    def log_context_compaction(
        self,
        agent: str,
        before_tokens: int,
        after_tokens: int,
        tier: int,
        summary: str = "",
    ) -> None:
        """记录上下文压缩事件

        Args:
            agent: agent 名称
            before_tokens: 压缩前 token 数
            after_tokens: 压缩后 token 数
            tier: 压缩级别 (1/2/3)
            summary: 压缩摘要
        """
        if not self.enabled:
            return

        self._write_event("trace_context_compaction", {
            "agent": agent,
            "before_tokens": before_tokens,
            "after_tokens": after_tokens,
            "reduction_tokens": before_tokens - after_tokens,
            "reduction_pct": round((before_tokens - after_tokens) / before_tokens * 100, 1) if before_tokens > 0 else 0,
            "tier": tier,
            "summary": summary,
        })
```

- [ ] **Step 4: 运行测试验证通过**

```bash
python -m unittest tests.test_trace_logging -v
```

预期输出：`OK`（9 个测试全部通过）

- [ ] **Step 5: 提交**

```bash
git add trace_logging.py tests/test_trace_logging.py
git commit -m "feat(trace): add context compaction event logging"
```

---

## Task 4: 在 s_full.py 中集成 trace 记录

**Files:**
- Modify: `s_full.py:4090-4110` (API 调用前后)
- Modify: `s_full.py:1-50` (导入和初始化)

- [ ] **Step 1: 在 s_full.py 顶部添加导入和初始化**

```python
# 在 s_full.py 顶部的导入区域添加
from trace_logging import TraceLogger

# 在 RuntimeLogger 初始化附近添加
TRACE = TraceLogger()  # 从 NOVEL_AGENT_TRACE 环境变量读取配置
```

- [ ] **Step 2: 在 agent_loop 中添加 session 生命周期**

```python
# 在 agent_loop 函数开头添加
TRACE.start_session(session_id=SESSION_ID, model=MODEL_RUNTIME.current.id)

# 在 agent_loop 函数结尾添加
TRACE.end_session(total_requests=request_count)
```

- [ ] **Step 3: 在 API 调用前后添加 trace 记录**

```python
# 在 stream_messages_create 调用前（约第 4090 行）
request_id = f"req_{uuid.uuid4().hex[:8]}"
TRACE.log_request(
    agent=current_agent,
    request_id=request_id,
    payload={
        "model": MODEL_RUNTIME.current.id,
        "system_prompt": system_prompt,
        "tools": tools,
        "messages": messages,
        "metadata": {
            "system_prompt_len": len(system_prompt),
            "tool_count": len(tools),
            "message_count": len(messages),
        },
    },
)

# 记录开始时间
trace_start_time = time.time()

# ... stream_messages_create 调用 ...

# 在 stream_messages_create 调用后（约第 4110 行）
elapsed_ms = int((time.time() - trace_start_time) * 1000)
TRACE.log_response(
    agent=current_agent,
    request_id=request_id,
    response={
        "stop_reason": response.stop_reason,
        "usage": {
            "input_tokens": response.usage.input_tokens,
            "output_tokens": response.usage.output_tokens,
            "cache_creation_input_tokens": response.usage.cache_creation_input_tokens,
            "cache_read_input_tokens": response.usage.cache_read_input_tokens,
        },
        "content_summary": {
            "text_blocks": sum(1 for b in response.content if b.type == "text"),
            "thinking_blocks": sum(1 for b in response.content if b.type == "thinking"),
            "tool_use_blocks": sum(1 for b in response.content if b.type == "tool_use"),
        },
        "duration_ms": elapsed_ms,
    },
)
```

- [ ] **Step 4: 在 auto_compact 中添加 trace 记录**

```python
# 在 auto_compact 函数中，压缩完成后添加
TRACE.log_context_compaction(
    agent=current_agent,
    before_tokens=before_tokens,
    after_tokens=after_tokens,
    tier=3,
    summary=summary_text[:200] if summary_text else "",
)
```

- [ ] **Step 5: 验证集成**

```bash
# 启用 trace 运行一次
NOVEL_AGENT_TRACE=1 python s_full.py
# 输入一些测试内容，然后退出
# 检查 .traces/ 目录是否有文件生成
ls -la .traces/
```

- [ ] **Step 6: 提交**

```bash
git add s_full.py
git commit -m "feat(trace): integrate TraceLogger into s_full.py agent loop"
```

---

## Task 5: 创建 trace_viewer.html 基础框架

**Files:**
- Create: `trace_viewer.html`

- [ ] **Step 1: 创建 HTML 基础结构**

```html
<!-- trace_viewer.html -->
<!DOCTYPE html>
<html lang="zh-CN">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Agent Trace Viewer</title>
    <style>
        * {
            margin: 0;
            padding: 0;
            box-sizing: border-box;
        }

        body {
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
            background: #1a1a2e;
            color: #e0e0e0;
            line-height: 1.6;
        }

        .header {
            background: #16213e;
            padding: 16px 24px;
            display: flex;
            justify-content: space-between;
            align-items: center;
            border-bottom: 1px solid #0f3460;
        }

        .header h1 {
            font-size: 20px;
            color: #e94560;
        }

        .controls {
            display: flex;
            gap: 12px;
            align-items: center;
        }

        button {
            background: #0f3460;
            color: #e0e0e0;
            border: 1px solid #533483;
            padding: 8px 16px;
            border-radius: 4px;
            cursor: pointer;
            font-size: 14px;
        }

        button:hover {
            background: #533483;
        }

        select {
            background: #16213e;
            color: #e0e0e0;
            border: 1px solid #0f3460;
            padding: 8px 12px;
            border-radius: 4px;
            font-size: 14px;
        }

        .main {
            display: flex;
            height: calc(100vh - 60px);
        }

        .sidebar {
            width: 250px;
            background: #16213e;
            border-right: 1px solid #0f3460;
            overflow-y: auto;
            padding: 16px;
        }

        .content {
            flex: 1;
            overflow-y: auto;
            padding: 24px;
        }

        .stats-grid {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
            gap: 16px;
            margin-bottom: 24px;
        }

        .stat-card {
            background: #16213e;
            padding: 16px;
            border-radius: 8px;
            border: 1px solid #0f3460;
        }

        .stat-card h3 {
            font-size: 14px;
            color: #888;
            margin-bottom: 8px;
        }

        .stat-card .value {
            font-size: 28px;
            font-weight: bold;
            color: #e94560;
        }

        .stat-card .label {
            font-size: 12px;
            color: #666;
        }

        table {
            width: 100%;
            border-collapse: collapse;
            background: #16213e;
            border-radius: 8px;
            overflow: hidden;
        }

        th {
            background: #0f3460;
            padding: 12px 16px;
            text-align: left;
            font-size: 13px;
            color: #888;
        }

        td {
            padding: 12px 16px;
            border-bottom: 1px solid #1a1a2e;
            font-size: 14px;
        }

        tr:hover {
            background: #1a1a3e;
        }

        .cache-hit {
            color: #4caf50;
        }

        .cache-miss {
            color: #f44336;
        }

        .empty-state {
            text-align: center;
            padding: 60px 20px;
            color: #666;
        }

        .empty-state h2 {
            margin-bottom: 12px;
        }
    </style>
</head>
<body>
    <div class="header">
        <h1>🔍 Agent Trace Viewer</h1>
        <div class="controls">
            <input type="file" id="dirInput" webkitdirectory directory multiple>
            <button id="refreshBtn">🔄 刷新</button>
            <select id="sessionFilter">
                <option value="">所有 Session</option>
            </select>
            <select id="agentFilter">
                <option value="">所有 Agent</option>
            </select>
        </div>
    </div>

    <div class="main">
        <div class="sidebar">
            <h3>📊 Agent 统计</h3>
            <div id="agentStats"></div>
        </div>

        <div class="content">
            <div id="statsGrid" class="stats-grid"></div>
            <div id="requestTable"></div>
        </div>
    </div>

    <script>
        // 状态管理
        const state = {
            traces: [],
            sessions: new Set(),
            agents: new Set(),
            currentSession: '',
            currentAgent: '',
        };

        // DOM 元素
        const elements = {
            dirInput: document.getElementById('dirInput'),
            refreshBtn: document.getElementById('refreshBtn'),
            sessionFilter: document.getElementById('sessionFilter'),
            agentFilter: document.getElementById('agentFilter'),
            statsGrid: document.getElementById('statsGrid'),
            requestTable: document.getElementById('requestTable'),
            agentStats: document.getElementById('agentStats'),
        };

        // 初始化
        function init() {
            elements.dirInput.addEventListener('change', handleDirectorySelect);
            elements.refreshBtn.addEventListener('click', handleRefresh);
            elements.sessionFilter.addEventListener('change', handleSessionFilter);
            elements.agentFilter.addEventListener('change', handleAgentFilter);
        }

        // 处理目录选择
        function handleDirectorySelect(event) {
            const files = Array.from(event.target.files);
            loadTraces(files);
        }

        // 处理刷新
        function handleRefresh() {
            if (elements.dirInput.files.length > 0) {
                loadTraces(Array.from(elements.dirInput.files));
            }
        }

        // 加载 trace 文件
        async function loadTraces(files) {
            state.traces = [];
            state.sessions.clear();
            state.agents.clear();

            const jsonlFiles = files.filter(f => f.name.endsWith('.jsonl'));

            for (const file of jsonlFiles) {
                const text = await file.text();
                const lines = text.split('\n').filter(l => l.trim());

                for (const line of lines) {
                    try {
                        const event = JSON.parse(line);
                        state.traces.push(event);

                        if (event.session_id) {
                            state.sessions.add(event.session_id);
                        }
                        if (event.agent) {
                            state.agents.add(event.agent);
                        }
                    } catch (e) {
                        console.warn('Failed to parse line:', e);
                    }
                }
            }

            // 按时间排序
            state.traces.sort((a, b) => a.epoch_ms - b.epoch_ms);

            updateFilters();
            render();
        }

        // 更新过滤器选项
        function updateFilters() {
            // Session 过滤器
            elements.sessionFilter.innerHTML = '<option value="">所有 Session</option>';
            for (const session of state.sessions) {
                elements.sessionFilter.innerHTML += `<option value="${session}">${session}</option>`;
            }

            // Agent 过滤器
            elements.agentFilter.innerHTML = '<option value="">所有 Agent</option>';
            for (const agent of state.agents) {
                elements.agentFilter.innerHTML += `<option value="${agent}">${agent}</option>`;
            }
        }

        // 处理过滤器变化
        function handleSessionFilter(event) {
            state.currentSession = event.target.value;
            render();
        }

        function handleAgentFilter(event) {
            state.currentAgent = event.target.value;
            render();
        }

        // 过滤 traces
        function getFilteredTraces() {
            return state.traces.filter(t => {
                if (state.currentSession && t.session_id !== state.currentSession) {
                    return false;
                }
                if (state.currentAgent && t.agent !== state.currentAgent) {
                    return false;
                }
                return true;
            });
        }

        // 渲染
        function render() {
            const filtered = getFilteredTraces();
            renderStats(filtered);
            renderAgentStats(filtered);
            renderRequestTable(filtered);
        }

        // 渲染统计卡片
        function renderStats(traces) {
            const requests = traces.filter(t => t.event === 'trace_request');
            const responses = traces.filter(t => t.event === 'trace_response');

            // 计算缓存统计
            let totalCacheRead = 0;
            let totalCacheCreate = 0;
            let totalInput = 0;

            for (const resp of responses) {
                const usage = resp.data?.usage || {};
                totalCacheRead += usage.cache_read_input_tokens || 0;
                totalCacheCreate += usage.cache_creation_input_tokens || 0;
                totalInput += usage.input_tokens || 0;
            }

            const cacheHitRate = totalInput > 0
                ? Math.round(totalCacheRead / totalInput * 100)
                : 0;

            elements.statsGrid.innerHTML = `
                <div class="stat-card">
                    <h3>总请求数</h3>
                    <div class="value">${requests.length}</div>
                    <div class="label">API 调用</div>
                </div>
                <div class="stat-card">
                    <h3>缓存命中率</h3>
                    <div class="value ${cacheHitRate > 50 ? 'cache-hit' : 'cache-miss'}">${cacheHitRate}%</div>
                    <div class="label">cache_read / input</div>
                </div>
                <div class="stat-card">
                    <h3>缓存读取</h3>
                    <div class="value">${formatTokens(totalCacheRead)}</div>
                    <div class="label">tokens</div>
                </div>
                <div class="stat-card">
                    <h3>缓存创建</h3>
                    <div class="value">${formatTokens(totalCacheCreate)}</div>
                    <div class="label">tokens</div>
                </div>
            `;
        }

        // 渲染 Agent 统计
        function renderAgentStats(traces) {
            const responses = traces.filter(t => t.event === 'trace_response');
            const agentStats = {};

            for (const resp of responses) {
                const agent = resp.agent || 'unknown';
                if (!agentStats[agent]) {
                    agentStats[agent] = {
                        requests: 0,
                        totalInput: 0,
                        totalCacheRead: 0,
                        totalDuration: 0,
                    };
                }

                const stats = agentStats[agent];
                const usage = resp.data?.usage || {};

                stats.requests++;
                stats.totalInput += usage.input_tokens || 0;
                stats.totalCacheRead += usage.cache_read_input_tokens || 0;
                stats.totalDuration += resp.data?.duration_ms || 0;
            }

            let html = '<table><tr><th>Agent</th><th>请求数</th><th>Cache %</th></tr>';

            for (const [agent, stats] of Object.entries(agentStats)) {
                const cacheRate = stats.totalInput > 0
                    ? Math.round(stats.totalCacheRead / stats.totalInput * 100)
                    : 0;

                html += `
                    <tr>
                        <td>${agent}</td>
                        <td>${stats.requests}</td>
                        <td class="${cacheRate > 50 ? 'cache-hit' : 'cache-miss'}">${cacheRate}%</td>
                    </tr>
                `;
            }

            html += '</table>';
            elements.agentStats.innerHTML = html;
        }

        // 渲染请求表格
        function renderRequestTable(traces) {
            const requests = traces.filter(t => t.event === 'trace_request');

            if (requests.length === 0) {
                elements.requestTable.innerHTML = `
                    <div class="empty-state">
                        <h2>📭 暂无数据</h2>
                        <p>选择 .traces/ 目录并点击刷新</p>
                    </div>
                `;
                return;
            }

            let html = `
                <table>
                    <tr>
                        <th>#</th>
                        <th>Agent</th>
                        <th>时间</th>
                        <th>Input</th>
                        <th>Cache %</th>
                        <th>操作</th>
                    </tr>
            `;

            // 找到对应的 response
            const responseMap = {};
            for (const resp of traces.filter(t => t.event === 'trace_response')) {
                responseMap[resp.data?.request_id] = resp;
            }

            requests.forEach((req, idx) => {
                const resp = responseMap[req.data?.request_id];
                const usage = resp?.data?.usage || {};
                const inputTokens = usage.input_tokens || 0;
                const cacheRead = usage.cache_read_input_tokens || 0;
                const cacheRate = inputTokens > 0
                    ? Math.round(cacheRead / inputTokens * 100)
                    : 0;

                const time = new Date(req.epoch_ms).toLocaleTimeString();

                html += `
                    <tr>
                        <td>${idx + 1}</td>
                        <td>${req.agent || '-'}</td>
                        <td>${time}</td>
                        <td>${formatTokens(inputTokens)}</td>
                        <td class="${cacheRate > 50 ? 'cache-hit' : 'cache-miss'}">${cacheRate}%</td>
                        <td><button onclick="showDetail('${req.data?.request_id}')">详情</button></td>
                    </tr>
                `;
            });

            html += '</table>';
            elements.requestTable.innerHTML = html;
        }

        // 格式化 token 数量
        function formatTokens(tokens) {
            if (tokens >= 1000) {
                return (tokens / 1000).toFixed(1) + 'k';
            }
            return tokens.toString();
        }

        // 显示详情（占位）
        function showDetail(requestId) {
            alert('详情功能将在后续任务中实现: ' + requestId);
        }

        // 启动
        init();
    </script>
</body>
</html>
```

- [ ] **Step 2: 测试基础功能**

```bash
# 在浏览器中打开 trace_viewer.html
# 选择 .traces/ 目录
# 验证界面正常显示
```

- [ ] **Step 3: 提交**

```bash
git add trace_viewer.html
git commit -m "feat(trace): create trace_viewer.html basic framework"
```

---

## Task 6: 实现请求详情视图

**Files:**
- Modify: `trace_viewer.html`

- [ ] **Step 1: 添加详情视图的 CSS**

```css
/* 在 <style> 标签中添加 */

.detail-modal {
    display: none;
    position: fixed;
    top: 0;
    left: 0;
    width: 100%;
    height: 100%;
    background: rgba(0, 0, 0, 0.8);
    z-index: 1000;
    overflow-y: auto;
}

.detail-content {
    background: #16213e;
    margin: 40px auto;
    padding: 24px;
    max-width: 1200px;
    border-radius: 8px;
    border: 1px solid #0f3460;
}

.detail-header {
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-bottom: 20px;
    padding-bottom: 16px;
    border-bottom: 1px solid #0f3460;
}

.detail-header h2 {
    font-size: 18px;
}

.close-btn {
    background: #e94560;
    border: none;
    color: white;
    padding: 8px 16px;
    border-radius: 4px;
    cursor: pointer;
}

.tabs {
    display: flex;
    gap: 8px;
    margin-bottom: 16px;
}

.tab {
    background: #0f3460;
    color: #888;
    border: none;
    padding: 8px 16px;
    border-radius: 4px;
    cursor: pointer;
}

.tab.active {
    background: #533483;
    color: #e0e0e0;
}

.tab-content {
    display: none;
}

.tab-content.active {
    display: block;
}

.code-block {
    background: #1a1a2e;
    padding: 16px;
    border-radius: 4px;
    overflow-x: auto;
    font-family: "Fira Code", monospace;
    font-size: 13px;
    line-height: 1.5;
    max-height: 400px;
    overflow-y: auto;
}

.diff-added {
    background: rgba(76, 175, 80, 0.2);
    color: #4caf50;
}

.diff-removed {
    background: rgba(244, 67, 54, 0.2);
    color: #f44336;
}

.tool-list {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
}

.tool-tag {
    background: #0f3460;
    padding: 4px 12px;
    border-radius: 16px;
    font-size: 13px;
}
```

- [ ] **Step 2: 添加详情模态框 HTML**

```html
<!-- 在 </body> 前添加 -->

<div id="detailModal" class="detail-modal">
    <div class="detail-content">
        <div class="detail-header">
            <h2 id="detailTitle">请求详情</h2>
            <button class="close-btn" onclick="closeDetail()">✕ 关闭</button>
        </div>

        <div class="tabs">
            <button class="tab active" onclick="switchTab('system')">System Prompt</button>
            <button class="tab" onclick="switchTab('tools')">Tools</button>
            <button class="tab" onclick="switchTab('messages')">Messages</button>
            <button class="tab" onclick="switchTab('response')">Response</button>
            <button class="tab" onclick="switchTab('diff')">Diff</button>
        </div>

        <div id="tabSystem" class="tab-content active">
            <div id="systemPromptContent" class="code-block"></div>
        </div>

        <div id="tabTools" class="tab-content">
            <div id="toolsContent"></div>
        </div>

        <div id="tabMessages" class="tab-content">
            <div id="messagesContent"></div>
        </div>

        <div id="tabResponse" class="tab-content">
            <div id="responseContent" class="code-block"></div>
        </div>

        <div id="tabDiff" class="tab-content">
            <div id="diffContent"></div>
        </div>
    </div>
</div>
```

- [ ] **Step 3: 实现详情查看 JavaScript**

```javascript
// 在 <script> 标签中添加

// 显示详情
function showDetail(requestId) {
    const request = state.traces.find(
        t => t.event === 'trace_request' && t.data?.request_id === requestId
    );
    const response = state.traces.find(
        t => t.event === 'trace_response' && t.data?.request_id === requestId
    );

    if (!request) {
        alert('未找到请求数据');
        return;
    }

    // 更新标题
    document.getElementById('detailTitle').textContent =
        `请求详情 — ${request.agent} — ${new Date(request.epoch_ms).toLocaleTimeString()}`;

    // 渲染 System Prompt
    document.getElementById('systemPromptContent').textContent =
        request.data?.system_prompt || '(空)';

    // 渲染 Tools
    const tools = request.data?.tools || [];
    let toolsHtml = `<p>共 ${tools.length} 个工具：</p><div class="tool-list">`;
    for (const tool of tools) {
        const name = tool.name || tool.function?.name || 'unknown';
        toolsHtml += `<span class="tool-tag">${name}</span>`;
    }
    toolsHtml += '</div>';
    document.getElementById('toolsContent').innerHTML = toolsHtml;

    // 渲染 Messages
    const messages = request.data?.messages || [];
    let messagesHtml = `<p>共 ${messages.length} 条消息：</p>`;
    for (let i = 0; i < messages.length; i++) {
        const msg = messages[i];
        const role = msg.role || 'unknown';
        const content = typeof msg.content === 'string'
            ? msg.content
            : JSON.stringify(msg.content, null, 2);

        messagesHtml += `
            <div style="margin-bottom: 12px; padding: 12px; background: #1a1a2e; border-radius: 4px;">
                <div style="color: #888; font-size: 12px; margin-bottom: 4px;">
                    [${i + 1}] ${role}
                </div>
                <div style="font-family: monospace; white-space: pre-wrap; max-height: 200px; overflow-y: auto;">
                    ${escapeHtml(content.substring(0, 1000))}${content.length > 1000 ? '\n...(截断)' : ''}
                </div>
            </div>
        `;
    }
    document.getElementById('messagesContent').innerHTML = messagesHtml;

    // 渲染 Response
    if (response) {
        const responseData = {
            stop_reason: response.data?.stop_reason,
            usage: response.data?.usage,
            content_summary: response.data?.content_summary,
            duration_ms: response.data?.duration_ms,
        };
        document.getElementById('responseContent').textContent =
            JSON.stringify(responseData, null, 2);
    } else {
        document.getElementById('responseContent').textContent = '(无响应数据)';
    }

    // 渲染 Diff（与前一个请求对比）
    renderDiff(requestId);

    // 显示模态框
    document.getElementById('detailModal').style.display = 'block';
}

// 关闭详情
function closeDetail() {
    document.getElementById('detailModal').style.display = 'none';
}

// 切换 Tab
function switchTab(tabName) {
    // 隐藏所有 tab content
    document.querySelectorAll('.tab-content').forEach(el => {
        el.classList.remove('active');
    });

    // 移除所有 tab active 状态
    document.querySelectorAll('.tab').forEach(el => {
        el.classList.remove('active');
    });

    // 显示选中的 tab
    document.getElementById('tab' + tabName.charAt(0).toUpperCase() + tabName.slice(1))
        .classList.add('active');

    // 设置 active tab
    event.target.classList.add('active');
}

// 渲染 Diff
function renderDiff(requestId) {
    const requests = state.traces.filter(t => t.event === 'trace_request');
    const currentIdx = requests.findIndex(t => t.data?.request_id === requestId);

    if (currentIdx <= 0) {
        document.getElementById('diffContent').innerHTML =
            '<p style="color: #888;">这是第一个请求，无法对比</p>';
        return;
    }

    const prevRequest = requests[currentIdx - 1];
    const currentRequest = requests[currentIdx];

    let diffHtml = '<h3>与上一次请求对比</h3>';

    // System Prompt diff
    const prevSystem = prevRequest.data?.system_prompt || '';
    const currSystem = currentRequest.data?.system_prompt || '';

    if (prevSystem === currSystem) {
        diffHtml += '<p>✅ System Prompt: 无变化</p>';
    } else {
        diffHtml += '<p>⚠️ System Prompt: 有变化</p>';
        diffHtml += '<div class="code-block">';
        diffHtml += generateDiff(prevSystem, currSystem);
        diffHtml += '</div>';
    }

    // Tools diff
    const prevTools = (prevRequest.data?.tools || []).map(t => t.name || t.function?.name).sort();
    const currTools = (currentRequest.data?.tools || []).map(t => t.name || t.function?.name).sort();

    if (JSON.stringify(prevTools) === JSON.stringify(currTools)) {
        diffHtml += '<p>✅ Tools: 无变化</p>';
    } else {
        diffHtml += '<p>⚠️ Tools: 有变化</p>';
        const added = currTools.filter(t => !prevTools.includes(t));
        const removed = prevTools.filter(t => !currTools.includes(t));
        if (added.length > 0) {
            diffHtml += `<p class="diff-added">+ 新增: ${added.join(', ')}</p>`;
        }
        if (removed.length > 0) {
            diffHtml += `<p class="diff-removed">- 移除: ${removed.join(', ')}</p>`;
        }
    }

    // Messages diff
    const prevMsgCount = (prevRequest.data?.messages || []).length;
    const currMsgCount = (currentRequest.data?.messages || []).length;

    diffHtml += `<p>Messages: ${prevMsgCount} → ${currMsgCount} 条</p>`;

    document.getElementById('diffContent').innerHTML = diffHtml;
}

// 生成简单的 diff
function generateDiff(oldText, newText) {
    const oldLines = oldText.split('\n');
    const newLines = newText.split('\n');
    let html = '';

    const maxLen = Math.max(oldLines.length, newLines.length);
    for (let i = 0; i < maxLen; i++) {
        if (i >= oldLines.length) {
            html += `<span class="diff-added">+ ${escapeHtml(newLines[i])}</span>\n`;
        } else if (i >= newLines.length) {
            html += `<span class="diff-removed">- ${escapeHtml(oldLines[i])}</span>\n`;
        } else if (oldLines[i] !== newLines[i]) {
            html += `<span class="diff-removed">- ${escapeHtml(oldLines[i])}</span>\n`;
            html += `<span class="diff-added">+ ${escapeHtml(newLines[i])}</span>\n`;
        } else {
            html += `  ${escapeHtml(oldLines[i])}\n`;
        }
    }

    return html;
}

// HTML 转义
function escapeHtml(text) {
    const div = document.createElement('div');
    div.textContent = text;
    return div.innerHTML;
}
```

- [ ] **Step 4: 测试详情功能**

```bash
# 在浏览器中打开 trace_viewer.html
# 选择包含 trace 数据的 .traces/ 目录
# 点击某个请求的"详情"按钮
# 验证详情模态框正常显示
# 验证各个 Tab 切换正常
# 验证 Diff 功能正常
```

- [ ] **Step 5: 提交**

```bash
git add trace_viewer.html
git commit -m "feat(trace): implement request detail view with diff"
```

---

## Task 7: 添加缓存命中率趋势图

**Files:**
- Modify: `trace_viewer.html`

- [ ] **Step 1: 添加图表容器**

```html
<!-- 在 statsGrid 后添加 -->
<div id="chartContainer" style="background: #16213e; padding: 16px; border-radius: 8px; margin-bottom: 24px;">
    <h3 style="margin-bottom: 12px;">📈 缓存命中率趋势</h3>
    <canvas id="cacheChart" height="200"></canvas>
</div>
```

- [ ] **Step 2: 实现 Canvas 图表**

```javascript
// 在 <script> 标签中添加

// 渲染缓存命中率趋势图
function renderCacheChart(traces) {
    const canvas = document.getElementById('cacheChart');
    const ctx = canvas.getContext('2d');

    // 获取响应事件
    const responses = traces
        .filter(t => t.event === 'trace_response')
        .sort((a, b) => a.epoch_ms - b.epoch_ms);

    if (responses.length === 0) {
        ctx.clearRect(0, 0, canvas.width, canvas.height);
        ctx.fillStyle = '#888';
        ctx.font = '14px sans-serif';
        ctx.textAlign = 'center';
        ctx.fillText('暂无数据', canvas.width / 2, canvas.height / 2);
        return;
    }

    // 计算每个请求的缓存命中率
    const data = responses.map((r, idx) => {
        const usage = r.data?.usage || {};
        const input = usage.input_tokens || 0;
        const cacheRead = usage.cache_read_input_tokens || 0;
        return {
            index: idx + 1,
            rate: input > 0 ? Math.round(cacheRead / input * 100) : 0,
            agent: r.agent,
        };
    });

    // Canvas 设置
    const width = canvas.width;
    const height = canvas.height;
    const padding = { top: 20, right: 20, bottom: 40, left: 50 };
    const chartWidth = width - padding.left - padding.right;
    const chartHeight = height - padding.top - padding.bottom;

    // 清空画布
    ctx.clearRect(0, 0, width, height);

    // 绘制背景
    ctx.fillStyle = '#1a1a2e';
    ctx.fillRect(0, 0, width, height);

    // 绘制网格线
    ctx.strokeStyle = '#0f3460';
    ctx.lineWidth = 0.5;

    for (let i = 0; i <= 4; i++) {
        const y = padding.top + (chartHeight / 4) * i;
        ctx.beginPath();
        ctx.moveTo(padding.left, y);
        ctx.lineTo(width - padding.right, y);
        ctx.stroke();

        // Y 轴标签
        ctx.fillStyle = '#888';
        ctx.font = '11px sans-serif';
        ctx.textAlign = 'right';
        ctx.fillText((100 - i * 25) + '%', padding.left - 8, y + 4);
    }

    // 绘制数据点和连线
    if (data.length > 0) {
        const xStep = chartWidth / (data.length - 1 || 1);

        // 绘制连线
        ctx.beginPath();
        ctx.strokeStyle = '#e94560';
        ctx.lineWidth = 2;

        data.forEach((d, idx) => {
            const x = padding.left + idx * xStep;
            const y = padding.top + chartHeight * (1 - d.rate / 100);

            if (idx === 0) {
                ctx.moveTo(x, y);
            } else {
                ctx.lineTo(x, y);
            }
        });

        ctx.stroke();

        // 绘制数据点
        data.forEach((d, idx) => {
            const x = padding.left + idx * xStep;
            const y = padding.top + chartHeight * (1 - d.rate / 100);

            ctx.beginPath();
            ctx.arc(x, y, 4, 0, Math.PI * 2);
            ctx.fillStyle = d.rate > 50 ? '#4caf50' : '#f44336';
            ctx.fill();
            ctx.strokeStyle = '#16213e';
            ctx.lineWidth = 2;
            ctx.stroke();
        });

        // X 轴标签（每隔几个显示）
        const labelInterval = Math.max(1, Math.floor(data.length / 10));
        data.forEach((d, idx) => {
            if (idx % labelInterval === 0) {
                const x = padding.left + idx * xStep;
                ctx.fillStyle = '#888';
                ctx.font = '11px sans-serif';
                ctx.textAlign = 'center';
                ctx.fillText('#' + d.index, x, height - 10);
            }
        });
    }
}

// 在 render() 函数中调用
function render() {
    const filtered = getFilteredTraces();
    renderStats(filtered);
    renderAgentStats(filtered);
    renderCacheChart(filtered);
    renderRequestTable(filtered);
}
```

- [ ] **Step 3: 处理 Canvas 响应式**

```javascript
// 在 init() 中添加

// Canvas 响应式
function resizeCanvas() {
    const canvas = document.getElementById('cacheChart');
    const container = canvas.parentElement;
    canvas.width = container.clientWidth - 32; // 减去 padding
    renderCacheChart(getFilteredTraces());
}

window.addEventListener('resize', resizeCanvas);

// 在 loadTraces 完成后调用
resizeCanvas();
```

- [ ] **Step 4: 测试图表功能**

```bash
# 在浏览器中打开 trace_viewer.html
# 选择包含多个请求的 trace 数据
# 验证图表正常显示
# 验证鼠标悬停显示数据点
# 验证窗口缩放时图表自适应
```

- [ ] **Step 5: 提交**

```bash
git add trace_viewer.html
git commit -m "feat(trace): add cache hit rate trend chart using Canvas"
```

---

## Task 8: 优化和清理

**Files:**
- Modify: `trace_viewer.html`
- Modify: `trace_logging.py`

- [ ] **Step 1: 添加错误处理**

```javascript
// 在 loadTraces 函数中添加

async function loadTraces(files) {
    state.traces = [];
    state.sessions.clear();
    state.agents.clear();

    const jsonlFiles = files.filter(f => f.name.endsWith('.jsonl'));

    if (jsonlFiles.length === 0) {
        alert('未找到 .jsonl 文件');
        return;
    }

    let errorCount = 0;

    for (const file of jsonlFiles) {
        try {
            const text = await file.text();
            const lines = text.split('\n').filter(l => l.trim());

            for (const line of lines) {
                try {
                    const event = JSON.parse(line);
                    state.traces.push(event);

                    if (event.session_id) {
                        state.sessions.add(event.session_id);
                    }
                    if (event.agent) {
                        state.agents.add(event.agent);
                    }
                } catch (e) {
                    errorCount++;
                }
            }
        } catch (e) {
            console.error(`Failed to read file ${file.name}:`, e);
            alert(`读取文件失败: ${file.name}`);
        }
    }

    if (errorCount > 0) {
        console.warn(`解析了 ${errorCount} 行失败的数据`);
    }

    // 按时间排序
    state.traces.sort((a, b) => a.epoch_ms - b.epoch_ms);

    updateFilters();
    resizeCanvas();
    render();
}
```

- [ ] **Step 2: 添加加载状态指示**

```javascript
// 在 loadTraces 开始和结束时显示加载状态

async function loadTraces(files) {
    // 显示加载状态
    elements.requestTable.innerHTML = `
        <div class="empty-state">
            <h2>⏳ 加载中...</h2>
            <p>正在解析 ${files.length} 个文件</p>
        </div>
    `;

    // ... 原有代码 ...

    // 加载完成
    render();
}
```

- [ ] **Step 3: 清理测试文件**

```bash
# 删除测试生成的 .traces_test 目录
rm -rf .traces_test
```

- [ ] **Step 4: 更新 .gitignore**

```bash
# 在 .gitignore 中添加
echo ".traces/" >> .gitignore
```

- [ ] **Step 5: 最终测试**

```bash
# 完整流程测试
NOVEL_AGENT_TRACE=1 python s_full.py
# 输入一些测试内容，生成 trace 数据
# 退出
# 在浏览器中打开 trace_viewer.html
# 选择 .traces/ 目录
# 验证所有功能正常
```

- [ ] **Step 6: 提交**

```bash
git add trace_viewer.html .gitignore
git commit -m "feat(trace): add error handling and loading states"
```

---

## Task 9: 文档更新

**Files:**
- Modify: `CLAUDE.md`
- Modify: `README.md` (如果存在)

- [ ] **Step 1: 在 CLAUDE.md 中添加 Trace 相关说明**

```markdown
## Trace 可观测性

项目支持完整的请求级追踪，用于诊断缓存命中率问题。

### 启用 Trace

```bash
NOVEL_AGENT_TRACE=1 python s_full.py
```

Trace 数据保存在 `.traces/` 目录，格式与 `.logs/` 类似。

### 查看 Trace

在浏览器中打开 `trace_viewer.html`，选择 `.traces/` 目录即可可视化分析。

### 功能

- Session 分组浏览
- Agent 维度分解统计
- 缓存命中率趋势图
- 请求详情查看（System Prompt / Tools / Messages）
- 请求间 Diff 对比
```

- [ ] **Step 2: 提交**

```bash
git add CLAUDE.md
git commit -m "docs: add trace observability documentation"
```

---

## 验证清单

完成所有任务后，运行以下验证：

- [ ] 单元测试通过：`python -m unittest tests/test_trace_logging.py -v`
- [ ] Trace 日志正常生成：`NOVEL_AGENT_TRACE=1 python s_full.py` 后检查 `.traces/`
- [ ] 仪表盘正常加载：浏览器打开 `trace_viewer.html` 并选择目录
- [ ] 缓存统计准确：对比 API 返回的 usage 和仪表盘显示
- [ ] Diff 功能正确：检查相邻请求的变化高亮
- [ ] 原有功能不受影响：不设置 `NOVEL_AGENT_TRACE` 时行为不变
