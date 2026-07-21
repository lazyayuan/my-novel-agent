"""Session persistence store — save and restore conversation history across restarts."""

import json
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_CST = timezone(timedelta(hours=8))


class SessionStore:
    """Manages .sessions/<YYYYMMDD>/<session_id>/ directories for conversation persistence."""

    DIR_NAME = ".sessions"

    def __init__(self, workdir: Path):
        self._root = workdir / self.DIR_NAME
        self._root.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _date_prefix(session_id: str) -> str:
        """Extract date prefix (YYYYMMDD) from session_id like '202606181815-00d6'."""
        sid = str(session_id or "").strip()
        if len(sid) >= 8 and sid[:8].isdigit():
            return sid[:8]
        return "_other"

    def _session_dir(self, session_id: str) -> Path:
        return self._root / self._date_prefix(session_id) / session_id

    def _legacy_session_dir(self, session_id: str) -> Path:
        """Old flat layout: .sessions/<session_id>/ (for backward compat)."""
        return self._root / session_id

    def _find_session_dir(self, session_id: str) -> Optional[Path]:
        """Find session directory in new layout first, then legacy layout."""
        sdir = self._session_dir(session_id)
        if (sdir / "meta.json").exists():
            return sdir
        legacy = self._legacy_session_dir(session_id)
        if (legacy / "meta.json").exists():
            return legacy
        return None

    def _meta_path(self, session_id: str) -> Path:
        existing = self._find_session_dir(session_id)
        if existing:
            return existing / "meta.json"
        # Default to new layout for new sessions
        return self._session_dir(session_id) / "meta.json"

    def _history_path(self, session_id: str) -> Path:
        existing = self._find_session_dir(session_id)
        if existing:
            return existing / "history.jsonl"
        return self._session_dir(session_id) / "history.jsonl"

    def create(self, session_id: str, name: str, model: str) -> Dict[str, Any]:
        """Create a new session directory with meta.json and empty history.jsonl."""
        sdir = self._session_dir(session_id)
        sdir.mkdir(parents=True, exist_ok=True)

        now = datetime.now(_CST).isoformat(timespec="seconds")
        meta = {
            "session_id": session_id,
            "name": name[:50] if name else "(空会话)",
            "created_at": now,
            "model": model,
            "history_turns": 0,
            "last_active_at": now,
        }
        self._meta_path(session_id).write_text(
            json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        # Create empty history file
        self._history_path(session_id).write_text("", encoding="utf-8")
        return meta

    def _normalize_content(self, content: Any) -> Any:
        """Convert Anthropic SDK ContentBlock objects to JSON-safe dicts.

        Ensures restored history is valid Anthropic API input after round-trip.
        """
        if content is None:
            return []
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            normalized = []
            for item in content:
                # Pydantic v2 model (Anthropic SDK types)
                if hasattr(item, "model_dump"):
                    normalized.append(item.model_dump())
                elif isinstance(item, dict):
                    normalized.append(item)
                elif hasattr(item, "type"):
                    # Pydantic v1 or duck-typed block
                    btype = getattr(item, "type", "")
                    if btype == "text":
                        normalized.append({"type": "text", "text": getattr(item, "text", "")})
                    elif btype == "tool_use":
                        normalized.append({
                            "type": "tool_use",
                            "id": getattr(item, "id", ""),
                            "name": getattr(item, "name", ""),
                            "input": getattr(item, "input", {}),
                        })
                    elif btype == "tool_result":
                        entry = {
                            "type": "tool_result",
                            "tool_use_id": getattr(item, "tool_use_id", ""),
                            "content": getattr(item, "content", ""),
                        }
                        if getattr(item, "is_error", None) is not None:
                            entry["is_error"] = item.is_error
                        normalized.append(entry)
                    else:
                        normalized.append({"type": btype})
                else:
                    normalized.append(item)
            return normalized
        return content

    def append_messages(self, session_id: str, messages: List[Dict[str, Any]]) -> None:
        """Append messages to session history and update meta."""
        hist_path = self._history_path(session_id)
        if not hist_path.exists():
            return
        with hist_path.open("a", encoding="utf-8") as f:
            for msg in messages:
                normalized = {
                    "role": msg.get("role", ""),
                    "content": self._normalize_content(msg.get("content")),
                }
                f.write(json.dumps(normalized, ensure_ascii=False) + "\n")
        self.update_meta(session_id, history_turns=self._count_lines(hist_path))

    def load(self, session_id: str) -> Tuple[List[Dict[str, Any]], Optional[Dict[str, Any]]]:
        """Load session history and meta. Returns ([], None) if not found."""
        meta_path = self._meta_path(session_id)
        hist_path = self._history_path(session_id)

        if not meta_path.exists():
            return [], None

        meta = json.loads(meta_path.read_text(encoding="utf-8"))

        history: List[Dict[str, Any]] = []
        if hist_path.exists():
            raw = hist_path.read_text(encoding="utf-8")
            for line in raw.splitlines():
                line = line.strip()
                if line:
                    try:
                        history.append(json.loads(line))
                    except json.JSONDecodeError:
                        pass

        return history, meta

    def list_sessions(self) -> List[Dict[str, Any]]:
        """List all sessions, newest first (by last_active_at)."""
        sessions: List[Dict[str, Any]] = []
        if not self._root.exists():
            return sessions
        for date_dir in sorted(self._root.iterdir(), reverse=True):
            if not date_dir.is_dir():
                continue
            for sdir in sorted(date_dir.iterdir(), reverse=True):
                if not sdir.is_dir():
                    continue
                meta_path = sdir / "meta.json"
                if not meta_path.exists():
                    continue
                try:
                    meta = json.loads(meta_path.read_text(encoding="utf-8"))
                    sessions.append(meta)
                except (json.JSONDecodeError, OSError):
                    continue
        sessions.sort(key=lambda m: m.get("last_active_at", ""), reverse=True)
        return sessions

    def update_meta(self, session_id: str, **fields: Any) -> None:
        """Update specific fields in session meta.json."""
        meta_path = self._meta_path(session_id)
        if not meta_path.exists():
            return
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        meta.update(fields)
        meta_path.write_text(
            json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def set_name(self, session_id: str, name: str) -> None:
        """Set session name (truncated to 50 chars)."""
        self.update_meta(session_id, name=name[:50] if name else "(空会话)")

    def cleanup_empty_sessions(self) -> List[str]:
        """Remove sessions with history_turns==0 and clean up empty date dirs.

        Returns list of removed session IDs.
        """
        removed: List[str] = []
        if not self._root.exists():
            return removed
        for date_dir in sorted(self._root.iterdir()):
            if not date_dir.is_dir():
                continue
            # Legacy flat layout: .sessions/<session_id>/meta.json directly
            if (date_dir / "meta.json").exists():
                if self._maybe_remove_empty_session(date_dir):
                    removed.append(date_dir.name)
                continue
            # New layout: .sessions/<YYYYMMDD>/<session_id>/meta.json
            for sdir in sorted(date_dir.iterdir()):
                if not sdir.is_dir():
                    continue
                if self._maybe_remove_empty_session(sdir):
                    removed.append(sdir.name)
            # Remove empty date directory
            try:
                next(date_dir.iterdir())
            except StopIteration:
                date_dir.rmdir()
        return removed

    def _maybe_remove_empty_session(self, sdir: Path) -> bool:
        """Remove session dir if history_turns==0. Returns True if removed."""
        meta_path = sdir / "meta.json"
        if not meta_path.exists():
            return False
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return False
        if meta.get("history_turns", 0) != 0:
            return False
        for f in sdir.iterdir():
            f.unlink(missing_ok=True)
        sdir.rmdir()
        return True

    @staticmethod
    def _count_lines(path: Path) -> int:
        """Count non-empty lines in a file."""
        if not path.exists():
            return 0
        raw = path.read_text(encoding="utf-8")
        return sum(1 for line in raw.splitlines() if line.strip())
