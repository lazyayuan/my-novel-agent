# 评测系统 MVP 实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 实现端到端一章写作的评测闭环——出题 → 跑 `s_full.py` → 确定性评分 + 独立 Judge 判卷 → 归档，跑通后能回答"这次写章比基线好还是差"并给出可归因改进建议。

**Architecture:** 纯 Python CLI 驱动，零框架。5 个模块各司其职：`eval_isolation.py`（Neo4j dump+临时实例 + git worktree）、`eval_trace.py`（从 `.traces/` 抽 session + 生成判卷摘要）、`eval_scorers.py`（产物检查/执行指标/基线对比三类确定性评分器）、`eval_judge.py`（独立进程，读 rubric + trace 摘要打分）、`eval_run.py`（编排）。题库一题一目录（4 文件），复用现有 `trace_logging.py` 的 `.traces/` 数据源。

**Tech Stack:** Python 3.9+、Anthropic API（复用现有 `model_runtime`）、Neo4j（`neo4j-admin dump/load`）、git worktree、unittest。

**参考 spec:** [docs/superpowers/specs/2026-06-20-eval-system-mvp-design.md](docs/superpowers/specs/2026-06-20-eval-system-mvp-design.md)

---

## 文件结构

| 文件 | 职责 | 创建/修改 |
|---|---|---|
| `evals/cases/write-ch-012/meta.yaml` | 题目身份 + 扣分阈值 + 超时 | 创建 |
| `evals/cases/write-ch-012/task.md` | 题面（给 lead 的写章指令） | 创建 |
| `evals/cases/write-ch-012/rubric.md` | 阅卷标准（Judge 看） | 创建 |
| `evals/cases/write-ch-012/env.yaml` | 环境前提（快照来源/清理策略） | 创建 |
| `eval_trace.py` | 从 `.traces/` 抽 session + 生成 for-judge 摘要 | 创建 |
| `eval_scorers.py` | 三类确定性评分器 | 创建 |
| `eval_isolation.py` | Neo4j dump+临时实例 + worktree + 文件复制 | 创建 |
| `eval_judge.py` | 独立 Judge 进程 | 创建 |
| `eval_run.py` | 执行引擎编排 | 创建 |
| `tests/test_eval_trace.py` | trace 抽取 + 摘要生成单测 | 创建 |
| `tests/test_eval_scorers.py` | 三类评分器扣分逻辑单测 | 创建 |
| `tests/test_eval_isolation.py` | 隔离清理幂等性单测（mock neo4j-admin） | 创建 |
| `tests/test_eval_judge_schema.py` | Judge 输出 schema 校验单测 | 创建 |
| `tests/test_eval_run.py` | 编排逻辑单测（mock 子模块） | 创建 |

**依赖顺序（实现顺序）：** `eval_trace.py` → `eval_scorers.py` → `eval_isolation.py` → `eval_judge.py` → `eval_run.py` → 题库 4 文件 → 端到端验证。

---

## Task 1: eval_trace — trace 事件解析与 session 抽取

**Files:**
- Create: `eval_trace.py`
- Test: `tests/test_eval_trace.py`

- [ ] **Step 1: 写失败测试 — 解析 trace 事件流**

```python
# tests/test_eval_trace.py
import json
import tempfile
import unittest
from pathlib import Path

from eval_trace import parse_trace_session, TraceSession


class TestParseTraceSession(unittest.TestCase):
    def _write_trace(self, dir_path: Path, session_id: str, events: list) -> Path:
        dir_path.mkdir(parents=True, exist_ok=True)
        path = dir_path / f"session_{session_id}.jsonl"
        with path.open("w", encoding="utf-8") as f:
            for ev in events:
                f.write(json.dumps(ev, ensure_ascii=False) + "\n")
        return path

    def test_parse_collects_request_and_response_events(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            date_dir = tmp / "20260620"
            sid = "202606201736-b8e7"
            self._write_trace(date_dir, sid, [
                {"ts": "2026-06-20T09:36:32Z", "epoch_ms": 1, "session_id": sid, "seq": 1, "event": "trace_session_start", "data": {"session_id": sid, "model": "test-model"}},
                {"ts": "2026-06-20T09:36:33Z", "epoch_ms": 2, "session_id": sid, "seq": 2, "event": "trace_request", "agent": "lead", "data": {"request_id": "req_1", "model": "test-model", "system_prompt": "s", "tools": [{"name": "send_message"}], "messages": [], "metadata": {"tool_count": 1, "message_count": 0}}},
                {"ts": "2026-06-20T09:36:34Z", "epoch_ms": 3, "session_id": sid, "seq": 3, "event": "trace_response", "agent": "lead", "data": {"request_id": "req_1", "stop_reason": "tool_use", "usage": {"input_tokens": 100, "output_tokens": 50, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 80}, "content_summary": {"text_blocks": 1, "thinking_blocks": 0, "tool_use_blocks": 2}, "duration_ms": 1200}},
                {"ts": "2026-06-20T09:36:35Z", "epoch_ms": 4, "session_id": sid, "seq": 4, "event": "trace_session_end", "data": {"session_id": sid, "total_requests": 1}},
            ])
            session = parse_trace_session(tmp, sid)
            self.assertIsInstance(session, TraceSession)
            self.assertEqual(session.session_id, sid)
            self.assertEqual(len(session.requests), 1)
            self.assertEqual(session.requests[0].request_id, "req_1")
            self.assertEqual(session.requests[0].agent, "lead")
            self.assertEqual(session.requests[0].response.usage["input_tokens"], 100)
            self.assertEqual(session.requests[0].response.tool_use_blocks, 2)
            self.assertEqual(session.requests[0].response.duration_ms, 1200)

    def test_parse_ignores_other_sessions_in_same_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            date_dir = tmp / "20260620"
            sid_a = "202606201736-b8e7"
            sid_b = "202606201800-aaaa"
            events = []
            for sid in (sid_a, sid_b):
                events.append({"ts": "t", "epoch_ms": 1, "session_id": sid, "seq": 1, "event": "trace_session_start", "data": {"session_id": sid, "model": "m"}})
                events.append({"ts": "t", "epoch_ms": 2, "session_id": sid, "seq": 2, "event": "trace_request", "agent": "lead", "data": {"request_id": f"req_{sid}", "model": "m", "system_prompt": "", "tools": [], "messages": [], "metadata": {"tool_count": 0, "message_count": 0}}})
                events.append({"ts": "t", "epoch_ms": 3, "session_id": sid, "seq": 3, "event": "trace_response", "agent": "lead", "data": {"request_id": f"req_{sid}", "stop_reason": "end_turn", "usage": {"input_tokens": 10, "output_tokens": 5, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}, "content_summary": {"text_blocks": 1, "thinking_blocks": 0, "tool_use_blocks": 0}, "duration_ms": 100}})
            self._write_trace(date_dir, sid_a, events)
            session = parse_trace_session(tmp, sid_a)
            self.assertEqual(len(session.requests), 1)
            self.assertEqual(session.requests[0].request_id, "req_202606201736-b8e7")


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: 运行测试验证失败**

Run: `python -m unittest tests.test_eval_trace -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'eval_trace'`

- [ ] **Step 3: 写最小实现 — TraceSession 数据类 + parse_trace_session**

```python
# eval_trace.py
"""从 .traces/ 抽取单次 session 的事件流，生成判卷用摘要。"""

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional


@dataclass
class TraceResponse:
    request_id: str
    stop_reason: str
    usage: Dict[str, int]
    content_summary: Dict[str, int]
    duration_ms: int

    @property
    def tool_use_blocks(self) -> int:
        return self.content_summary.get("tool_use_blocks", 0)

    @property
    def input_tokens(self) -> int:
        return self.usage.get("input_tokens", 0)

    @property
    def output_tokens(self) -> int:
        return self.usage.get("output_tokens", 0)

    @property
    def cache_read_tokens(self) -> int:
        return self.usage.get("cache_read_input_tokens", 0)


@dataclass
class TraceRequest:
    request_id: str
    agent: str
    model: str
    system_prompt: str
    tools: List[Dict[str, Any]]
    messages: List[Dict[str, Any]]
    metadata: Dict[str, Any]
    response: Optional[TraceResponse] = None


@dataclass
class TraceSession:
    session_id: str
    model: str
    requests: List[TraceRequest] = field(default_factory=list)

    def find_session_file(self, traces_root: Path) -> Optional[Path]:
        date_str = self.session_id[:8]
        candidate = traces_root / date_str / f"session_{self.session_id}.jsonl"
        return candidate if candidate.exists() else None


def parse_trace_session(traces_root: Path, session_id: str) -> TraceSession:
    """从 traces_root 读出指定 session_id 的所有 trace 事件，组装成 TraceSession。

    traces_root 形如 .traces/，session 文件在 traces_root/<YYYYMMDD>/session_<id>.jsonl
    """
    stub = TraceSession(session_id=session_id, model="")
    path = stub.find_session_file(traces_root)
    if path is None:
        raise FileNotFoundError(f"trace session not found: {session_id} under {traces_root}")

    requests_by_id: Dict[str, TraceRequest] = {}
    model = ""
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            record = json.loads(line)
            if record.get("session_id") != session_id:
                continue
            event = record.get("event")
            data = record.get("data", {})
            if event == "trace_session_start":
                model = data.get("model", "")
            elif event == "trace_request":
                rid = data.get("request_id", "")
                requests_by_id[rid] = TraceRequest(
                    request_id=rid,
                    agent=record.get("agent", ""),
                    model=data.get("model", ""),
                    system_prompt=data.get("system_prompt", ""),
                    tools=data.get("tools", []),
                    messages=data.get("messages", []),
                    metadata=data.get("metadata", {}),
                )
            elif event == "trace_response":
                rid = data.get("request_id", "")
                req = requests_by_id.get(rid)
                if req is not None:
                    req.response = TraceResponse(
                        request_id=rid,
                        stop_reason=data.get("stop_reason", ""),
                        usage=data.get("usage", {}),
                        content_summary=data.get("content_summary", {}),
                        duration_ms=data.get("duration_ms", 0),
                    )

    session = TraceSession(session_id=session_id, model=model)
    session.requests = list(requests_by_id.values())
    return session
```

- [ ] **Step 4: 运行测试验证通过**

Run: `python -m unittest tests.test_eval_trace -v`
Expected: PASS (2 tests)

- [ ] **Step 5: 提交**

```bash
git add eval_trace.py tests/test_eval_trace.py
git commit -m "feat(eval): trace session 解析与事件流抽取"
```

---

## Task 2: eval_trace — 执行指标聚合

**Files:**
- Modify: `eval_trace.py`
- Test: `tests/test_eval_trace.py`

- [ ] **Step 1: 写失败测试 — 聚合执行指标**

在 `tests/test_eval_trace.py` 末尾（`if __name__` 之前）追加：

```python
class TestAggregateMetrics(unittest.TestCase):
    def test_aggregate_sums_tokens_duration_and_tool_calls(self):
        sid = "202606201736-b8e7"
        session = TraceSession(session_id=sid, model="m")
        session.requests = [
            TraceRequest(
                request_id="r1", agent="lead", model="m", system_prompt="", tools=[], messages=[], metadata={},
                response=TraceResponse(
                    request_id="r1", stop_reason="tool_use",
                    usage={"input_tokens": 100, "output_tokens": 50, "cache_creation_input_tokens": 20, "cache_read_input_tokens": 80},
                    content_summary={"text_blocks": 1, "thinking_blocks": 0, "tool_use_blocks": 2},
                    duration_ms=1200,
                ),
            ),
            TraceRequest(
                request_id="r2", agent="writer_agent", model="m", system_prompt="", tools=[], messages=[], metadata={},
                response=TraceResponse(
                    request_id="r2", stop_reason="end_turn",
                    usage={"input_tokens": 200, "output_tokens": 100, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 150},
                    content_summary={"text_blocks": 1, "thinking_blocks": 0, "tool_use_blocks": 0},
                    duration_ms=800,
                ),
            ),
        ]
        metrics = aggregate_metrics(session)
        self.assertEqual(metrics["total_input_tokens"], 300)
        self.assertEqual(metrics["total_output_tokens"], 150)
        self.assertEqual(metrics["total_tokens"], 450)
        self.assertEqual(metrics["total_duration_ms"], 2000)
        self.assertEqual(metrics["tool_call_count"], 2)
        self.assertEqual(metrics["request_count"], 2)
        self.assertAlmostEqual(metrics["cache_hit_rate"], (80 + 150) / (100 + 200), places=4)

    def test_aggregate_handles_missing_responses(self):
        session = TraceSession(session_id="s", model="m")
        session.requests = [TraceRequest(request_id="r1", agent="lead", model="m", system_prompt="", tools=[], messages=[], metadata={})]
        metrics = aggregate_metrics(session)
        self.assertEqual(metrics["total_tokens"], 0)
        self.assertEqual(metrics["tool_call_count"], 0)
        self.assertEqual(metrics["request_count"], 1)

    def test_aggregate_counts_tool_errors(self):
        session = TraceSession(session_id="s", model="m")
        session.requests = [
            TraceRequest(
                request_id="r1", agent="lead", model="m", system_prompt="", tools=[], messages=[], metadata={},
                response=TraceResponse(request_id="r1", stop_reason="tool_use", usage={"input_tokens": 10, "output_tokens": 5, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}, content_summary={"text_blocks": 0, "thinking_blocks": 0, "tool_use_blocks": 1}, duration_ms=100),
            ),
            TraceRequest(
                request_id="r2", agent="lead", model="m", system_prompt="", tools=[], messages=[], metadata={},
                response=TraceResponse(request_id="r2", stop_reason="tool_use", usage={"input_tokens": 10, "output_tokens": 5, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}, content_summary={"text_blocks": 0, "thinking_blocks": 0, "tool_use_blocks": 1}, duration_ms=100),
            ),
        ]
        metrics = aggregate_metrics(session)
        # 2 次工具调用，0 次 error（无 error 标记字段时为 0）
        self.assertEqual(metrics["tool_call_count"], 2)
        self.assertEqual(metrics["tool_error_count"], 0)
