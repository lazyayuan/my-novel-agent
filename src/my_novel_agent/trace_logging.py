"""追踪日志模块 — 记录完整的请求 payload 用于缓存分析"""

import json
import os
import uuid
from datetime import datetime, timezone, timedelta

_CST = timezone(timedelta(hours=8))
from pathlib import Path
from typing import Any, Dict, Optional


def _json_serializer(obj: Any) -> Any:
    """自定义 JSON 序列化器，处理 Anthropic API 对象类型"""
    # 处理 Anthropic 的 Block 类型（ThinkingBlock, TextBlock, ToolUseBlock 等）
    if hasattr(obj, "type"):
        result = {"type": obj.type}
        if hasattr(obj, "text"):
            result["text"] = obj.text
        if hasattr(obj, "name"):
            result["name"] = obj.name
        if hasattr(obj, "input"):
            result["input"] = obj.input
        if hasattr(obj, "id"):
            result["id"] = obj.id
        if hasattr(obj, "thinking"):
            result["thinking"] = obj.thinking
        return result
    # 处理其他不可序列化的对象
    return str(obj)


class TraceLogger:
    """记录完整的请求 payload 用于缓存分析

    与 runtime_logging.py 独立，写入 .traces/ 目录。
    通过 NOVEL_AGENT_TRACE=1 环境变量或 enabled 参数启用。
    """

    def __init__(
        self,
        enabled: Optional[bool] = None,
        log_dir: str = None,
    ):
        if enabled is None:
            enabled = os.environ.get("NOVEL_AGENT_TRACE", "").lower() in ("1", "true", "yes")
        self.enabled = enabled
        self.log_dir = Path(log_dir or os.environ.get("NOVEL_AGENT_TRACE_DIR", ".traces"))
        self._session_id: Optional[str] = None
        self._seq: int = 0
        self._file = None

        if self.enabled:
            self.log_dir.mkdir(parents=True, exist_ok=True)

    def start_session(self, session_id: str, model: str) -> None:
        """开始新的 trace session

        如果 trace 文件已存在（session switch 场景），追加而非覆盖。
        """
        if not self.enabled:
            return

        self._session_id = session_id
        self._seq = 0

        # 创建 session 文件
        date_str = datetime.now().strftime("%Y%m%d")
        date_dir = self.log_dir / date_str
        date_dir.mkdir(parents=True, exist_ok=True)

        filename = f"session_{session_id}.jsonl"
        filepath = date_dir / filename
        is_resume = filepath.exists() and filepath.stat().st_size > 0

        self._file = open(filepath, "a" if is_resume else "w", encoding="utf-8")

        if is_resume:
            self._write_event("trace_session_resumed", {
                "session_id": session_id,
                "model": model,
            })
        else:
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

    def _write_event(self, event: str, data: Dict[str, Any], agent: Optional[str] = None) -> None:
        """写入一条 JSONL 记录"""
        if not self._file:
            return

        self._seq += 1
        now = datetime.now(_CST)

        record = {
            "ts": now.isoformat(),
            "epoch_ms": int(now.timestamp() * 1000),
            "session_id": self._session_id,
            "seq": self._seq,
            "event": event,
            "data": data,
        }

        if agent:
            record["agent"] = agent

        self._file.write(json.dumps(record, ensure_ascii=False, default=_json_serializer) + "\n")
        self._file.flush()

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
            "model": payload.get("model", "unknown"),
            "system_prompt": payload.get("system_prompt", ""),
            "tools": payload.get("tools", []),
            "messages": payload.get("messages", []),
            "metadata": payload.get("metadata", {}),
        }, agent=agent)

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
            "stop_reason": response.get("stop_reason", "unknown"),
            "usage": response.get("usage", {}),
            "content_summary": response.get("content_summary", {}),
            "content": response.get("content", []),
            "duration_ms": response.get("duration_ms", 0),
        }, agent=agent)

    def log_tool_summary(
        self,
        agent: str,
        request_id: str,
        total_duration_ms: int,
        tool_count: int,
        tools: list = None,
    ) -> None:
        """记录一次请求中所有工具调用的总耗时

        Args:
            agent: agent 名称
            request_id: 关联的请求 ID（与 log_request/log_response 对应）
            total_duration_ms: 所有工具调用的总耗时（毫秒）
            tool_count: 工具调用次数
            tools: 每个工具的详细信息列表 [{name, duration_ms, status}]
        """
        if not self.enabled:
            return

        self._write_event("trace_tool_summary", {
            "request_id": request_id,
            "total_duration_ms": total_duration_ms,
            "tool_count": tool_count,
            "tools": tools or [],
        }, agent=agent)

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
            "before_tokens": before_tokens,
            "after_tokens": after_tokens,
            "reduction_tokens": before_tokens - after_tokens,
            "reduction_pct": round((before_tokens - after_tokens) / before_tokens * 100, 1) if before_tokens > 0 else 0,
            "tier": tier,
            "summary": summary,
        }, agent=agent)


if __name__ == "__main__":
    # 简单的手动测试
    logger = TraceLogger(enabled=True, log_dir=".traces_test")
    logger.start_session("test-session", "test-model")
    logger.end_session(0)
    print("TraceLogger 基础测试通过")
