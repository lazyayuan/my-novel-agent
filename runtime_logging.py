#!/usr/bin/env python3
"""Best-effort runtime JSONL logging for REPL observability."""

import json
import os
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from typing import Optional

DEFAULT_MAX_CHARS = 20000
_FALSE_VALUES = {"0", "false", "off", "no"}
_SENSITIVE_HINTS = (
    "token",
    "password",
    "secret",
    "api_key",
    "auth",
    "authorization",
    "credential",
)


def _env_logging_enabled(value: Optional[str]) -> bool:
    if value is None:
        return True
    return value.strip().lower() not in _FALSE_VALUES


def _env_max_chars(value: Optional[str]) -> int:
    if value is None:
        return DEFAULT_MAX_CHARS
    try:
        parsed = int(value.strip())
    except (TypeError, ValueError):
        return DEFAULT_MAX_CHARS
    return max(32, parsed)


def _local_dt_from_epoch(now_epoch: float) -> datetime:
    return datetime.fromtimestamp(now_epoch, tz=timezone.utc).astimezone()


def build_session_id(now_epoch: float, suffix: Optional[str] = None) -> str:
    local_dt = _local_dt_from_epoch(now_epoch)
    tail = str(suffix or uuid.uuid4().hex[:4]).strip().lower()[:4] or uuid.uuid4().hex[:4]
    return f"{local_dt.strftime('%Y%m%d%H%M')}-{tail}"


def session_log_relative_path(session_id: str) -> Path:
    session_text = str(session_id or "").strip()
    if not session_text:
        raise ValueError("session_id is required")
    return Path(".logs") / session_text[:8] / f"session_{session_text}.jsonl"


def session_log_path(workdir: Path, session_id: str) -> Path:
    return Path(workdir) / session_log_relative_path(session_id)


def current_session_pointer_path(workdir: Path) -> Path:
    return Path(workdir) / ".logs" / "current.json"


def list_session_logs(workdir: Path) -> list[dict]:
    root = Path(workdir) / ".logs"
    current = load_current_session_pointer(workdir) or {}
    current_id = str(current.get("session_id") or "").strip()
    items = []
    for log_path in sorted(root.glob("*/session_*.jsonl"), reverse=True):
        name = log_path.stem
        if not name.startswith("session_"):
            continue
        session_id = name[len("session_") :]
        items.append(
            {
                "session_id": session_id,
                "log_path": log_path,
                "relative_log_path": session_log_relative_path(session_id),
                "is_current": session_id == current_id,
            }
        )
    return items


def load_current_session_pointer(workdir: Path) -> Optional[dict]:
    path = current_session_pointer_path(workdir)
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def render_session_view(workdir: Path, session_id: str, *, max_preview_chars: int = 180) -> str:
    log_path = session_log_path(workdir, session_id)
    if not log_path.exists():
        raise FileNotFoundError(f"Session log not found: {log_path}")

    def preview(value: Any) -> str:
        if isinstance(value, dict):
            if "query" in value:
                text = str(value.get("query") or "")
            elif "command" in value:
                text = str(value.get("command") or "")
            elif "tool_name" in value:
                text = f"{value.get('tool_name')} status={value.get('status', '')}".strip()
            elif "message" in value:
                text = str(value.get("message") or "")
            elif "content" in value:
                text = str(value.get("content") or "")
            else:
                text = json.dumps(value, ensure_ascii=False, default=str)
        elif value is None:
            text = ""
        else:
            text = str(value)
        clean = " ".join(text.split())
        if len(clean) <= max_preview_chars:
            return clean
        overflow = len(clean) - max_preview_chars
        return clean[:max_preview_chars] + f"... [truncated {overflow} chars; total={len(clean)}]"

    lines = [
        f"session={session_id}",
        f"log={session_log_relative_path(session_id)}",
    ]
    raw_text = log_path.read_text(encoding="utf-8")
    # 按空行分割多行 JSON 块
    json_blocks = []
    current_block = []
    for raw_line in raw_text.splitlines():
        if not raw_line.strip() and current_block:
            json_blocks.append("\n".join(current_block))
            current_block = []
        elif raw_line.strip():
            current_block.append(raw_line)
    if current_block:
        json_blocks.append("\n".join(current_block))

    for raw_block in json_blocks:
        try:
            payload = json.loads(raw_block)
        except Exception:
            lines.append(f"[invalid-json] {raw_block[:max_preview_chars]}")
            continue
        seq = payload.get("seq", "?")
        ts = str(payload.get("ts") or "")
        event = str(payload.get("event") or "")
        component = str(payload.get("component") or "")
        detail = preview(payload.get("data"))
        lines.append(f"[{seq}] {ts} {event} [{component}] {detail}".rstrip())
    return "\n".join(lines)