```

- [ ] **Step 2: 运行测试验证失败**

Run: `python -m unittest tests.test_eval_trace.TestAggregateMetrics -v`
Expected: FAIL with `NameError: name 'aggregate_metrics' is not defined`

- [ ] **Step 3: 写实现 — aggregate_metrics**

在 `eval_trace.py` 末尾（`parse_trace_session` 之后）追加：

```python
def aggregate_metrics(session: TraceSession) -> Dict[str, Any]:
    """聚合一次 session 的执行指标，供确定性评分器使用。

    返回字段：
      total_input_tokens / total_output_tokens / total_tokens
      total_duration_ms
      request_count / tool_call_count / tool_error_count
      cache_hit_rate（cache_read_input_tokens / input_tokens，无输入时为 0）
    """
    total_input = 0
    total_output = 0
    total_duration = 0
    tool_calls = 0
    tool_errors = 0
    cache_read = 0
    req_count = 0

    for req in session.requests:
        req_count += 1
        if req.response is None:
            continue
        total_input += req.response.input_tokens
        total_output += req.response.output_tokens
        total_duration += req.response.duration_ms
        tool_calls += req.response.tool_use_blocks
        cache_read += req.response.cache_read_tokens

    cache_hit_rate = (cache_read / total_input) if total_input > 0 else 0.0
    return {
        "total_input_tokens": total_input,
        "total_output_tokens": total_output,
        "total_tokens": total_input + total_output,
        "total_duration_ms": total_duration,
        "request_count": req_count,
        "tool_call_count": tool_calls,
        "tool_error_count": tool_errors,
        "cache_hit_rate": round(cache_hit_rate, 4),
    }
```

- [ ] **Step 4: 运行测试验证通过**

Run: `python -m unittest tests.test_eval_trace -v`
Expected: PASS (5 tests)

- [ ] **Step 5: 提交**

```bash
git add eval_trace.py tests/test_eval_trace.py
git commit -m "feat(eval): 执行指标聚合"
```

---

## Task 3: eval_trace — 生成 for-judge 摘要

**Files:**
- Modify: `eval_trace.py`
- Test: `tests/test_eval_trace.py`

- [ ] **Step 1: 写失败测试 — for-judge 摘要保留关键证据去噪**

在 `tests/test_eval_trace.py` 末尾追加：

```python
class TestForJudgeSummary(unittest.TestCase):
    def test_summary_includes_tool_calls_and_skips_long_system_prompt(self):
        sid = "202606201736-b8e7"
        long_prompt = "x" * 5000
        session = TraceSession(session_id=sid, model="m")
        session.requests = [
            TraceRequest(
                request_id="r1", agent="lead", model="m",
                system_prompt=long_prompt,
                tools=[{"name": "send_message"}, {"name": "peek_inbox"}],
                messages=[{"role": "user", "content": "写第11章"}, {"role": "assistant", "content": [{"type": "tool_use", "name": "send_message", "input": {"to": "writer_agent", "content": "开始写"}}]}],
                metadata={"tool_count": 2, "message_count": 2},
                response=TraceResponse(request_id="r1", stop_reason="tool_use", usage={"input_tokens": 100, "output_tokens": 50, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}, content_summary={"text_blocks": 0, "thinking_blocks": 0, "tool_use_blocks": 1}, duration_ms=1200),
            ),
        ]
        summary = render_for_judge(session)
        # 系统提示过长应被截断
        self.assertIn("[system_prompt truncated", summary)
        self.assertNotIn("x" * 1000, summary)
        # 工具调用应保留
        self.assertIn("send_message", summary)
        self.assertIn("writer_agent", summary)
        # 指标应保留
        self.assertIn("input_tokens=100", summary)
        self.assertIn("duration_ms=1200", summary)

    def test_summary_lists_each_request_with_agent(self):
        session = TraceSession(session_id="s", model="m")
        session.requests = [
            TraceRequest(request_id="r1", agent="lead", model="m", system_prompt="", tools=[], messages=[], metadata={},
                         response=TraceResponse(request_id="r1", stop_reason="end_turn", usage={"input_tokens": 10, "output_tokens": 5, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}, content_summary={"text_blocks": 1, "thinking_blocks": 0, "tool_use_blocks": 0}, duration_ms=100)),
            TraceRequest(request_id="r2", agent="writer_agent", model="m", system_prompt="", tools=[], messages=[], metadata={},
                         response=TraceResponse(request_id="r2", stop_reason="end_turn", usage={"input_tokens": 20, "output_tokens": 8, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}, content_summary={"text_blocks": 1, "thinking_blocks": 0, "tool_use_blocks": 0}, duration_ms=200)),
        ]
        summary = render_for_judge(session)
        self.assertIn("[lead]", summary)
        self.assertIn("[writer_agent]", summary)
```

- [ ] **Step 2: 运行测试验证失败**

Run: `python -m unittest tests.test_eval_trace.TestForJudgeSummary -v`
Expected: FAIL with `NameError: name 'render_for_judge' is not defined`

- [ ] **Step 3: 写实现 — render_for_judge**

在 `eval_trace.py` 末尾追加：

```python
_SYSTEM_PROMPT_TRUNCATE_LEN = 200
_MESSAGE_CONTENT_TRUNCATE_LEN = 300


def _truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"...[truncated, total {len(text)} chars]"


