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
        return self.usage.get("input_tokens", 0) or 0

    @property
    def output_tokens(self) -> int:
        return self.usage.get("output_tokens", 0) or 0

    @property
    def cache_read_tokens(self) -> int:
        return self.usage.get("cache_read_input_tokens", 0) or 0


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


def _new_metric_bucket() -> Dict[str, Any]:
    return {
        "total_input_tokens": 0,
        "total_output_tokens": 0,
        "total_duration_s": 0.0,
        "request_count": 0,
        "tool_call_count": 0,
        "tool_error_count": 0,
        "tool_error_rate": 0.0,
        "cache_read_tokens": 0,
        "cache_hit_rate": 0.0,
        "graph_query_count": 0,
        "graph_dryrun_count": 0,
    }


def _accumulate(bucket: Dict[str, Any], req: TraceRequest):
    bucket["request_count"] += 1
    if req.response is None:
        pass
    else:
        bucket["total_input_tokens"] += req.response.input_tokens
        bucket["total_output_tokens"] += req.response.output_tokens
        bucket["total_duration_s"] += req.response.duration_ms / 1000
        bucket["tool_call_count"] += req.response.tool_use_blocks
        bucket["cache_read_tokens"] += req.response.cache_read_tokens
    seen_tool_ids = bucket.setdefault("_seen_tool_ids", set())
    for msg in req.messages:
        content = msg.get("content")
        if not isinstance(content, list):
            continue
        for block in content:
            if not isinstance(block, dict):
                continue
            btype = block.get("type")
            if btype == "tool_result":
                tid = block.get("tool_use_id", "")
                if tid in seen_tool_ids:
                    continue
                seen_tool_ids.add(tid)
                c = block.get("content", "")
                cs = json.dumps(c, ensure_ascii=False) if isinstance(c, list) else str(c)
                if block.get("is_error", False) or cs.lstrip().startswith("Error"):
                    bucket["tool_error_count"] += 1
            elif btype == "tool_use":
                tid = block.get("id", "")
                if tid in seen_tool_ids:
                    continue
                seen_tool_ids.add(tid)
                name = block.get("name", "")
                inp = block.get("input", {}) or {}
                if name == "send_message" and inp.get("to") == "graph_agent" and inp.get("blocking"):
                    bucket["graph_query_count"] += 1
                elif name == "dryrun_graph_actions":
                    bucket["graph_dryrun_count"] += 1


def _finalize_bucket(bucket: Dict[str, Any]):
    bucket.pop("_seen_tool_ids", None)
    denom = bucket["total_input_tokens"] + bucket["cache_read_tokens"]
    if denom > 0:
        bucket["cache_hit_rate"] = round(bucket["cache_read_tokens"] / denom, 4)
    if bucket["tool_call_count"] > 0:
        bucket["tool_error_rate"] = round(bucket["tool_error_count"] / bucket["tool_call_count"], 4)


def aggregate_metrics(session: TraceSession) -> Dict[str, Any]:
    """聚合一次 session 的执行指标，分 session 总量与 by_agent 两层。

    返回字段（每层 11 项）：
      total_input_tokens / total_output_tokens
      total_duration_s / request_count / tool_call_count
      tool_error_count / tool_error_rate
      cache_read_tokens / cache_hit_rate
      graph_query_count / graph_dryrun_count
    """
    session_bucket = _new_metric_bucket()
    by_agent: Dict[str, Dict[str, Any]] = {}
    for req in session.requests:
        agent = req.agent or "_unknown"
        if agent not in by_agent:
            by_agent[agent] = _new_metric_bucket()
        _accumulate(session_bucket, req)
        _accumulate(by_agent[agent], req)
    _finalize_bucket(session_bucket)
    for b in by_agent.values():
        _finalize_bucket(b)
    return {"session": session_bucket, "by_agent": by_agent}


_SYSTEM_PROMPT_TRUNCATE_LEN = 200  # 保留兼容，render 不再使用
_MESSAGE_CONTENT_TRUNCATE_LEN = 300
_TOOL_RESULT_OK_LEN = 80
_ASSISTANT_TEXT_LEN = 200
_USER_TEXT_LEN = 200
_BASH_COMMAND_LEN = 120
_TOOL_INPUT_FALLBACK_LEN = 200


