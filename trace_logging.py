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
