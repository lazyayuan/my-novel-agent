"""Session persistence store — save and restore conversation history across restarts."""

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


class SessionStore:
    """Manages .sessions/<session_id>/ directories for conversation persistence."""

    DIR_NAME = ".sessions"

    def __init__(self, workdir: Path):
        self._root = workdir / self.DIR_NAME
        self._root.mkdir(parents=True, exist_ok=True)

    def _session_dir(self, session_id: str) -> Path:
        return self._root / session_id

    def _meta_path(self, session_id: str) -> Path:
        return self._session_dir(session_id) / "meta.json"

    def _history_path(self, session_id: str) -> Path:
        return self._session_dir(session_id) / "history.jsonl"

    def create(self, session_id: str, name: str, model: str) -> Dict[str, Any]:
        """Create a new session directory with meta.json and empty history.jsonl."""
        sdir = self._session_dir(session_id)
        sdir.mkdir(parents=True, exist_ok=True)

        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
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

    def append_messages(self, session_id: str, messages: List[Dict[str, Any]]) -> None:
        """Append messages to session history and update meta."""
        hist_path = self._history_path(session_id)
        if not hist_path.exists():
            return
        with hist_path.open("a", encoding="utf-8") as f:
            for msg in messages:
                f.write(json.dumps(msg, ensure_ascii=False, default=str) + "\n")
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
        for sdir in sorted(self._root.iterdir(), reverse=True):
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

    @staticmethod
    def _count_lines(path: Path) -> int:
        """Count non-empty lines in a file."""
        if not path.exists():
            return 0
        raw = path.read_text(encoding="utf-8")
        return sum(1 for line in raw.splitlines() if line.strip())