class RuntimeLogger:
    """Write sanitized event logs without breaking runtime behavior."""

    def __init__(
        self,
        workdir: Path,
        *,
        enabled: bool = True,
        max_chars: int = DEFAULT_MAX_CHARS,
        now_fn=None,
        session_id: Optional[str] = None,
    ):
        self.workdir = Path(workdir)
        self.enabled = bool(enabled)
        self.max_chars = max(32, int(max_chars))
        self._now_fn = now_fn or time.time
        self._lock = threading.Lock()
        self._seq = 0
        self._warned = False
        now_epoch = float(self._now_fn())
        self.created_at = _local_dt_from_epoch(now_epoch).isoformat(timespec="seconds")
        self.session_id = str(session_id or build_session_id(now_epoch))
        self.log_path: Optional[Path] = None
        self.current_path: Optional[Path] = None

        try:
            logs_dir = self.workdir / ".logs"
            logs_dir.mkdir(parents=True, exist_ok=True)
            self.log_path = session_log_path(self.workdir, self.session_id)
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            self.current_path = current_session_pointer_path(self.workdir)
            pointer_payload = {
                "version": 1,
                "session_id": self.session_id,
                "log_file": str(session_log_relative_path(self.session_id)),
                "openviking_session_id": self.session_id,
                "created_at": self.created_at,
            }
            self.current_path.write_text(
                json.dumps(pointer_payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception as exc:  # pragma: no cover - defensive path
            self.enabled = False
            self._warn_once(f"Runtime logging disabled: {exc}")

    @classmethod
    def from_env(cls, workdir: Path, *, session_id: Optional[str] = None) -> "RuntimeLogger":
        enabled = _env_logging_enabled(os.getenv("NOVEL_AGENT_LOG"))
        max_chars = _env_max_chars(os.getenv("NOVEL_AGENT_LOG_MAX_CHARS"))
        return cls(workdir, enabled=enabled, max_chars=max_chars, session_id=session_id)

    def log(self, event: str, component: str, data: Any = None):
        if not self.enabled or not self.log_path:
            return
        try:
            with self._lock:
                self._seq += 1
                seq = self._seq
                now_epoch = self._now_fn()
                payload = {
                    "ts": datetime.fromtimestamp(now_epoch, tz=timezone.utc).isoformat().replace("+00:00", "Z"),
                    "epoch_ms": int(now_epoch * 1000),
                    "session_id": self.session_id,
                    "seq": seq,
                    "event": str(event),
                    "component": str(component),
                    "data": self.sanitize(data),
                }
                with self.log_path.open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n\n")
        except Exception as exc:  # pragma: no cover - defensive path
            self._warn_once(f"Runtime logging write failed: {exc}")

    # 这些 key 包含 "token" 但只是整数计数，不是敏感信息
    _TOKEN_COUNT_WHITELIST = {
        "input_tokens",
        "output_tokens",
        "cache_creation_input_tokens",
        "cache_read_input_tokens",
    }

    def sanitize(self, value: Any, key_hint: str = "") -> Any:
        hint = str(key_hint).lower()
        if hint and any(item in hint for item in _SENSITIVE_HINTS):
            if hint not in self._TOKEN_COUNT_WHITELIST:
                return "[REDACTED]"

        if value is None or isinstance(value, (bool, int, float)):
            return value

        if isinstance(value, str):
            if len(value) <= self.max_chars:
                return value
            overflow = len(value) - self.max_chars
            return value[: self.max_chars] + f"... [truncated {overflow} chars; total={len(value)}]"

        if isinstance(value, dict):
            cleaned = {}
            for key, inner_value in value.items():
                key_text = str(key)
                cleaned[key_text] = self.sanitize(inner_value, key_text)
            return cleaned

        if isinstance(value, (list, tuple, set)):
            return [self.sanitize(item, key_hint) for item in value]

        if hasattr(value, "__dict__"):
            return self.sanitize(vars(value), key_hint)

        return str(value)

    def _warn_once(self, message: str):
        if self._warned:
            return
        self._warned = True
        try:
            print(message, file=sys.stderr)
        except Exception:
            pass