def _truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"...[truncated, total {len(text)} chars]"


def _text_from_content(content) -> str:
    """从 message content（str 或 block list）提取纯文本。"""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for b in content:
            if isinstance(b, dict) and b.get("type") == "text":
                parts.append(b.get("text", ""))
        return "".join(parts)
    return str(content)


def _summarize_tool_input(name: str, inp: Dict[str, Any]) -> str:
    if name == "read_file":
        return f'read_file(path="{inp.get("path", "?")}")'
    if name == "bash":
        cmd = str(inp.get("command", ""))
        return f'bash(command="{_truncate(cmd, _BASH_COMMAND_LEN)}")'
    if name == "task_create":
        parts = [f'subject="{inp.get("subject", "?")}"']
        if "chapter_id" in inp:
            parts.append(f'chapter_id="{inp["chapter_id"]}"')
        if "owner" in inp:
            parts.append(f'owner="{inp["owner"]}"')
        return f"task_create({', '.join(parts)})"
    if name == "task_update":
        parts = [f'task_id={inp.get("task_id", "?")}']
        if "status" in inp:
            parts.append(f'status="{inp["status"]}"')
        return f"task_update({', '.join(parts)})"
    if name == "send_message":
        parts = [f'to="{inp.get("to", "?")}"']
        if "blocking" in inp:
            parts.append(f'blocking={str(inp["blocking"]).lower()}')
        return f"send_message({', '.join(parts)})"
    if name == "get_ledger_brief":
        return f'get_ledger_brief(current_chapter="{inp.get("current_chapter", "?")}")'
    if name == "get_character_cards":
        return f"get_character_cards(character_ids={json.dumps(inp.get('character_ids', []), ensure_ascii=False)})"
    if name == "shift_story_date":
        return f'shift_story_date(base_date="{inp.get("base_date", "?")}", offset_days={inp.get("offset_days", "?")})'
    raw = json.dumps(inp, ensure_ascii=False)
    return f"{name}({_truncate(raw, _TOOL_INPUT_FALLBACK_LEN)})"


def _render_tool_result(block: Dict[str, Any]) -> str:
    content = block.get("content", "")
    if isinstance(content, list):
        content = json.dumps(content, ensure_ascii=False)
    s = str(content)
    is_err = block.get("is_error", False) or s.lstrip().startswith("Error")
    if is_err:
        return f"[tool_result ERROR] {_truncate(s, _MESSAGE_CONTENT_TRUNCATE_LEN)}"
    return f"[tool_result] {_truncate(s, _TOOL_RESULT_OK_LEN)}"


def _render_message(msg: Dict[str, Any]) -> List[str]:
    role = msg.get("role", "?")
    content = msg.get("content")
    out: List[str] = []
    if isinstance(content, str):
        if role == "user":
            out.append(f"[user] {_truncate(content, _USER_TEXT_LEN)}")
        elif role == "assistant":
            out.append(f"[assistant] {_truncate(content, _ASSISTANT_TEXT_LEN)}")
        return out
    if not isinstance(content, list):
        return out
    for block in content:
        if not isinstance(block, dict):
            continue
        btype = block.get("type")
        if role == "assistant":
            if btype == "thinking":
                continue  # 跳过
            elif btype == "text":
                txt = block.get("text", "")
                if txt:
                    out.append(f"[assistant] {_truncate(txt, _ASSISTANT_TEXT_LEN)}")
            elif btype == "tool_use":
                name = block.get("name", "?")
                inp = block.get("input", {})
                out.append(f"[tool_call] {_summarize_tool_input(name, inp)}")
        elif role == "user":
            if btype == "tool_result":
                continue  # 跳过 tool_result
            elif btype == "text":
                txt = block.get("text", "")
                if txt:
                    out.append(f"[user] {_truncate(txt, _USER_TEXT_LEN)}")
    return out


