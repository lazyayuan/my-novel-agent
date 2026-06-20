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
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue  # skip corrupted lines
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
