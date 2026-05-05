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


class RuntimeLogger:
    """Write sanitized event logs without breaking runtime behavior."""

    def __init__(
        self,
        workdir: Path,
        *,
        enabled: bool = True,
        max_chars: int = DEFAULT_MAX_CHARS,
        now_fn=None,
    ):
        self.workdir = Path(workdir)
        self.enabled = bool(enabled)
        self.max_chars = max(32, int(max_chars))
        self._now_fn = now_fn or time.time
        self._lock = threading.Lock()
        self._seq = 0
        self._warned = False
        self.session_id = f"{int(self._now_fn())}-{os.getpid()}-{uuid.uuid4().hex[:8]}"
        self.log_path: Optional[Path] = None

        if not self.enabled:
            return

        logs_dir = self.workdir / ".logs"
        try:
            logs_dir.mkdir(parents=True, exist_ok=True)
            self.log_path = logs_dir / f"session_{int(self._now_fn())}_{os.getpid()}.jsonl"
        except Exception as exc:  # pragma: no cover - defensive path
            self.enabled = False
            self._warn_once(f"Runtime logging disabled: {exc}")

    @classmethod
    def from_env(cls, workdir: Path) -> "RuntimeLogger":
        enabled = _env_logging_enabled(os.getenv("NOVEL_AGENT_LOG"))
        max_chars = _env_max_chars(os.getenv("NOVEL_AGENT_LOG_MAX_CHARS"))
        return cls(workdir, enabled=enabled, max_chars=max_chars)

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
                    handle.write(json.dumps(payload, ensure_ascii=False) + "\n")
        except Exception as exc:  # pragma: no cover - defensive path
            self._warn_once(f"Runtime logging write failed: {exc}")

    def sanitize(self, value: Any, key_hint: str = "") -> Any:
        hint = str(key_hint).lower()
        if hint and any(item in hint for item in _SENSITIVE_HINTS):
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