def _render_response(resp: TraceResponse) -> str:
    return (
        f"[response] stop={resp.stop_reason} "
        f"tool_use={resp.tool_use_blocks} duration={resp.duration_ms}ms"
    )


def _render_overview(session: TraceSession) -> str:
    from collections import OrderedDict
    stats: Dict[str, Dict[str, int]] = OrderedDict()
    for req in session.requests:
        a = req.agent
        if a not in stats:
            stats[a] = {"requests": 0, "tool_calls": 0, "errors": 0}
        s = stats[a]
        s["requests"] += 1
        if req.response is not None:
            s["tool_calls"] += req.response.tool_use_blocks
        for msg in req.messages:
            content = msg.get("content")
            if not isinstance(content, list):
                continue
            for block in content:
                if isinstance(block, dict) and block.get("type") == "tool_result" and block.get("is_error", False):
                    s["errors"] += 1
    lines = ["## Overview"]
    for a, s in stats.items():
        lines.append(f"- {a}: {s['requests']} requests, {s['tool_calls']} tool_calls, {s['errors']} errors")
    total = {"r": 0, "t": 0, "e": 0}
    for s in stats.values():
        total["r"] += s["requests"]
        total["t"] += s["tool_calls"]
        total["e"] += s["errors"]
    lines.append(f"- session totals: {total['r']} requests, {total['t']} tool_calls, {total['e']} errors")
    lines.append("")
    return "\n".join(lines)


def render_for_judge(session: TraceSession) -> str:
    """生成判卷用压缩摘要：增量 tool_call、Overview 头部、assistant 决策文本。"""
    lines = [f"# Session {session.session_id} (model={session.model})", ""]
    lines.append(_render_overview(session))
    cursor: Dict[str, int] = {}
    for idx, req in enumerate(session.requests, 1):
        lines.append(f"## Request {idx} [{req.agent}] (req_id={req.request_id})")
        agent = req.agent
        start = cursor.get(agent, 0)
        if len(req.messages) < start:
            start = 0  # compaction 防御
        new_msgs = req.messages[start:]
        cursor[agent] = len(req.messages)
        for msg in new_msgs:
            lines.extend(_render_message(msg))
        if req.response is not None:
            lines.append(_render_response(req.response))
        lines.append("")
    return "\n".join(lines)


def render_for_judge_by_agent(session: TraceSession) -> Dict[str, str]:
    """按 agent 拆分 transcript，返回 {agent_name: transcript_text}。"""
    # 按 agent 分组请求
    requests_by_agent: Dict[str, List[TraceRequest]] = {}
    for req in session.requests:
        agent = req.agent or "_unknown"
        if agent not in requests_by_agent:
            requests_by_agent[agent] = []
        requests_by_agent[agent].append(req)

    result: Dict[str, str] = {}
    for agent, requests in requests_by_agent.items():
        lines = [f"# Agent: {agent} (session={session.session_id})", ""]
        # 统计该 agent 的基本信息
        total_tool_calls = sum(req.response.tool_use_blocks if req.response else 0 for req in requests)
        total_errors = 0
        for req in requests:
            for msg in req.messages:
                content = msg.get("content")
                if isinstance(content, list):
                    for block in content:
                        if isinstance(block, dict) and block.get("type") == "tool_result" and block.get("is_error", False):
                            total_errors += 1
        lines.append(f"## Overview")
        lines.append(f"- {len(requests)} requests, {total_tool_calls} tool_calls, {total_errors} errors")
        lines.append("")

        # 渲染该 agent 的所有请求
        cursor: Dict[str, int] = {}
        for idx, req in enumerate(requests, 1):
            lines.append(f"## Request {idx} (req_id={req.request_id})")
            start = cursor.get(agent, 0)
            if len(req.messages) < start:
                start = 0
            new_msgs = req.messages[start:]
            cursor[agent] = len(req.messages)
            for msg in new_msgs:
                lines.extend(_render_message(msg))
            if req.response is not None:
                lines.append(_render_response(req.response))
            lines.append("")

        result[agent] = "\n".join(lines)

    return result
