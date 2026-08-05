#!/usr/bin/env python3
"""Best-effort OpenViking embedded session-memory integration."""

from __future__ import annotations

import json
import os
from typing import Any
from typing import Optional


_FALSE_VALUES = {"0", "false", "off", "no"}
DEFAULT_TARGET_URIS = ["viking://user/memories", "viking://agent/memories"]
DEFAULT_SEARCH_LIMIT = 5
DEFAULT_MAX_RENDER_CHARS = 5000
DEFAULT_ENTRY_CHARS = 480


def _env_truthy(value: Optional[str], *, default: bool) -> bool:
    if value is None:
        return bool(default)
    return value.strip().lower() not in _FALSE_VALUES


def _clamp_int(value: Any, default: int, minimum: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return int(default)
    return max(int(minimum), parsed)


def _normalize_text(text: str) -> str:
    return " ".join(str(text or "").split())


def _value(obj: Any, key: str, default=None):
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def flatten_text_content(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if hasattr(value, "text"):
        return str(getattr(value, "text") or "")
    if isinstance(value, dict):
        if "text" in value and value.get("text") is not None:
            return str(value.get("text") or "")
        if "content" in value and value.get("content") is not None:
            return flatten_text_content(value.get("content"))
        return json.dumps(value, ensure_ascii=False, default=str)
    if isinstance(value, (list, tuple)):
        parts = [flatten_text_content(item) for item in value]
        return "\n".join(part for part in parts if part)
    return str(value)


class OpenVikingMemoryRuntime:
    """Optional embedded OpenViking adapter for session memory."""

    def __init__(
        self,
        *,
        path: str = "",
        enabled: bool = True,
        search_limit: int = DEFAULT_SEARCH_LIMIT,
        max_render_chars: int = DEFAULT_MAX_RENDER_CHARS,
        target_uris: Optional[list[str]] = None,
        client_factory=None,
    ):
        self.path = str(path or "").strip()
        self.enabled = bool(enabled)
        self.search_limit = _clamp_int(search_limit, DEFAULT_SEARCH_LIMIT, 1)
        self.max_render_chars = _clamp_int(max_render_chars, DEFAULT_MAX_RENDER_CHARS, 256)
        self.target_uris = [str(item).strip() for item in (target_uris or DEFAULT_TARGET_URIS) if str(item).strip()]
        self._client_factory = client_factory

        self._client = None
        self._client_initialized = False

        self.ready = False
        self.session_id = ""
        self.last_error = ""
        self.last_search = {}
        self.last_commit = {}
        self.last_task = {}

    @classmethod
    def from_env(cls, env=None) -> "OpenVikingMemoryRuntime":
        env_map = os.environ if env is None else env
        return cls(
            path=str(env_map.get("OPENVIKING_PATH", "") or ""),
            enabled=_env_truthy(env_map.get("OPENVIKING_ENABLED"), default=True),
            search_limit=_clamp_int(env_map.get("OPENVIKING_SEARCH_LIMIT"), DEFAULT_SEARCH_LIMIT, 1),
            max_render_chars=_clamp_int(
                env_map.get("OPENVIKING_RENDER_MAX_CHARS"),
                DEFAULT_MAX_RENDER_CHARS,
                256,
            ),
        )

    def is_configured(self) -> bool:
        return bool(self.path)

    def set_enabled(self, enabled: bool):
        self.enabled = bool(enabled)

    def status_snapshot(self) -> dict:
        return {
            "configured": self.is_configured(),
            "enabled": self.enabled,
            "ready": self.ready,
            "session_id": self.session_id,
            "path": self.path,
            "target_uris": list(self.target_uris),
            "last_error": self.last_error,
            "last_search": dict(self.last_search),
            "last_commit": dict(self.last_commit),
            "last_task": dict(self.last_task),
        }

    def render_status(self) -> str:
        state = self.status_snapshot()
        lines = [
            f"configured: {'yes' if state['configured'] else 'no'}",
            f"enabled: {'on' if state['enabled'] else 'off'}",
            f"ready: {'yes' if state['ready'] else 'no'}",
            f"session_id: {state['session_id'] or '(none)'}",
        ]
        if state["path"]:
            lines.append(f"path: {state['path']}")
        if state["last_search"]:
            lines.append(f"last_search: {json.dumps(state['last_search'], ensure_ascii=False, default=str)}")
        if state["last_commit"]:
            lines.append(f"last_commit: {json.dumps(state['last_commit'], ensure_ascii=False, default=str)}")
        if state["last_task"]:
            lines.append(f"last_task: {json.dumps(state['last_task'], ensure_ascii=False, default=str)}")
        if state["last_error"]:
            lines.append(f"last_error: {state['last_error']}")
        return "\n".join(lines)

    def start_session(self, session_id: str) -> dict:
        self.session_id = str(session_id or "").strip()
        self.last_search = {}
        self.last_commit = {}
        self.last_task = {}
        if not self.is_configured():
            self.ready = False
            self.last_error = ""
            return {"ok": False, "skipped": "not_configured"}
        try:
            client = self._ensure_client()
            result = client.get_session(self.session_id, auto_create=True)
        except Exception as exc:
            self.ready = False
            self.last_error = str(exc)
            return {"ok": False, "error": str(exc)}
        self.ready = True
        self.last_error = ""
        return {"ok": True, "result": dict(result or {})}

    def prepare_turn(self, query: str, agent: str = "lead") -> dict:
        return self.search(query)

    def search(self, query: str) -> dict:
        if not self.enabled:
            return {"ok": False, "skipped": "disabled"}
        if not self.ready or not self.session_id:
            return {"ok": False, "skipped": "not_ready"}
        try:
            client = self._ensure_client()
            result = client.search(
                query=str(query or ""),
                target_uri=list(self.target_uris),
                session_id=self.session_id,
                limit=self.search_limit,
            )
        except Exception as exc:
            self.last_error = str(exc)
            return {"ok": False, "error": str(exc)}
        memory_block, used_contexts = self._render_memory_block(result)
        memories = list(_value(result, "memories", []) or [])
        self.last_error = ""
        self.last_search = {
            "query": str(query or ""),
            "memory_count": len(memories),
            "injected_count": len(used_contexts),
        }
        return {
            "ok": True,
            "result": result,
            "memory_block": memory_block,
            "used_contexts": used_contexts,
        }

    def record_used(self, contexts: list[str]) -> dict:
        if not self.enabled:
            return {"ok": False, "skipped": "disabled"}
        if not self.ready or not self.session_id:
            return {"ok": False, "skipped": "not_ready"}
        used_contexts = [str(item).strip() for item in (contexts or []) if str(item).strip()]
        if not used_contexts:
            return {"ok": False, "skipped": "empty_contexts"}
        try:
            client = self._ensure_client()
            session = client.session(self.session_id)
            if not hasattr(session, "used"):
                return {"ok": False, "skipped": "unsupported"}
            session.used(contexts=used_contexts)
        except Exception as exc:
            self.last_error = str(exc)
            return {"ok": False, "error": str(exc)}
        self.last_error = ""
        return {"ok": True, "contexts": used_contexts}

    def sync_message(self, role: str, content: Any) -> dict:
        if not self.enabled:
            return {"ok": False, "skipped": "disabled"}
        if not self.ready or not self.session_id:
            return {"ok": False, "skipped": "not_ready"}
        text = flatten_text_content(content).strip()
        if not text:
            return {"ok": False, "skipped": "empty_content"}
        try:
            client = self._ensure_client()
            result = client.add_message(self.session_id, str(role or ""), content=text)
        except Exception as exc:
            self.last_error = str(exc)
            return {"ok": False, "error": str(exc)}
        self.last_error = ""
        return {"ok": True, "result": dict(result or {}), "chars": len(text)}

    def on_round_end(self, *, messages: Optional[list] = None, system: str = "",
                     tools: Optional[list] = None, agent: str = "lead") -> dict:
        # OpenViking 靠 sync_message 积累会话，无游标增量提取
        return {"ok": False, "skipped": "noop"}

    def reset_cursor(self, messages: Optional[list], agent: str = "lead") -> None:
        pass

    def note_compaction(self, agent: str = "lead") -> None:
        pass

    def commit(self, *, allow_disabled: bool = True,
               messages: Optional[list] = None, system: str = "",
               tools: Optional[list] = None, agent: str = "lead") -> dict:
        # messages/system/tools 仅 FileMemoryRuntime 使用；OpenViking 靠 sync_message 积累
        if not allow_disabled and not self.enabled:
            return {"ok": False, "skipped": "disabled"}
        if not self.ready or not self.session_id:
            return {"ok": False, "skipped": "not_ready"}
        try:
            client = self._ensure_client()
            result = client.commit_session(self.session_id)
        except Exception as exc:
            self.last_error = str(exc)
            return {"ok": False, "error": str(exc)}
        self.last_error = ""
        self.last_commit = dict(result or {})
        return {"ok": True, "result": dict(result or {})}

    def refresh_commit_status(self) -> dict:
        task_id = str((self.last_commit or {}).get("task_id") or "").strip()
        if not task_id:
            return {"ok": False, "skipped": "no_task"}
        try:
            client = self._ensure_client()
            result = client.get_task(task_id)
        except Exception as exc:
            self.last_error = str(exc)
            return {"ok": False, "error": str(exc)}
        if not result:
            return {"ok": False, "skipped": "task_not_found"}
        self.last_error = ""
        self.last_task = dict(result or {})
        return {"ok": True, "result": dict(result or {})}

    def _ensure_client(self):
        if self._client is None:
            self._client = self._build_client()
        if not self._client_initialized:
            self._client.initialize()
            self._client_initialized = True
        return self._client

    def _build_client(self):
        if callable(self._client_factory):
            return self._client_factory(self.path)
        try:
            import openviking as ov
        except ModuleNotFoundError as exc:
            raise RuntimeError(
                "openviking package is not installed in the current Python environment"
            ) from exc
        return ov.OpenViking(path=self.path)

    def _render_memory_block(self, result: Any) -> tuple[str, list[str]]:
        memories = list(_value(result, "memories", []) or [])
        if not memories:
            return "", []
        lines = [
            "<openviking_memory>",
            "来源：OpenViking 长期记忆。以下内容是召回线索，不是小说事实权威。",
            "",
        ]
        used_contexts = []
        total_chars = sum(len(line) for line in lines)
        index = 0
        for item in memories:
            uri = str(_value(item, "uri", "") or "").strip()
            if not uri:
                continue
            content = str(
                _value(item, "overview")
                or _value(item, "abstract")
                or _value(item, "match_reason")
                or ""
            ).strip()
            content = _normalize_text(content)
            if not content:
                continue
            index += 1
            content_preview = content[:DEFAULT_ENTRY_CHARS]
            entry_lines = [
                f"{index}. uri={uri}",
                f"   type={_value(item, 'context_type', 'memory') or 'memory'}",
                f"   score={_value(item, 'score', None)}",
                f"   content={content_preview}",
                "",
            ]
            entry_chars = sum(len(line) for line in entry_lines)
            if total_chars + entry_chars > self.max_render_chars and used_contexts:
                break
            lines.extend(entry_lines)
            total_chars += entry_chars
            used_contexts.append(uri)
        if not used_contexts:
            return "", []
        lines.append("</openviking_memory>")
        return "\n".join(lines), used_contexts