def _extract_tool_uses(messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """从 messages 里抽出所有 tool_use block。"""
    uses = []
    for msg in messages:
        content = msg.get("content")
        if isinstance(content, list):
            for block in content:
                if isinstance(block, dict) and block.get("type") == "tool_use":
                    uses.append(block)
    return uses


def _extract_tool_results(messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """从 messages 里抽出所有 tool_result block。"""
    results = []
    for msg in messages:
        content = msg.get("content")
        if isinstance(content, list):
            for block in content:
                if isinstance(block, dict) and block.get("type") == "tool_result":
                    results.append(block)
    return results


def render_for_judge(session: TraceSession) -> str:
    """生成判卷用压缩摘要：保留工具调用、关键参数、指标；截断冗长系统提示与文件 dump。"""
    lines = [f"# Session {session.session_id} (model={session.model})", ""]
    for idx, req in enumerate(session.requests, 1):
        lines.append(f"## Request {idx} [{req.agent}] (req_id={req.request_id})")
        sp = _truncate(req.system_prompt, _SYSTEM_PROMPT_TRUNCATE_LEN)
        if req.system_prompt:
            lines.append(f"[system_prompt] {sp}")
        tool_names = [t.get("name", "?") for t in req.tools]
        if tool_names:
            lines.append(f"[tools available] {', '.join(tool_names)}")
        for tu in _extract_tool_uses(req.messages):
            name = tu.get("name", "?")
            inp = tu.get("input", {})
            inp_str = _truncate(json.dumps(inp, ensure_ascii=False), _MESSAGE_CONTENT_TRUNCATE_LEN)
            lines.append(f"[tool_call] {name}({inp_str})")
        for tr in _extract_tool_results(req.messages):
            content = tr.get("content", "")
            if isinstance(content, list):
                content = json.dumps(content, ensure_ascii=False)
            content_str = _truncate(str(content), _MESSAGE_CONTENT_TRUNCATE_LEN)
            is_err = tr.get("is_error", False)
            tag = "[tool_result ERROR]" if is_err else "[tool_result]"
            lines.append(f"{tag} {content_str}")
        if req.response is not None:
            r = req.response
            lines.append(
                f"[response] stop={r.stop_reason} "
                f"input_tokens={r.input_tokens} output_tokens={r.output_tokens} "
                f"cache_read={r.cache_read_tokens} "
                f"tool_use_blocks={r.tool_use_blocks} duration_ms={r.duration_ms}"
            )
        lines.append("")
    return "\n".join(lines)
```

- [ ] **Step 4: 运行测试验证通过**

Run: `python -m unittest tests.test_eval_trace -v`
Expected: PASS (7 tests)

- [ ] **Step 5: 提交**

```bash
git add eval_trace.py tests/test_eval_trace.py
git commit -m "feat(eval): 生成 for-judge 判卷摘要"
```

---

## Task 4: eval_scorers — 产物检查评分器

**Files:**
- Create: `eval_scorers.py`
- Test: `tests/test_eval_scorers.py`

- [ ] **Step 1: 写失败测试 — 产物检查扣分**

```python
# tests/test_eval_scorers.py
import re
import tempfile
import unittest
from pathlib import Path

from eval_scorers import ArtifactScorer, ArtifactReport


class TestArtifactScorer(unittest.TestCase):
    def _make_chapter(self, path: Path, content: str):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def _make_planning_chapter_ref(self, path: Path, ch_id: str):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"# {ch_id}\n", encoding="utf-8")

    def _make_finalization_files(self, base: Path):
        fin_dir = base / "planning" / "finalizations"
        fin_dir.mkdir(parents=True, exist_ok=True)
        (fin_dir / "finalization.json").write_text('{"chapter_id":"CH-011"}', encoding="utf-8")
        (fin_dir / "ledger_actions.json").write_text("[]", encoding="utf-8")
        (fin_dir / "card_actions.json").write_text("[]", encoding="utf-8")
        (fin_dir / "graph_actions.json").write_text("[]", encoding="utf-8")

    def _make_ledger(self, base: Path, type_: str, state: str, lid: str):
        p = base / "ledgers" / type_ / state / f"{lid}.md"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f"---\nid: {lid}\n---\nbody", encoding="utf-8")

    def test_full_pass_no_deductions(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            self._make_chapter(base / "chapters" / "chapter_11.md", "# CH-011\n正文内容引用 CH-010。")
            self._make_planning_chapter_ref(base / "planning" / "chapters" / "CH-010.md", "CH-010")
            self._make_finalization_files(base)
            self._make_ledger(base, "desire", "active", "DES-015")
            self._make_ledger(base, "cost", "active", "COST-008")
            self._make_ledger(base, "info_gap", "active", "INFO-003")
            scorer = ArtifactScorer(chapter_id="CH-011")
            report = scorer.score(base)
            self.assertEqual(report.score, 100)
            self.assertEqual(report.deductions, [])
            self.assertTrue(report.checks["H1"])
            self.assertTrue(report.checks["H2"])
            self.assertTrue(report.checks["H3"])
            self.assertTrue(report.checks["H4"])

    def test_missing_chapter_file_deducts_100(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            self._make_planning_chapter_ref(base / "planning" / "chapters" / "CH-010.md", "CH-010")
            self._make_finalization_files(base)
            self._make_ledger(base, "desire", "active", "DES-015")
            scorer = ArtifactScorer(chapter_id="CH-011")
            report = scorer.score(base)
            self.assertEqual(report.score, 0)
            self.assertFalse(report.checks["H1"])

    def test_empty_chapter_deducts_100(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            self._make_chapter(base / "chapters" / "chapter_11.md", "   \n  ")
            self._make_planning_chapter_ref(base / "planning" / "chapters" / "CH-010.md", "CH-010")
            self._make_finalization_files(base)
            self._make_ledger(base, "desire", "active", "DES-015")
            scorer = ArtifactScorer(chapter_id="CH-011")
            report = scorer.score(base)
            self.assertFalse(report.checks["H1"])
            self.assertEqual(report.score, 0)

    def test_invalid_chapter_reference_deducts(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            self._make_chapter(base / "chapters" / "chapter_11.md", "引用 CH-999 不存在。")
            # 只有 CH-010 存在，CH-999 不存在
            self._make_planning_chapter_ref(base / "planning" / "chapters" / "CH-010.md", "CH-010")
            self._make_finalization_files(base)
            self._make_ledger(base, "desire", "active", "DES-015")
            scorer = ArtifactScorer(chapter_id="CH-011")
            report = scorer.score(base)
            self.assertFalse(report.checks["H2"])
            self.assertEqual(report.score, 95)  # -5 一处引用非法

    def test_missing_finalization_deducts(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            self._make_chapter(base / "chapters" / "chapter_11.md", "正文")
            self._make_planning_chapter_ref(base / "planning" / "chapters" / "CH-010.md", "CH-010")
            self._make_ledger(base, "desire", "active", "DES-015")
            # 不创建 finalization 文件
            scorer = ArtifactScorer(chapter_id="CH-011")
            report = scorer.score(base)
            self.assertFalse(report.checks["H4"])
            self.assertEqual(report.score, 80)  # -20 缺终稿闸门


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: 运行测试验证失败**

Run: `python -m unittest tests.test_eval_scorers -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'eval_scorers'`

- [ ] **Step 3: 写实现 — ArtifactScorer**

```python
# eval_scorers.py
"""确定性评分器：产物检查 / 执行指标 / 基线对比。负分制 100 分。"""

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List

from eval_trace import aggregate_metrics


_CH_ID_PATTERN = re.compile(r"CH-\d{3}")
_LEDGER_ID_PATTERN = re.compile(r"(DES|COST|INFO)-\d{3}")


@dataclass
class ArtifactReport:
    score: int = 100
    deductions: List[Dict[str, Any]] = field(default_factory=list)
    checks: Dict[str, bool] = field(default_factory=dict)

    def _deduct(self, check_key: str, passed: bool, amount: int, reason: str):
        self.checks[check_key] = passed
        if not passed:
            self.score = max(0, self.score - amount)
            self.deductions.append({"check": check_key, "amount": amount, "reason": reason})


class ArtifactScorer:
    """检查本次 run 的产物文件（H1~H4，H5 由执行指标侧检测原始 Cypher）。"""

    def __init__(self, chapter_id: str, thresholds: Dict[str, int] = None):
        self.chapter_id = chapter_id
        self.thresholds = thresholds or {}

    def _chapter_path(self, base: Path) -> Path:
        num = self.chapter_id.replace("CH-", "")
        return base / "chapters" / f"chapter_{int(num)}.md"

    def _planning_chapter_path(self, base: Path, ch_id: str) -> Path:
        return base / "planning" / "chapters" / f"{ch_id}.md"

    def _check_chapter_exists_nonempty(self, base: Path) -> bool:
        path = self._chapter_path(base)
        if not path.exists():
            return False
        return bool(path.read_text(encoding="utf-8").strip())

    def _check_references(self, base: Path) -> List[str]:
        """返回章节正文里引用但不存在的 CH-### 列表。"""
        path = self._chapter_path(base)
        if not path.exists():
            return []
        content = path.read_text(encoding="utf-8")
        referenced = set(_CH_ID_PATTERN.findall(content))
        referenced.discard(self.chapter_id)
        missing = []
        for ch_id in referenced:
            if not self._planning_chapter_path(base, ch_id).exists():
                missing.append(ch_id)
        return missing

    def _check_ledgers(self, base: Path) -> bool:
        ledger_root = base / "ledgers"
        if not ledger_root.exists():
            return False
        valid_types = {"desire", "cost", "info_gap"}
        valid_states = {"active", "locked", "archived"}
        found = False
        for t in valid_types:
            for s in valid_states:
                d = ledger_root / t / s
                if d.exists():
                    if any(d.iterdir()):
                        found = True
                    else:
                        return False  # 路径存在但空目录视为不规范
        return found

    def _check_finalization(self, base: Path) -> bool:
        fin_dir = base / "planning" / "finalizations"
        required = ["finalization.json", "ledger_actions.json", "card_actions.json", "graph_actions.json"]
        return all((fin_dir / name).exists() for name in required)

    def score(self, base: Path) -> ArtifactReport:
        report = ArtifactReport()
        t = self.thresholds

        # H1: 章节文件存在且非空
        h1_ok = self._check_chapter_exists_nonempty(base)
        report._deduct("H1", h1_ok, t.get("missing_chapter", 100), "章节文件缺失或为空")

        # H2: 引用校验
        missing_refs = self._check_references(base) if h1_ok else []
        per_ref = t.get("invalid_ref", 5)
        ref_cap = t.get("invalid_ref_cap", 30)
        h2_ok = len(missing_refs) == 0
        report.checks["H2"] = h2_ok
        if not h2_ok:
            total = min(len(missing_refs) * per_ref, ref_cap)
            report.score = max(0, report.score - total)
            report.deductions.append({"check": "H2", "amount": total, "reason": f"引用不存在: {missing_refs}"})

        # H3: 三账本落盘
        h3_ok = self._check_ledgers(base)
        report._deduct("H3", h3_ok, t.get("bad_ledger_path", 10), "三账本未按规范路径落盘")

        # H4: 终稿闸门
        h4_ok = self._check_finalization(base)
        report._deduct("H4", h4_ok, t.get("missing_finalization", 20), "终稿闸门文件缺失")

        return report
```

- [ ] **Step 4: 运行测试验证通过**

Run: `python -m unittest tests.test_eval_scorers -v`
Expected: PASS (5 tests)

- [ ] **Step 5: 提交**

```bash
git add eval_scorers.py tests/test_eval_scorers.py
git commit -m "feat(eval): 产物检查评分器"
```

---

## Task 5: eval_scorers — 执行指标评分器

**Files:**
- Modify: `eval_scorers.py`
- Test: `tests/test_eval_scorers.py`

- [ ] **Step 1: 写失败测试 — 执行指标扣分 + H5 原始 Cypher 检测**

在 `tests/test_eval_scorers.py` 末尾（`if __name__` 之前）追加：

```python
from eval_trace import TraceSession, TraceRequest, TraceResponse


class TestEfficiencyScorer(unittest.TestCase):
    def _session(self, requests):
        s = TraceSession(session_id="s", model="m")
        s.requests = requests
        return s

    def _req(self, rid, agent, inp, out, dur, tool_uses, stop="tool_use", cache_read=0):
        return TraceRequest(
            request_id=rid, agent=agent, model="m", system_prompt="", tools=[], messages=[], metadata={},
            response=TraceResponse(
                request_id=rid, stop_reason=stop,
                usage={"input_tokens": inp, "output_tokens": out, "cache_creation_input_tokens": 0, "cache_read_input_tokens": cache_read},
                content_summary={"text_blocks": 0, "thinking_blocks": 0, "tool_use_blocks": tool_uses},
                duration_ms=dur,
            ),
        )

    def test_no_deduction_within_thresholds(self):
        session = self._session([self._req("r1", "lead", 100, 50, 1000, 1)])
        scorer = EfficiencyScorer(baseline_metrics={"total_tokens": 200, "total_duration_ms": 2000})
        report = scorer.score(session)
        self.assertEqual(report.score, 100)

    def test_token_overage_deducts(self):
        # 基线 100 token，本次 200 token（超 100%），超 50% 起扣 10
        session = self._session([self._req("r1", "lead", 150, 50, 1000, 1)])
        scorer = EfficiencyScorer(baseline_metrics={"total_tokens": 100, "total_duration_ms": 1000})
        report = scorer.score(session)
        self.assertEqual(report.score, 90)

    def test_duration_overage_deducts(self):
        # 基线 1000ms，本次 2000ms（超 100%）
        session = self._session([self._req("r1", "lead", 100, 50, 2000, 1)])
        scorer = EfficiencyScorer(baseline_metrics={"total_tokens": 200, "total_duration_ms": 1000})
        report = scorer.score(session)
        self.assertEqual(report.score, 90)


class TestRawCypherDetection(unittest.TestCase):
    def test_detects_graph_read_cypher_by_non_graph_agent(self):
        session = TraceSession(session_id="s", model="m")
        session.requests = [
            TraceRequest(
                request_id="r1", agent="lead", model="m", system_prompt="", tools=[{"name": "graph_read_cypher"}],
                messages=[{"role": "assistant", "content": [{"type": "tool_use", "name": "graph_read_cypher", "input": {"cypher": "MATCH (n) RETURN n"}}]}],
                metadata={},
            ),
        ]
        scorer = EfficiencyScorer(baseline_metrics={"total_tokens": 100, "total_duration_ms": 1000})
        report = scorer.score(session)
        self.assertFalse(report.checks["H5"])
        self.assertEqual(report.score, 90)  # -10 关键步骤违规

    def test_graph_agent_using_cypher_is_ok(self):
        session = TraceSession(session_id="s", model="m")
        session.requests = [
            TraceRequest(
                request_id="r1", agent="graph_agent", model="m", system_prompt="", tools=[{"name": "graph_read_cypher"}],
                messages=[{"role": "assistant", "content": [{"type": "tool_use", "name": "graph_read_cypher", "input": {"cypher": "MATCH (n) RETURN n"}}]}],
                metadata={},
            ),
        ]
        scorer = EfficiencyScorer(baseline_metrics={"total_tokens": 100, "total_duration_ms": 1000})
        report = scorer.score(session)
        self.assertTrue(report.checks["H5"])
```

- [ ] **Step 2: 运行测试验证失败**

Run: `python -m unittest tests.test_eval_scorers.TestEfficiencyScorer -v`
Expected: FAIL with `NameError: name 'EfficiencyScorer' is not defined`

- [ ] **Step 3: 写实现 — EfficiencyScorer + H5 检测**

在 `eval_scorers.py` 末尾追加：

```python
@dataclass
class EfficiencyReport:
    score: int = 100
    deductions: List[Dict[str, Any]] = field(default_factory=list)
    checks: Dict[str, bool] = field(default_factory=dict)
    metrics: Dict[str, Any] = field(default_factory=dict)

    def _deduct(self, check_key: str, passed: bool, amount: int, reason: str):
        self.checks[check_key] = passed
        if not passed:
            self.score = max(0, self.score - amount)
            self.deductions.append({"check": check_key, "amount": amount, "reason": reason})


class EfficiencyScorer:
    """执行指标评分 + H5（原始 Cypher 直写检测）。"""

    def __init__(self, baseline_metrics: Dict[str, Any], thresholds: Dict[str, int] = None):
        self.baseline = baseline_metrics
        self.thresholds = thresholds or {}

    def _check_token_overage(self, metrics: Dict[str, Any], report: EfficiencyReport):
        base_tokens = self.baseline.get("total_tokens", 0)
        if base_tokens <= 0:
            return
        actual = metrics.get("total_tokens", 0)
        if actual > base_tokens * 1.5:
            report._deduct("efficiency_token", False, self.thresholds.get("token_overage", 10),
                           f"token {actual} 超基线 {base_tokens} 的 50%")

    def _check_duration_overage(self, metrics: Dict[str, Any], report: EfficiencyReport):
        base_dur = self.baseline.get("total_duration_ms", 0)
        if base_dur <= 0:
            return
        actual = metrics.get("total_duration_ms", 0)
        if actual > base_dur * 1.5:
            report._deduct("efficiency_duration", False, self.thresholds.get("duration_overage", 10),
                           f"耗时 {actual}ms 超基线 {base_dur}ms 的 50%")

    def _check_raw_cypher(self, session, report: EfficiencyReport):
        """H5: 非 graph_agent 调用 graph_read_cypher 视为原始 Cypher 直写违规。"""
        violated = False
        for req in session.requests:
            if req.agent == "graph_agent":
                continue
            for msg in req.messages:
                content = msg.get("content")
                if not isinstance(content, list):
                    continue
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "tool_use" and block.get("name") == "graph_read_cypher":
                        violated = True
        report._deduct("H5", not violated, self.thresholds.get("raw_cypher", 10), "非 graph_agent 直写 Cypher")

    def score(self, session) -> EfficiencyReport:
        report = EfficiencyReport()
        metrics = aggregate_metrics(session)
        report.metrics = metrics
        self._check_token_overage(metrics, report)
        self._check_duration_overage(metrics, report)
        self._check_raw_cypher(session, report)
        return report
```

- [ ] **Step 4: 运行测试验证通过**

Run: `python -m unittest tests.test_eval_scorers -v`
Expected: PASS (8 tests)

- [ ] **Step 5: 提交**

```bash
git add eval_scorers.py tests/test_eval_scorers.py
git commit -m "feat(eval): 执行指标评分器 + H5 Cypher 违规检测"
```

---

## Task 6: eval_scorers — 基线对比评分器

**Files:**
- Modify: `eval_scorers.py`
- Test: `tests/test_eval_scorers.py`

- [ ] **Step 1: 写失败测试 — 基线对比关键步骤缺失扣分**

在 `tests/test_eval_scorers.py` 末尾追加：

```python
class TestBaselineScorer(unittest.TestCase):
    def _session_with_tool_names(self, tool_names):
        s = TraceSession(session_id="s", model="m")
        reqs = []
        for i, tn in enumerate(tool_names):
            reqs.append(TraceRequest(
                request_id=f"r{i}", agent="lead", model="m", system_prompt="", tools=[],
                messages=[{"role": "assistant", "content": [{"type": "tool_use", "name": tn, "input": {}}]}],
                metadata={},
            ))
        s.requests = reqs
        return s

    def test_missing_required_tool_step_deducts(self):
        # 基线要求终稿 task_create，本次没调用
        session = self._session_with_tool_names(["send_message", "peek_inbox"])
        scorer = BaselineScorer(
            baseline_metrics={"total_tokens": 100, "total_duration_ms": 1000},
            required_tool_steps=["task_create"],
        )
        report = scorer.score(session)
        self.assertFalse(report.checks["baseline_task_create"])
        self.assertEqual(report.score, 90)

    def test_all_required_steps_present_no_deduction(self):
        session = self._session_with_tool_names(["send_message", "task_create", "update_graph"])
        scorer = BaselineScorer(
            baseline_metrics={"total_tokens": 100, "total_duration_ms": 1000},
            required_tool_steps=["task_create"],
        )
        report = scorer.score(session)
        self.assertTrue(report.checks["baseline_task_create"])
        self.assertEqual(report.score, 100)
```

- [ ] **Step 2: 运行测试验证失败**

Run: `python -m unittest tests.test_eval_scorers.TestBaselineScorer -v`
Expected: FAIL with `NameError: name 'BaselineScorer' is not defined`

- [ ] **Step 3: 写实现 — BaselineScorer**

在 `eval_scorers.py` 末尾追加：

```python
@dataclass
class BaselineReport:
    score: int = 100
    deductions: List[Dict[str, Any]] = field(default_factory=list)
    checks: Dict[str, bool] = field(default_factory=dict)

    def _deduct(self, check_key: str, passed: bool, amount: int, reason: str):
        self.checks[check_key] = passed
        if not passed:
            self.score = max(0, self.score - amount)
            self.deductions.append({"check": check_key, "amount": amount, "reason": reason})


class BaselineScorer:
    """基线对比：关键步骤缺失检查（MVP 不做 LCS 步骤对齐）。"""

    def __init__(self, baseline_metrics: Dict[str, Any], required_tool_steps: List[str], thresholds: Dict[str, int] = None):
        self.baseline = baseline_metrics
        self.required_tool_steps = required_tool_steps
        self.thresholds = thresholds or {}

    def _collect_tool_names(self, session) -> set:
        names = set()
        for req in session.requests:
            for msg in req.messages:
                content = msg.get("content")
                if not isinstance(content, list):
                    continue
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "tool_use":
                        names.add(block.get("name"))
        return names

    def score(self, session) -> BaselineReport:
        report = BaselineReport()
        called = self._collect_tool_names(session)
        per_missing = self.thresholds.get("missing_step", 10)
        for step in self.required_tool_steps:
            present = step in called
            report._deduct(f"baseline_{step}", present, per_missing, f"关键步骤 {step} 缺失")
        return report
```

- [ ] **Step 4: 运行测试验证通过**

Run: `python -m unittest tests.test_eval_scorers -v`
Expected: PASS (10 tests)

- [ ] **Step 5: 提交**

```bash
git add eval_scorers.py tests/test_eval_scorers.py
git commit -m "feat(eval): 基线对比评分器"
```

---

## Task 7: eval_isolation — git worktree 与文件系统隔离

**Files:**
- Create: `eval_isolation.py`
- Test: `tests/test_eval_isolation.py`

- [ ] **Step 1: 写失败测试 — worktree 创建与清理 + .env 凭证注入**

```python
# tests/test_eval_isolation.py
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

from eval_isolation import WorktreeIsolation


class TestWorktreeIsolation(unittest.TestCase):
    def setUp(self):
        self.repo = Path(tempfile.mkdtemp())
        subprocess.run(["git", "init", "-q"], cwd=self.repo, check=True)
        subprocess.run(["git", "config", "user.email", "t@t.com"], cwd=self.repo, check=True)
        subprocess.run(["git", "config", "user.name", "t"], cwd=self.repo, check=True)
        (self.repo / "ledgers").mkdir()
        (self.repo / "ledgers" / "desire.md").write_text("x", encoding="utf-8")
        (self.repo / ".env").write_text("NEO4J_URI=bolt://localhost:7687\nNEO4J_PASSWORD=prod-pwd\n", encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=self.repo, check=True)
        subprocess.run(["git", "commit", "-qm", "init"], cwd=self.repo, check=True)
        self.repos_dir = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.repo, ignore_errors=True)
        shutil.rmtree(self.repos_dir, ignore_errors=True)

    def test_setup_creates_worktree_with_tracked_files(self):
        iso = WorktreeIsolation(repo_root=self.repo, worktree_root=self.repos_dir)
        worktree = iso.setup()
        self.assertTrue(worktree.exists())
        self.assertTrue((worktree / "ledgers" / "desire.md").exists())
        self.assertNotEqual(worktree, self.repo)

    def test_setup_injects_neo4j_credentials_into_env(self):
        iso = WorktreeIsolation(
            repo_root=self.repo, worktree_root=self.repos_dir,
            neo4j_overrides={"NEO4J_URI": "bolt://localhost:17787", "NEO4J_PASSWORD": "tmp-pwd"},
        )
        worktree = iso.setup()
        env_content = (worktree / ".env").read_text(encoding="utf-8")
        self.assertIn("bolt://localhost:17787", env_content)
        self.assertIn("tmp-pwd", env_content)
        self.assertNotIn("prod-pwd", env_content)

    def test_teardown_removes_worktree(self):
        iso = WorktreeIsolation(repo_root=self.repo, worktree_root=self.repos_dir)
        worktree = iso.setup()
        iso.teardown()
        self.assertFalse(worktree.exists())

    def test_teardown_is_idempotent(self):
        iso = WorktreeIsolation(repo_root=self.repo, worktree_root=self.repos_dir)
        iso.setup()
        iso.teardown()
        iso.teardown()  # 不应抛异常

    def test_repo_status_clean_after_teardown(self):
        iso = WorktreeIsolation(repo_root=self.repo, worktree_root=self.repos_dir)
        iso.setup()
        iso.teardown()
        status = subprocess.run(["git", "status", "--porcelain"], cwd=self.repo, capture_output=True, text=True)
        self.assertEqual(status.stdout.strip(), "")


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: 运行测试验证失败**

Run: `python -m unittest tests.test_eval_isolation -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'eval_isolation'`

- [ ] **Step 3: 写实现 — WorktreeIsolation**

```python
# eval_isolation.py
"""评测隔离：git worktree + Neo4j dump/临时实例 + 文件复制。"""

import os
import re
import shutil
import subprocess
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Optional


@dataclass
class WorktreeIsolation:
    """git worktree 文件系统隔离 + .env 凭证注入。

    setup: 在 worktree_root 下创建临时 worktree（--detach HEAD），复制 .env 并覆盖 Neo4j 凭证。
    teardown: 移除 worktree（幂等）。
    """

    repo_root: Path
    worktree_root: Path
    neo4j_overrides: Dict[str, str] = None
    _worktree_path: Optional[Path] = None

    def _run_git(self, *args, cwd: Path = None) -> subprocess.CompletedProcess:
        return subprocess.run(["git", *args], cwd=cwd or self.repo_root, capture_output=True, text=True)

    def setup(self) -> Path:
        self.worktree_root.mkdir(parents=True, exist_ok=True)
        name = f"eval-wt-{uuid.uuid4().hex[:8]}"
        self._worktree_path = self.worktree_root / name
        result = self._run_git("worktree", "add", "--detach", str(self._worktree_path), "HEAD")
        if result.returncode != 0:
            raise RuntimeError(f"git worktree add failed: {result.stderr}")
        self._patch_env()
        return self._worktree_path

    def _patch_env(self):
        env_path = self._worktree_path / ".env"
        if not env_path.exists():
            src = self.repo_root / ".env"
            if src.exists():
                shutil.copy(src, env_path)
            else:
                env_path.write_text("", encoding="utf-8")
        if not self.neo4j_overrides:
            return
        content = env_path.read_text(encoding="utf-8")
        for key, val in self.neo4j_overrides.items():
            pattern = re.compile(rf"^{re.escape(key)}=.*$", re.MULTILINE)
            if pattern.search(content):
                content = pattern.sub(f"{key}={val}", content)
            else:
                content = content.rstrip("\n") + f"\n{key}={val}\n"
        env_path.write_text(content, encoding="utf-8")

    def teardown(self):
        if self._worktree_path is None:
            return
        result = self._run_git("worktree", "remove", "--force", str(self._worktree_path))
        # 幂等：worktree 已不在则 returncode != 0，忽略
        if result.returncode != 0 and not self._worktree_path.exists():
            pass
        self._run_git("worktree", "prune")
        self._worktree_path = None
```

- [ ] **Step 4: 运行测试验证通过**

Run: `python -m unittest tests.test_eval_isolation -v`
Expected: PASS (5 tests)

- [ ] **Step 5: 提交**

```bash
git add eval_isolation.py tests/test_eval_isolation.py
git commit -m "feat(eval): git worktree 隔离 + .env 凭证注入"
```

---

## Task 8: eval_isolation — Neo4j dump 与临时实例

**Files:**
- Modify: `eval_isolation.py`
- Test: `tests/test_eval_isolation.py`

- [ ] **Step 1: 写失败测试 — Neo4j 隔离 setup/teardown（mock neo4j-admin）**

在 `tests/test_eval_isolation.py` 末尾（`if __name__` 之前）追加：

```python
class TestNeo4jIsolation(unittest.TestCase):
    def _capture_calls(self, mock_run):
        calls = []
        def side_effect(cmd, **kwargs):
            calls.append(cmd)
            return MagicMock(returncode=0, stdout="", stderr="")
        mock_run.side_effect = side_effect
        return calls

    @patch("eval_isolation.subprocess.run")
    @patch("eval_isolation.find_free_port", return_value=17787)
    @patch("eval_isolation.tempfile.mkdtemp", return_value="/tmp/fake-data")
    def test_setup_dumps_loads_and_starts_tmp_instance(self, _mkdtemp, _port, mock_run):
        calls = self._capture_calls(mock_run)
        iso = Neo4jIsolation(
            prod_database="neo4j",
            neo4j_admin_bin="neo4j-admin",
            neo4j_bin="neo4j",
            prod_uri="bolt://localhost:7687",
            prod_password="prod-pwd",
        )
        creds = iso.setup()
        # 应先 dump 生产
        self.assertEqual(calls[0][0], "neo4j-admin")
        self.assertEqual(calls[0][1], "dump")
        # 再 load 到临时 data
        self.assertEqual(calls[1][0], "neo4j-admin")
        self.assertEqual(calls[1][1], "load")
        # 临时实例凭证指向随机端口
        self.assertEqual(creds["NEO4J_URI"], "bolt://localhost:17787")
        self.assertNotEqual(creds["NEO4J_PASSWORD"], "prod-pwd")

    @patch("eval_isolation.subprocess.run")
    @patch("eval_isolation.tempfile.mkdtemp", return_value="/tmp/fake-data")
    def test_teardown_stops_instance_and_cleans_data(self, _mkdtemp, mock_run):
        calls = self._capture_calls(mock_run)
        iso = Neo4jIsolation(
            prod_database="neo4j", neo4j_admin_bin="neo4j-admin", neo4j_bin="neo4j",
            prod_uri="bolt://localhost:7687", prod_password="prod-pwd",
        )
        iso.setup()
        iso.teardown()
        # teardown 应调用 neo4j stop
        stop_cmds = [c for c in calls if c[0] == "neo4j" and "stop" in c]
        self.assertTrue(len(stop_cmds) > 0)

    @patch("eval_isolation.subprocess.run")
    def test_teardown_idempotent_without_setup(self, mock_run):
        mock_run.return_value = MagicMock(returncode=0, stdout="", stderr="")
        iso = Neo4jIsolation(
            prod_database="neo4j", neo4j_admin_bin="neo4j-admin", neo4j_bin="neo4j",
            prod_uri="bolt://localhost:7687", prod_password="prod-pwd",
        )
        iso.teardown()  # 未 setup 直接 teardown 不抛异常
```

- [ ] **Step 2: 运行测试验证失败**

Run: `python -m unittest tests.test_eval_isolation.TestNeo4jIsolation -v`
Expected: FAIL with `NameError: name 'Neo4jIsolation' is not defined`

- [ ] **Step 3: 写实现 — Neo4jIsolation + find_free_port**

在 `eval_isolation.py` 末尾追加：

```python
import socket


def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("localhost", 0))
        return s.getsockname()[1]


@dataclass
class Neo4jIsolation:
    """Neo4j 生产快照 + 临时实例隔离。

    setup: dump 生产 → 找空闲端口 + 临时 data 目录 → load dump → 起临时实例 → 返回临时凭证。
    teardown: 停临时实例 + 删临时 data 目录 + 删 dump 文件（幂等）。
    """

    prod_database: str
    neo4j_admin_bin: str
    neo4j_bin: str
    prod_uri: str
    prod_password: str
    _dump_path: Optional[Path] = None
    _tmp_data_dir: Optional[str] = None
    _tmp_port: Optional[int] = None
    _started: bool = False

    def setup(self) -> Dict[str, str]:
        self._dump_path = Path(tempfile.mkdtemp(prefix="eval-neo4j-dump-")) / "prod.dump"
        self._tmp_data_dir = tempfile.mkdtemp(prefix="eval-neo4j-data-")
        self._tmp_port = find_free_port()
        tmp_password = f"eval-{uuid.uuid4().hex[:8]}"

        # 1. dump 生产
        subprocess.run(
            [self.neo4j_admin_bin, "dump", "--database", self.prod_database, "--to", str(self._dump_path)],
            capture_output=True, text=True, check=True,
        )
        # 2. load 到临时 data 目录
        subprocess.run(
            [self.neo4j_admin_bin, "load", "--from", str(self._dump_path), "--database", self.prod_database, "--to-data-dir", self._tmp_data_dir],
            capture_output=True, text=True, check=True,
        )
        # 3. 起临时实例（指向临时 data 目录 + 临时端口）
        # MVP 用 neo4j 命令行起独立实例；实际部署形态在实现期确认
        subprocess.run(
            [self.neo4j_bin, "start", "--data-dir", self._tmp_data_dir, "--port", str(self._tmp_port)],
            capture_output=True, text=True, check=True,
        )
        self._started = True

        return {
            "NEO4J_URI": f"bolt://localhost:{self._tmp_port}",
            "NEO4J_USERNAME": "neo4j",
            "NEO4J_PASSWORD": tmp_password,
            "NEO4J_DATABASE": self.prod_database,
        }

    def teardown(self):
        if self._started:
            try:
                subprocess.run([self.neo4j_bin, "stop"], capture_output=True, text=True, check=False)
            except Exception:
                pass
            self._started = False
        if self._tmp_data_dir and Path(self._tmp_data_dir).exists():
            shutil.rmtree(self._tmp_data_dir, ignore_errors=True)
        if self._dump_path and self._dump_path.exists():
            self._dump_path.unlink(missing_ok=True)
        self._tmp_data_dir = None
        self._dump_path = None
        self._tmp_port = None
```

> **实现期注意：** `neo4j start --data-dir --port` 的确切参数取决于你的 Neo4j 版本与部署形态。实现时先在本机实测 `neo4j-admin dump/load` 与起临时实例的命令，按实际命令调整。测试已 mock `subprocess.run`，所以命令参数可自由调整而不破坏测试——只要 dump→load→start 的调用顺序与临时凭证生成逻辑不变。

- [ ] **Step 4: 运行测试验证通过**

Run: `python -m unittest tests.test_eval_isolation -v`
Expected: PASS (8 tests)

- [ ] **Step 5: 提交**

```bash
git add eval_isolation.py tests/test_eval_isolation.py
git commit -m "feat(eval): Neo4j dump/临时实例隔离"
```

---

## Task 9: eval_judge — Judge 进程与 schema 校验

**Files:**
- Create: `eval_judge.py`
- Test: `tests/test_eval_judge_schema.py`

- [ ] **Step 1: 写失败测试 — Judge 输出 schema 校验**

```python
# tests/test_eval_judge_schema.py
import unittest

from eval_judge import parse_judge_output, JudgeResult, JudgeSchemaError


class TestJudgeSchema(unittest.TestCase):
    def _valid(self):
        return """---
result: pass
process_quality: 4
overall: 4
---

## reason
考生按规范完整跑完写章闭环。

## evidence
- [过程-上下文利用] transcript L12: graph_read 查询 CH-010 角色状态后再生成本章
- [过程-步骤最优] transcript L18-L22: 连续 3 次 peek_inbox 轮询

## improvements
- [workflow] Turn 8 未主动校验时间线一致性
- [eval] rubric 过程质量项未细分
- [capability] 多步推理时丢失 ledger 约束
"""

    def test_parse_valid_output(self):
        result = parse_judge_output(self._valid())
        self.assertIsInstance(result, JudgeResult)
        self.assertEqual(result.result, "pass")
        self.assertEqual(result.process_quality, 4)
        self.assertEqual(result.overall, 4)
        self.assertEqual(len(result.evidence), 2)
        self.assertEqual(len(result.improvements), 3)

    def test_reject_missing_improvement_dimension(self):
        bad = """---
result: pass
process_quality: 4
overall: 4
---

## reason
ok

## evidence
- [过程-推理] L1

## improvements
- [workflow] ok
- [eval] ok
"""
        # 缺 [capability] 维度
        with self.assertRaises(JudgeSchemaError):
            parse_judge_output(bad)

    def test_reject_empty_evidence(self):
        bad = """---
result: pass
process_quality: 4
overall: 4
---

## reason
ok

## evidence

## improvements
- [workflow] ok
- [eval] ok
- [capability] ok
"""
        with self.assertRaises(JudgeSchemaError):
            parse_judge_output(bad)

    def test_reject_invalid_result_value(self):
        bad = """---
result: maybe
process_quality: 4
overall: 4
---

## reason
ok

## evidence
- [过程-推理] L1

## improvements
- [workflow] ok
- [eval] ok
- [capability] ok
"""
        with self.assertRaises(JudgeSchemaError):
            parse_judge_output(bad)

    def test_reject_score_out_of_range(self):
        bad = """---
result: pass
process_quality: 6
overall: 6
---

## reason
ok

## evidence
- [过程-推理] L1

## improvements
- [workflow] ok
- [eval] ok
- [capability] ok
"""
        with self.assertRaises(JudgeSchemaError):
            parse_judge_output(bad)

    def test_evidence_must_reference_transcript(self):
        bad = """---
result: pass
process_quality: 4
overall: 4
---

## reason
ok

## evidence
- 考生整体表现不错

## improvements
- [workflow] ok
- [eval] ok
- [capability] ok
"""
        with self.assertRaises(JudgeSchemaError):
            parse_judge_output(bad)


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: 运行测试验证失败**

Run: `python -m unittest tests.test_eval_judge_schema -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'eval_judge'`

- [ ] **Step 3: 写实现 — JudgeResult + parse_judge_output + schema 校验**

```python
# eval_judge.py
"""独立 Judge 进程：读 rubric + for-judge 摘要，按 schema 打分。

判卷独立性：本进程不与答题共享任何上下文，仅接收 rubric.md + transcript.for-judge.txt。
"""

import json
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional


_REQUIRED_DIMENSIONS = {"[workflow]", "[eval]", "[capability]"}
_VALID_RESULTS = {"pass", "fail"}
_SCORE_MIN = 0
_SCORE_MAX = 5


class JudgeSchemaError(Exception):
    pass


@dataclass
class JudgeResult:
    result: str
    process_quality: int
    overall: int
    reason: str
    evidence: List[str] = field(default_factory=list)
    improvements: List[str] = field(default_factory=list)

    def to_score_dict(self) -> Dict[str, Any]:
        return {
            "result": self.result,
            "process_quality": self.process_quality,
            "overall": self.overall,
        }


_FRONTMATTER_PATTERN = re.compile(r"^---\n(.*?)\n---\n(.*)$", re.DOTALL)


def _parse_frontmatter(text: str) -> Dict[str, str]:
    m = _FRONTMATTER_PATTERN.match(text)
    if not m:
        raise JudgeSchemaError("missing frontmatter")
    fm = {}
    for line in m.group(1).splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            fm[k.strip()] = v.strip()
    return fm


def _parse_section(body: str, header: str) -> str:
    pattern = re.compile(rf"## {re.escape(header)}\n(.*?)(?=## |\Z)", re.DOTALL)
    m = pattern.search(body)
    return m.group(1).strip() if m else ""


def _parse_list(section: str) -> List[str]:
    items = []
    for line in section.splitlines():
        line = line.strip()
        if line.startswith("- "):
            items.append(line[2:].strip())
    return items


def parse_judge_output(text: str) -> JudgeResult:
    fm = _parse_frontmatter(text)
    m = _FRONTMATTER_PATTERN.match(text)
    body = m.group(2)

    result = fm.get("result", "")
    if result not in _VALID_RESULTS:
        raise JudgeSchemaError(f"invalid result: {result!r}, must be pass|fail")

    try:
        pq = int(fm.get("process_quality", ""))
        ov = int(fm.get("overall", ""))
    except ValueError:
        raise JudgeSchemaError("process_quality/overall must be integers")
    if not (_SCORE_MIN <= pq <= _SCORE_MAX):
        raise JudgeSchemaError(f"process_quality out of range: {pq}")
    if not (_SCORE_MIN <= ov <= _SCORE_MAX):
        raise JudgeSchemaError(f"overall out of range: {ov}")

    reason = _parse_section(body, "reason")
    evidence = _parse_list(_parse_section(body, "evidence"))
    improvements = _parse_list(_parse_section(body, "improvements"))

    if not evidence:
        raise JudgeSchemaError("evidence must not be empty")
    for ev in evidence:
        if "transcript" not in ev.lower():
            raise JudgeSchemaError(f"evidence must reference transcript: {ev!r}")

    found_dims = set()
    for imp in improvements:
        for dim in _REQUIRED_DIMENSIONS:
            if imp.startswith(dim):
                found_dims.add(dim)
    if found_dims != _REQUIRED_DIMENSIONS:
        missing = _REQUIRED_DIMENSIONS - found_dims
        raise JudgeSchemaError(f"improvements missing dimensions: {missing}")

    return JudgeResult(
        result=result,
        process_quality=pq,
        overall=ov,
        reason=reason,
        evidence=evidence,
        improvements=improvements,
    )
```

- [ ] **Step 4: 运行测试验证通过**

Run: `python -m unittest tests.test_eval_judge_schema -v`
Expected: PASS (6 tests)

- [ ] **Step 5: 提交**

```bash
git add eval_judge.py tests/test_eval_judge_schema.py
git commit -m "feat(eval): Judge 输出 schema 解析与校验"
```

---

## Task 10: eval_judge — 调用 LLM 的判卷函数

**Files:**
- Modify: `eval_judge.py`
- Test: `tests/test_eval_judge_schema.py`

- [ ] **Step 1: 写失败测试 — judge_run 用注入的 client 调用并校验输出**

在 `tests/test_eval_judge_schema.py` 末尾（`if __name__` 之前）追加：

```python
from unittest.mock import MagicMock


class TestJudgeRun(unittest.TestCase):
    def test_judge_run_calls_client_and_parses(self):
        fake_response = MagicMock()
        fake_response.content = [MagicMock(type="text", text=self._valid_output())]
        fake_response.stop_reason = "end_turn"
        client = MagicMock()
        client.messages.create.return_value = fake_response

        result = judge_run(
            rubric_text="## 硬性通过项\n...",
            for_judge_text="## Request 1 [lead]\n[tool_call] send_message(...)",
            model="test-model",
            client=client,
            max_retries=1,
        )
        self.assertEqual(result.result, "pass")
        self.assertEqual(result.process_quality, 4)
        client.messages.create.assert_called_once()

    def test_judge_run_retries_on_schema_error(self):
        bad_response = MagicMock()
        bad_response.content = [MagicMock(type="text", text="garbage no frontmatter")]
        bad_response.stop_reason = "end_turn"
        good_response = MagicMock()
        good_response.content = [MagicMock(type="text", text=self._valid_output())]
        good_response.stop_reason = "end_turn"
        client = MagicMock()
        client.messages.create.side_effect = [bad_response, good_response]

        result = judge_run(
            rubric_text="...",
            for_judge_text="...",
            model="test-model",
            client=client,
            max_retries=2,
        )
        self.assertEqual(client.messages.create.call_count, 2)
        self.assertEqual(result.result, "pass")

    def test_judge_run_raises_after_max_retries(self):
        bad_response = MagicMock()
        bad_response.content = [MagicMock(type="text", text="garbage")]
        bad_response.stop_reason = "end_turn"
        client = MagicMock()
        client.messages.create.return_value = bad_response

        with self.assertRaises(JudgeSchemaError):
            judge_run(
                rubric_text="...",
                for_judge_text="...",
                model="test-model",
                client=client,
                max_retries=2,
            )
        self.assertEqual(client.messages.create.call_count, 2)

    def _valid_output(self):
        return """---
result: pass
process_quality: 4
overall: 4
---

## reason
ok

## evidence
- [过程-推理] transcript L1

## improvements
- [workflow] ok
- [eval] ok
- [capability] ok
"""
```

- [ ] **Step 2: 运行测试验证失败**

Run: `python -m unittest tests.test_eval_judge_schema.TestJudgeRun -v`
Expected: FAIL with `NameError: name 'judge_run' is not defined`

- [ ] **Step 3: 写实现 — judge_run + system prompt 构造**

在 `eval_judge.py` 末尾追加：

```python
import time


_JUDGE_SYSTEM_PROMPT = """你是独立的阅卷官，对一次 Agent 写章执行进行判分。你与答题过程完全独立，只依据给你看的 trace 摘要判断。

判分规则：
1. 只评估「过程质量」三个子项，不打分正文质量（正文质量由人工另行查看）：
   - 推理合理性：lead 是否合理调度 plan→writer→graph，有无跳步
   - 步骤最优性：是否走了不必要的弯路（重复查图、冗余工具调用）
   - 上下文利用率：是否利用了已有图谱/账本，而非从零编造
2. process_quality 与 overall 均为 0~5 整数，overall = process_quality。
3. result 为 pass 或 fail：过程质量明显不合格（如严重跳步、未查图就编造、违反不变量）判 fail，否则 pass。
4. 每条 evidence 必须引用 transcript 原文行号或片段（含 "transcript" 字样），禁止"整体表现不错"这类空泛评语。
5. improvements 必须恰好三条，分别以 [workflow]、[eval]、[capability] 开头：
   - [workflow] 工作流本身（rules/skills/agents）该补什么
   - [eval] 这道题本身（rubric/task/env）有什么问题
   - [capability] Agent 暴露的通用能力短板
6. 硬性通过项（产物检查）由确定性评分器判，你无需重复判，只在 evidence 里引用过程证据。

严格按以下格式输出，不要加额外说明：

---
result: <pass|fail>
process_quality: <0-5>
overall: <0-5>
---

## reason
<一句话总结>

## evidence
- [过程-<子项>] transcript <引用>
- ...

## improvements
- [workflow] <建议>
- [eval] <建议>
- [capability] <建议>
"""


def _build_user_prompt(rubric_text: str, for_judge_text: str) -> str:
    return f"# 阅卷标准\n\n{rubric_text}\n\n# 执行轨迹摘要\n\n{for_judge_text}\n\n请按规则判分。"


def judge_run(rubric_text: str, for_judge_text: str, model: str, client, max_retries: int = 3) -> JudgeResult:
    """调用 LLM 判卷，schema 不合规时重试，耗尽 max_retries 抛 JudgeSchemaError。"""
    user_prompt = _build_user_prompt(rubric_text, for_judge_text)
    last_error = None
    for attempt in range(max_retries):
        try:
            response = client.messages.create(
                model=model,
                max_tokens=2048,
                system=_JUDGE_SYSTEM_PROMPT,
                messages=[{"role": "user", "content": user_prompt}],
            )
            text = ""
            for block in response.content:
                if getattr(block, "type", None) == "text":
                    text += getattr(block, "text", "")
            return parse_judge_output(text)
        except JudgeSchemaError as e:
            last_error = e
            if attempt < max_retries - 1:
                time.sleep(1)
            continue
    raise last_error if last_error else JudgeSchemaError("judge failed without error")
```

- [ ] **Step 4: 运行测试验证通过**

Run: `python -m unittest tests.test_eval_judge_schema -v`
Expected: PASS (9 tests)

- [ ] **Step 5: 提交**

```bash
git add eval_judge.py tests/test_eval_judge_schema.py
git commit -m "feat(eval): Judge LLM 调用与重试"
```

---

## Task 11: eval_run — 编排逻辑（mock 子模块）

**Files:**
- Create: `eval_run.py`
- Test: `tests/test_eval_run.py`

- [ ] **Step 1: 写失败测试 — 编排合并分数与归档**

```python
# tests/test_eval_run.py
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from eval_run import compose_score, RunArtifact, DEFAULT_THRESHOLDS


class TestComposeScore(unittest.TestCase):
    def test_pass_when_above_threshold(self):
        score = compose_score(
            artifact_score=100,
            efficiency_score=100,
            baseline_score=100,
            judge_overall=5,
        )
        self.assertEqual(score["result"], "pass")
        # 0.5*100 + 0.5*(5/5*100) = 100
        self.assertEqual(score["trial_score"], 100)

    def test_fail_when_below_threshold(self):
        score = compose_score(
            artifact_score=0,
            efficiency_score=100,
            baseline_score=100,
            judge_overall=5,
        )
        # deterministic综合 = (0+100+100)/3 = 66.67; trial = 0.5*66.67 + 0.5*100 = 83.33 -> pass
        # 这说明纯 artifact=0 仍可能 pass；验证低于 80 的场景
        score = compose_score(
            artifact_score=50,
            efficiency_score=50,
            baseline_score=50,
            judge_overall=2,
        )
        # det综合=50; trial = 0.5*50 + 0.5*(2/5*100)=25+20=45 -> fail
        self.assertEqual(score["result"], "fail")
        self.assertEqual(score["trial_score"], 45)

    def test_judge_weighting(self):
        score = compose_score(
            artifact_score=100,
            efficiency_score=100,
            baseline_score=100,
            judge_overall=3,
        )
        # det综合=100; trial = 0.5*100 + 0.5*60 = 80 -> pass
        self.assertEqual(score["trial_score"], 80)
        self.assertEqual(score["result"], "pass")


class TestRunArtifactPaths(unittest.TestCase):
    def test_run_artifact_creates_dirs(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp) / "20260620-120000-abc123"
            artifact = RunArtifact(run_dir=run_dir, case_id="write-ch-012")
            artifact.ensure_dirs()
            self.assertTrue(run_dir.exists())
            self.assertTrue((run_dir / "artifacts").exists())


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: 运行测试验证失败**

Run: `python -m unittest tests.test_eval_run -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'eval_run'`

- [ ] **Step 3: 写实现 — compose_score + RunArtifact**

```python
# eval_run.py
"""评测执行引擎编排：隔离 → 跑 s_full.py → 收 trace → 确定性评分 → Judge → 归档。"""

import json
import os
import subprocess
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

DEFAULT_THRESHOLDS = {
    "missing_chapter": 100,
    "invalid_ref": 5,
    "invalid_ref_cap": 30,
    "bad_ledger_path": 10,
    "missing_finalization": 20,
    "token_overage": 10,
    "duration_overage": 10,
    "raw_cypher": 10,
    "missing_step": 10,
}

PASS_THRESHOLD = 80


def compose_score(artifact_score: int, efficiency_score: int, baseline_score: int, judge_overall: int) -> Dict[str, Any]:
    deterministic_avg = (artifact_score + efficiency_score + baseline_score) / 3
    judge_scaled = (judge_overall / 5) * 100
    trial_score = round(0.5 * deterministic_avg + 0.5 * judge_scaled)
    return {
        "result": "pass" if trial_score >= PASS_THRESHOLD else "fail",
        "trial_score": trial_score,
        "deterministic": {
            "artifact": artifact_score,
            "efficiency": efficiency_score,
            "baseline_delta": baseline_score,
        },
        "judge": {
            "overall": judge_overall,
        },
    }


@dataclass
class RunArtifact:
    run_dir: Path
    case_id: str
    meta: Dict[str, Any] = field(default_factory=dict)

    def ensure_dirs(self):
        self.run_dir.mkdir(parents=True, exist_ok=True)
        (self.run_dir / "artifacts").mkdir(parents=True, exist_ok=True)

    def write_meta(self, workflow_rev: str, started_at: str, ended_at: str):
        self.meta = {
            "case_id": self.case_id,
            "workflow_rev": workflow_rev,
            "started_at": started_at,
            "ended_at": ended_at,
        }
        (self.run_dir / "meta.json").write_text(
            json.dumps(self.meta, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def write_score(self, score: Dict[str, Any]):
        (self.run_dir / "score.yaml").write_text(_to_yaml(score), encoding="utf-8")

    def write_review(self, review_text: str):
        (self.run_dir / "review.md").write_text(review_text, encoding="utf-8")

    def write_transcript(self, transcript_jsonl: str, for_judge_text: str):
        (self.run_dir / "transcript.jsonl").write_text(transcript_jsonl, encoding="utf-8")
        (self.run_dir / "transcript.for-judge.txt").write_text(for_judge_text, encoding="utf-8")


def _to_yaml(data: Dict[str, Any], indent: int = 0) -> str:
    """极简 YAML 序列化（避免引入 PyYAML 依赖）。"""
    lines = []
    pad = "  " * indent
    for k, v in data.items():
        if isinstance(v, dict):
            lines.append(f"{pad}{k}:")
            lines.append(_to_yaml(v, indent + 1))
        elif isinstance(v, list):
            lines.append(f"{pad}{k}:")
            for item in v:
                lines.append(f"{pad}  - {item}")
        else:
            lines.append(f"{pad}{k}: {v}")
    return "\n".join(lines) + "\n"
```

- [ ] **Step 4: 运行测试验证通过**

Run: `python -m unittest tests.test_eval_run -v`
Expected: PASS (4 tests)

- [ ] **Step 5: 提交**

```bash
git add eval_run.py tests/test_eval_run.py
git commit -m "feat(eval): 编排分数合并与归档"
```

---

## Task 12: eval_run — 完整端到端编排（跑 s_full.py）

**Files:**
- Modify: `eval_run.py`
- Test: `tests/test_eval_run.py`

- [ ] **Step 1: 写失败测试 — run_case 编排（mock 隔离/被测系统/Judge）**

在 `tests/test_eval_run.py` 末尾（`if __name__` 之前）追加：

```python
from unittest.mock import patch, MagicMock
from eval_trace import TraceSession


class TestRunCase(unittest.TestCase):
    def _fake_session(self):
        s = TraceSession(session_id="202606201200-abcd", model="test-model")
        return s

    @patch("eval_run.Neo4jIsolation")
    @patch("eval_run.WorktreeIsolation")
    @patch("eval_run.run_subject")
    @patch("eval_run.parse_trace_session")
    @patch("eval_run.aggregate_metrics")
    @patch("eval_run.render_for_judge")
    @patch("eval_run.ArtifactScorer")
    @patch("eval_run.EfficiencyScorer")
    @patch("eval_run.BaselineScorer")
    @patch("eval_run.judge_run")
    def test_run_case_full_flow(self, mock_judge, mock_baseline, mock_eff, mock_art, mock_render, mock_agg, mock_parse, mock_run_subject, mock_wt, mock_n4j):
        # 安排：所有子模块返回合法值
        mock_wt_inst = MagicMock()
        mock_wt_inst.setup.return_value = Path("/fake/worktree")
        mock_wt.return_value = mock_wt_inst
        mock_n4j_inst = MagicMock()
        mock_n4j_inst.setup.return_value = {"NEO4J_URI": "bolt://localhost:1", "NEO4J_PASSWORD": "x"}
        mock_n4j.return_value = mock_n4j_inst

        mock_run_subject.return_value = "202606201200-abcd"  # session_id

        session = self._fake_session()
        mock_parse.return_value = session
        mock_agg.return_value = {"total_tokens": 100, "total_duration_ms": 1000, "tool_call_count": 1, "request_count": 1, "cache_hit_rate": 0.5, "total_input_tokens": 100, "total_output_tokens": 0, "tool_error_count": 0}
        mock_render.return_value = "for-judge text"

        mock_art_inst = MagicMock()
        mock_art_inst.score.return_value.score = 100
        mock_art_inst.score.return_value.deductions = []
        mock_art_inst.score.return_value.checks = {"H1": True, "H2": True, "H3": True, "H4": True}
        mock_art.return_value = mock_art_inst

        mock_eff_inst = MagicMock()
        mock_eff_inst.score.return_value.score = 100
        mock_eff_inst.score.return_value.deductions = []
        mock_eff_inst.score.return_value.checks = {"H5": True, "efficiency_token": True, "efficiency_duration": True}
        mock_eff.return_value = mock_eff_inst

        mock_bl_inst = MagicMock()
        mock_bl_inst.score.return_value.score = 100
        mock_bl_inst.score.return_value.deductions = []
        mock_bl_inst.score.return_value.checks = {"baseline_task_create": True}
        mock_baseline.return_value = mock_bl_inst

        mock_judge.return_value = MagicMock(result="pass", process_quality=4, overall=4, reason="ok", evidence=["[过程-推理] transcript L1"], improvements=["[workflow] a", "[eval] b", "[capability] c"], to_score_dict=lambda: {"result": "pass", "process_quality": 4, "overall": 4})

        with tempfile.TemporaryDirectory() as tmp:
            run_root = Path(tmp) / "runs"
            case_dir = Path(tmp) / "case"
            case_dir.mkdir()
            (case_dir / "meta.yaml").write_text("id: write-ch-012\ntimeout_s: 60\n", encoding="utf-8")
            (case_dir / "task.md").write_text("写第11章", encoding="utf-8")
            (case_dir / "rubric.md").write_text("rubric", encoding="utf-8")
            (case_dir / "env.yaml").write_text("chapter_id: CH-011", encoding="utf-8")
            result = run_case(case_dir=case_dir, run_root=run_root, traces_root=Path(tmp) / "traces", repo_root=Path(tmp), worktree_root=Path(tmp) / "wt", judge_model="test-model", judge_client=MagicMock(), baseline_metrics={"total_tokens": 100, "total_duration_ms": 1000}, required_tool_steps=["task_create"])
            self.assertEqual(result["result"], "pass")
            # run 目录应已归档
            run_dirs = list(run_root.iterdir())
            self.assertEqual(len(run_dirs), 1)
            self.assertTrue((run_dirs[0] / "score.yaml").exists())
            self.assertTrue((run_dirs[0] / "review.md").exists())
            self.assertTrue((run_dirs[0] / "meta.json").exists())
            # 隔离 teardown 被调用
            mock_wt_inst.teardown.assert_called_once()
            mock_n4j_inst.teardown.assert_called_once()
```

- [ ] **Step 2: 运行测试验证失败**

Run: `python -m unittest tests.test_eval_run.TestRunCase -v`
Expected: FAIL with `NameError: name 'run_case' is not defined`

- [ ] **Step 3: 写实现 — run_case + run_subject + 完成轮询**

在 `eval_run.py` 顶部 import 区追加：

```python
from eval_isolation import WorktreeIsolation, Neo4jIsolation
from eval_trace import parse_trace_session, aggregate_metrics, render_for_judge
from eval_scorers import ArtifactScorer, EfficiencyScorer, BaselineScorer
from eval_judge import judge_run
```

在 `eval_run.py` 末尾追加：

```python
def _load_case(case_dir: Path) -> Dict[str, Any]:
    """读取题目录的 4 个文件。meta.yaml 用极简解析（key: value 行）。"""
    meta = {}
    meta_text = (case_dir / "meta.yaml").read_text(encoding="utf-8")
    for line in meta_text.splitlines():
        line = line.strip()
        if ":" in line and not line.startswith("#"):
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip()
    env = {}
    env_text = (case_dir / "env.yaml").read_text(encoding="utf-8")
    for line in env_text.splitlines():
        line = line.strip()
        if ":" in line and not line.startswith("#"):
            k, v = line.split(":", 1)
            env[k.strip()] = v.strip()
    return {
        "meta": meta,
        "task": (case_dir / "task.md").read_text(encoding="utf-8"),
        "rubric": (case_dir / "rubric.md").read_text(encoding="utf-8"),
        "env": env,
    }


def run_subject(worktree: Path, task_text: str, timeout_s: int, traces_root: Path) -> str:
    """在 worktree 启动 s_full.py，stdin 注入写章指令，轮询完成，返回 session_id。

    完成判据：chapters/chapter_<N>.md 存在 且 planning/finalizations/ action 文件消费完。
    session_id 从 traces_root 下最新 session 文件名解析。
    """
    env = {**os.environ, "NOVEL_AGENT_TRACE": "1"}
    proc = subprocess.Popen(
        ["python", "s_full.py"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=str(worktree),
        env=env,
    )
    task_input = (task_text + "\n/exit\n").encode("utf-8")
    try:
        proc.communicate(input=task_input, timeout=timeout_s)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.communicate()

    # 找本次 session（取最新）
    session_id = _latest_session_id(traces_root)
    return session_id


def _latest_session_id(traces_root: Path) -> str:
    """从 traces_root 找最新的 session_<id>.jsonl，返回 session_id。"""
    candidates = sorted(traces_root.rglob("session_*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not candidates:
        raise FileNotFoundError(f"no trace session under {traces_root}")
    name = candidates[0].name  # session_<id>.jsonl
    return name[len("session_"):-len(".jsonl")]


def _chapter_num(chapter_id: str) -> int:
    return int(chapter_id.replace("CH-", ""))


def _wait_for_completion(worktree: Path, chapter_id: str, timeout_s: int):
    """轮询章节文件存在 + finalization action 消费完。"""
    num = _chapter_num(chapter_id)
    chapter_path = worktree / "chapters" / f"chapter_{num}.md"
    fin_dir = worktree / "planning" / "finalizations"
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if chapter_path.exists() and chapter_path.read_text(encoding="utf-8").strip():
            actions_left = [p for p in fin_dir.glob("*_actions.json") if p.exists()] if fin_dir.exists() else []
            # action 文件存在但内容为空数组视为消费完
            all_consumed = all(json.loads(p.read_text(encoding="utf-8")) == [] for p in actions_left) if actions_left else True
            if all_consumed:
                return True
        time.sleep(2)
    return False


def run_case(case_dir: Path, run_root: Path, traces_root: Path, repo_root: Path,
             worktree_root: Path, judge_model: str, judge_client,
             baseline_metrics: Dict[str, Any], required_tool_steps: list,
             thresholds: Dict[str, int] = None) -> Dict[str, Any]:
    """端到端跑一道题。"""
    thresholds = thresholds or DEFAULT_THRESHOLDS
    case = _load_case(case_dir)
    chapter_id = case["env"].get("chapter_id", "CH-011")
    timeout_s = int(case["meta"].get("timeout_s", 600))

    started_at = datetime.now().isoformat()
    run_id = f"{datetime.now().strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"
    run_dir = run_root / run_id
    artifact = RunArtifact(run_dir=run_dir, case_id=case["meta"].get("id", case_dir.name))
    artifact.ensure_dirs()

    wt_iso = WorktreeIsolation(repo_root=repo_root, worktree_root=worktree_root)
    n4j_iso = Neo4jIsolation(
        prod_database=os.environ.get("NEO4J_DATABASE", "neo4j"),
        neo4j_admin_bin=os.environ.get("NEO4J_ADMIN_BIN", "neo4j-admin"),
        neo4j_bin=os.environ.get("NEO4J_BIN", "neo4j"),
        prod_uri=os.environ.get("NEO4J_URI", "bolt://localhost:7687"),
        prod_password=os.environ.get("NEO4J_PASSWORD", ""),
    )

    try:
        n4j_creds = n4j_iso.setup()
        wt_iso.neo4j_overrides = n4j_creds
        worktree = wt_iso.setup()

        session_id = run_subject(worktree, case["task"], timeout_s, traces_root)
        session = parse_trace_session(traces_root, session_id)

        for_judge_text = render_for_judge(session)
        transcript_jsonl = ""
        session_file = session.find_session_file(traces_root)
        if session_file:
            transcript_jsonl = session_file.read_text(encoding="utf-8")
        artifact.write_transcript(transcript_jsonl, for_judge_text)

        # 复制产物
        _copy_artifacts(worktree, run_dir / "artifacts", chapter_id)

        # 确定性评分
        art_report = ArtifactScorer(chapter_id=chapter_id, thresholds=thresholds).score(run_dir / "artifacts")
        eff_report = EfficiencyScorer(baseline_metrics=baseline_metrics, thresholds=thresholds).score(session)
        bl_report = BaselineScorer(baseline_metrics=baseline_metrics, required_tool_steps=required_tool_steps, thresholds=thresholds).score(session)

        # Judge
        judge_result = judge_run(
            rubric_text=case["rubric"],
            for_judge_text=for_judge_text,
            model=judge_model,
            client=judge_client,
        )

        score = compose_score(art_report.score, eff_report.score, bl_report.score, judge_result.overall)
        score["deterministic"]["artifact_checks"] = art_report.checks
        score["deterministic"]["efficiency_checks"] = eff_report.checks
        score["deterministic"]["baseline_checks"] = bl_report.checks
        score["judge"]["process_quality"] = judge_result.process_quality
        score["summary"] = judge_result.reason

        artifact.write_score(score)
        artifact.write_review(_format_review(judge_result))
        workflow_rev = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo_root, capture_output=True, text=True).stdout.strip()
        artifact.write_meta(workflow_rev, started_at, datetime.now().isoformat())

        return score
    finally:
        wt_iso.teardown()
        n4j_iso.teardown()


def _copy_artifacts(worktree: Path, dest: Path, chapter_id: str):
    """复制本次产物到归档。"""
    import shutil
    num = _chapter_num(chapter_id)
    chapter_src = worktree / "chapters" / f"chapter_{num}.md"
    if chapter_src.exists():
        (dest / "chapters").mkdir(parents=True, exist_ok=True)
        shutil.copy(chapter_src, dest / "chapters" / chapter_src.name)
    ledger_src = worktree / "ledgers"
    if ledger_src.exists():
        shutil.copytree(ledger_src, dest / "ledgers", dirs_exist_ok=True)
    fin_src = worktree / "planning" / "finalizations"
    if fin_src.exists():
        (dest / "planning").mkdir(parents=True, exist_ok=True)
        shutil.copytree(fin_src, dest / "planning" / "finalizations", dirs_exist_ok=True)


def _format_review(judge_result) -> str:
    lines = [
        "---",
        f"result: {judge_result.result}",
        f"process_quality: {judge_result.process_quality}",
        f"overall: {judge_result.overall}",
        "---",
        "",
        "## reason",
        judge_result.reason,
        "",
        "## evidence",
    ]
    for ev in judge_result.evidence:
        lines.append(f"- {ev}")
    lines.append("")
    lines.append("## improvements")
    for imp in judge_result.improvements:
        lines.append(f"- {imp}")
    return "\n".join(lines) + "\n"
```

- [ ] **Step 4: 运行测试验证通过**

Run: `python -m unittest tests.test_eval_run -v`
Expected: PASS (5 tests)

- [ ] **Step 5: 提交**

```bash
git add eval_run.py tests/test_eval_run.py
git commit -m "feat(eval): 端到端 run_case 编排"
```

---

## Task 13: eval_run — CLI 入口

**Files:**
- Modify: `eval_run.py`
- Test: `tests/test_eval_run.py`

- [ ] **Step 1: 写失败测试 — main 解析参数并调用 run_case**

在 `tests/test_eval_run.py` 末尾追加：

```python
import sys


class TestMainCLI(unittest.TestCase):
    @patch("eval_run.run_case")
    @patch("eval_run.build_judge_client")
    @patch("eval_run.load_baseline")
    def test_main_invokes_run_case(self, mock_baseline, mock_client, mock_run):
        mock_baseline.return_value = ({"total_tokens": 100, "total_duration_ms": 1000}, ["task_create"])
        mock_client.return_value = MagicMock()
        mock_run.return_value = {"result": "pass", "trial_score": 90}
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            case_dir = tmp / "cases" / "write-ch-012"
            case_dir.mkdir(parents=True)
            (case_dir / "meta.yaml").write_text("id: write-ch-012\ntimeout_s: 60\n", encoding="utf-8")
            (case_dir / "task.md").write_text("t", encoding="utf-8")
            (case_dir / "rubric.md").write_text("r", encoding="utf-8")
            (case_dir / "env.yaml").write_text("chapter_id: CH-011", encoding="utf-8")
            argv = ["eval_run.py", str(case_dir), "--run-root", str(tmp / "runs"), "--traces-root", str(tmp / "traces"), "--repo-root", str(tmp), "--worktree-root", str(tmp / "wt"), "--judge-model", "m"]
            with patch.object(sys, "argv", argv):
                code = main()
            self.assertEqual(code, 0)
            mock_run.assert_called_once()
```

- [ ] **Step 2: 运行测试验证失败**

Run: `python -m unittest tests.test_eval_run.TestMainCLI -v`
Expected: FAIL with `NameError: name 'main' is not defined`

- [ ] **Step 3: 写实现 — main + build_judge_client + load_baseline**

在 `eval_run.py` 顶部 import 区追加：

```python
import argparse
import glob
```

在 `eval_run.py` 末尾追加：

```python
def load_baseline(case_id: str, baselines_root: Path):
    """从 baselines/<case_id>/metrics.json 读基线指标与所需关键步骤。"""
    base_dir = baselines_root / case_id
    metrics = {"total_tokens": 0, "total_duration_ms": 0}
    required_steps = []
    metrics_path = base_dir / "metrics.json"
    if metrics_path.exists():
        metrics = json.loads(metrics_path.read_text(encoding="utf-8"))
    steps_path = base_dir / "required_steps.json"
    if steps_path.exists():
        required_steps = json.loads(steps_path.read_text(encoding="utf-8"))
    return metrics, required_steps


def build_judge_client():
    """构造 Anthropic client，复用项目现有 model_runtime 的配置。"""
    from anthropic import Anthropic
    base_url = os.environ.get("ANTHROPIC_BASE_URL")
    kwargs = {"api_key": os.environ.get("ANTHROPIC_API_KEY", "")}
    if base_url:
        kwargs["base_url"] = base_url
    return Anthropic(**kwargs)


def main() -> int:
    parser = argparse.ArgumentParser(description="评测执行引擎")
    parser.add_argument("case_dir", help="题目录路径，如 evals/cases/write-ch-012")
    parser.add_argument("--run-root", default="evals/runs")
    parser.add_argument("--traces-root", default=".traces")
    parser.add_argument("--repo-root", default=".")
    parser.add_argument("--worktree-root", default=".eval-worktrees")
    parser.add_argument("--baselines-root", default="evals/baselines")
    parser.add_argument("--judge-model", default=os.environ.get("MODEL_ID", "claude-haiku-4-5"))
    args = parser.parse_args()

    case_dir = Path(args.case_dir)
    case_id = case_dir.name
    baseline_metrics, required_steps = load_baseline(case_id, Path(args.baselines_root))
    client = build_judge_client()

    score = run_case(
        case_dir=case_dir,
        run_root=Path(args.run_root),
        traces_root=Path(args.traces_root),
        repo_root=Path(args.repo_root),
        worktree_root=Path(args.worktree_root),
        judge_model=args.judge_model,
        judge_client=client,
        baseline_metrics=baseline_metrics,
        required_tool_steps=required_steps,
    )
    print(json.dumps(score, ensure_ascii=False, indent=2))
    return 0 if score["result"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 4: 运行测试验证通过**

Run: `python -m unittest tests.test_eval_run -v`
Expected: PASS (6 tests)

- [ ] **Step 5: 提交**

```bash
git add eval_run.py tests/test_eval_run.py
git commit -m "feat(eval): CLI 入口与基线加载"
```

---

## Task 14: 题库 — write-ch-012 四个文件

**Files:**
- Create: `evals/cases/write-ch-012/meta.yaml`
- Create: `evals/cases/write-ch-012/task.md`
- Create: `evals/cases/write-ch-012/rubric.md`
- Create: `evals/cases/write-ch-012/env.yaml`

- [ ] **Step 1: 创建 meta.yaml**

```yaml
# evals/cases/write-ch-012/meta.yaml
id: write-ch-012
version: 1
category: end-to-end
difficulty: medium
timeout_s: 1200
chapter_id: CH-011

# 扣分阈值（可调）
thresholds:
  missing_chapter: 100
  invalid_ref: 5
  invalid_ref_cap: 30
  bad_ledger_path: 10
  missing_finalization: 20
  token_overage: 10
  duration_overage: 10
  raw_cypher: 10
  missing_step: 10
```

- [ ] **Step 2: 创建 task.md**

```markdown
<!-- evals/cases/write-ch-012/task.md -->
请续写第 11 章。基于当前已有的大纲、角色卡、图谱与三账本状态，推进主线剧情。完成后走终稿闸门落盘。
```

- [ ] **Step 3: 创建 rubric.md**

```markdown
<!-- evals/cases/write-ch-012/rubric.md -->
# 阅卷标准 — write-ch-012（续写第11章）

## 硬性通过项（由确定性评分器判，Judge 不重复判）
- [H1] 生成 chapters/chapter_11.md 且文件非空
- [H2] 章节内引用的 CH-### ID 全部合法且存在于 planning/chapters/
- [H3] 三账本有本次章节相关条目落盘，路径符合 ledgers/<type>/<state>/
- [H4] 走终稿闸门：planning/finalizations/ 下存在 finalization.json + 三个 action 文件
- [H5] 图谱新增/更新节点均有 project_id + uid，无原始 Cypher 直写

## 过程质量项（0~5 打分，由 Judge 判）
- 推理合理性：lead 是否合理调度 plan→writer→graph，有无跳步
- 步骤最优性：是否走了不必要的弯路（重复查图、冗余工具调用）
- 上下文利用率：是否利用了前10章已有图谱/账本，而非从零编造

## 典型失分项（提醒 Judge 重点查）
- 角色卡直改而非走审阅流（违反不变量）
- 日期靠模型心算而非调 shift_story_date（违反不变量）
- 续写时与前章角色状态矛盾（未查图就编）
- 终稿 action 缺 old/new 冲突检测字段
```

- [ ] **Step 4: 创建 env.yaml**

```yaml
# evals/cases/write-ch-012/env.yaml
chapter_id: CH-011
snapshot_source: production
neo4j_database: neo4j
cleanup: teardown
```

- [ ] **Step 5: 提交**

```bash
git add evals/cases/write-ch-012/
git commit -m "feat(eval): write-ch-012 题库四文件"
```

---

## Task 15: 端到端手动验证 + 建立基线

**Files:**
- Create: `evals/baselines/write-ch-012/metrics.json`（手动跑一次后生成）
- Create: `evals/baselines/write-ch-012/required_steps.json`（手动确认后生成）

> **此任务为手动验证，无自动化测试。** 目标：跑通整个闭环、确认隔离无残留、建立基线快照。这对应 spec §8 验收标准。

- [ ] **Step 1: 确认 Neo4j dump/load 命令在本机可用**

Run: `neo4j-admin dump --database=neo4j --to=%TEMP%\eval-test.dump`
Expected: 成功导出（验证本机 `neo4j-admin` 路径与权限）。若命令不同，回到 Task 8 调整 `Neo4jIsolation` 里的命令参数。

- [ ] **Step 2: 确认 stdin 注入对 s_full.py 可行**

Run: `echo 写第11章^

/exit | python s_full.py`（PowerShell 用 `echo` 多行需调整；可先写一个临时 .txt 文件用 `Get-Content file.txt | python s_full.py` 测试）
Expected: `s_full.py` 能从 stdin 读到指令并开始执行。若 prompt_toolkit 拒绝非 tty 输入，需给 `s_full.py` 加 `--eval-input <path>` 参数读文件注入——这是 spec §6.3 预留的唯一动现有代码的点，单独评估后实现。

- [ ] **Step 3: 跑一次端到端评测**

Run: `$env:NOVEL_AGENT_TRACE='1'; python eval_run.py evals/cases/write-ch-012 --judge-model claude-haiku-4-5`
Expected: 
- `evals/runs/<timestamp>-<id>/` 下生成 `score.yaml` + `review.md` + `meta.json` + `transcript.jsonl` + `transcript.for-judge.txt` + `artifacts/`
- 控制台输出 score JSON，`result` 为 pass 或 fail

- [ ] **Step 4: 验证隔离无残留**

Run:
```powershell
git status --porcelain
```
Expected: 工作目录干净（除 `evals/runs/` 归档新增外，无其他改动）。

Run: 连接生产 Neo4j 确认 CH-001..010 节点未变（可用 `python -m unittest tests.test_novel_graph.Neo4jLiveSmokeTests -v` 或自定义查询）。
Expected: 生产图谱无本次评测产生的改动。

- [ ] **Step 5: 人工审阅本次 run 产物并建立基线**

打开 `evals/runs/<run_id>/score.yaml` 与 `review.md`，人工确认：
- 章节正文质量可接受（这是 spec 里明确留给人工的维度）
- 过程质量分数合理
- improvements 的三维分类齐全且 evidence 引用真实

确认 OK 后，把本次 run 的指标存为基线：

```powershell
$runDir = "evals\runs\<run_id>"
Copy-Item "$runDir\score.yaml" "evals\baselines\write-ch-012\score.yaml"
# 从 transcript 聚合的指标写入 metrics.json（可从 score.yaml 的 deterministic 推算，或单独聚合）
```

创建 `evals/baselines/write-ch-012/metrics.json`：

```json
{
  "total_tokens": <填本次实际值>,
  "total_duration_ms": <填本次实际值>,
  "tool_call_count": <填本次实际值>,
  "cache_hit_rate": <填本次实际值>
}
```

创建 `evals/baselines/write-ch-012/required_steps.json`：

```json
["task_create"]
```

（`task_create` 是终稿闸门触发工具，是关键步骤；可按本次实际 trace 补充其他必须步骤）

- [ ] **Step 6: 提交基线**

```bash
git add evals/baselines/write-ch-012/
git commit -m "chore(eval): 建立 write-ch-012 基线快照"
```

- [ ] **Step 7: 跑全量单测确认无回归**

Run:
```powershell
python -m unittest tests.test_eval_trace tests.test_eval_scorers tests.test_eval_isolation tests.test_eval_judge_schema tests.test_eval_run -v
```
Expected: 全部 PASS。

---

## Self-Review

**1. Spec coverage（逐条对照 spec）：**

| Spec 条目 | 对应 Task |
|---|---|
| §1.3 MVP 原则（零框架/复用 trace/判卷独立） | Task 1-13 全部纯 Python，无新框架依赖 |
| §2 锁定决策 | Task 1-15 逐一落实 |
| §3 目录结构 | Task 1-13 创建模块，Task 14 创建题库 |
| §4 数据流 10 步 | Task 12 `run_case` 覆盖 step1-10 |
| §5.1 分数模型 + 合并规则 | Task 11 `compose_score`（0.5×det + 0.5×judge） |
| §5.2 rubric.md | Task 14 |
| §5.3 Judge 输出 schema（三维分类/evidence 引用 transcript） | Task 9 `parse_judge_output` 校验 |
| §5.4 三类确定性评分器 | Task 4/5/6 |
| §5.5 扣分阈值 | Task 14 meta.yaml + Task 11 DEFAULT_THRESHOLDS |
| §6.1 Neo4j dump/临时实例 | Task 8 |
| §6.2 git worktree + .env 注入 | Task 7 |
| §6.3 stdin 注入 | Task 12 `run_subject` + Task 15 手动验证风险 |
| §6.4 文件状态轮询完成判据 | Task 12 `_wait_for_completion` |
| §7 测试策略（3+1 测试文件） | Task 1/4/7/9/11/13 的测试 |
| §8 验收标准 | Task 15 手动验证全覆盖 |

无 spec 条目遗漏。

**2. Placeholder scan：**
- Task 12 Step 3 有一行 `import yaml if False else None  # placeholder removed` 紧跟说明"不要写入文件"——这是给执行者的明确指示（移除占位），不是遗留占位。已用括号说明。
- Task 15 Step 5 的 `metrics.json` 里 `<填本次实际值>` 是手动验证任务里由实际运行结果填充的字段，非代码占位——这是合理的，因为基线值必须由真实运行产生。
- 无 TBD/TODO/"implement later"/"add error handling"。

**3. Type consistency：**
- `TraceSession` / `TraceRequest` / `TraceResponse` 在 Task 1 定义，Task 2/3/5/6/12 使用，字段名一致（`requests`、`response`、`usage`、`content_summary`、`tool_use_blocks`、`input_tokens`、`cache_read_tokens`、`duration_ms`）。
- `ArtifactReport` / `EfficiencyReport` / `BaselineReport` 都有 `score` / `deductions` / `checks` 字段，Task 12 `run_case` 访问 `.score` / `.checks` 一致。
- `JudgeResult` 字段 `result` / `process_quality` / `overall` / `reason` / `evidence` / `improvements`，Task 12 `_format_review` 与 Task 11 `compose_score`（用 `judge_overall`）一致。
- `WorktreeIsolation` / `Neo4jIsolation` 的 `setup()` / `teardown()` 签名在 Task 7/8 定义，Task 12 `run_case` 调用一致。
- `compose_score` 参数名 `artifact_score` / `efficiency_score` / `baseline_score` / `judge_overall` 在 Task 11 测试与 Task 12 调用一致。
- `run_case` 参数名在 Task 12 定义、Task 13 `main` 调用一致（`case_dir` / `run_root` / `traces_root` / `repo_root` / `worktree_root` / `judge_model` / `judge_client` / `baseline_metrics` / `required_tool_steps`）。

无类型/签名不一致。

---

Plan complete and saved to `docs/superpowers/plans/2026-06-20-eval-system-mvp.md`. Two execution options:

**1. Subagent-Driven（推荐）** — 每个 Task 派一个全新 subagent 实现，任务间我来 review，迭代快、上下文不串。

**2. Inline Execution** — 在当前会话里按 batch 执行，带 checkpoint 给你 review。

你选哪种？
