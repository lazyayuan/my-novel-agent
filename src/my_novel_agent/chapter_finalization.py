from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from my_novel_agent.character_cards import update_character_cards
from my_novel_agent.character_cards import validate_character_card_updates
from my_novel_agent.novel_graph import NovelGraphStore
from my_novel_agent.novel_ledgers import parse_chapter_id
from my_novel_agent.novel_ledgers import update_ledgers
from my_novel_agent.novel_ledgers import validate_ledger_updates


FINALIZATION_SCHEMA_VERSION = 2
FINALIZATION_PLAN_FILENAME = "finalization.json"
DOMAIN_FILENAMES: Dict[str, str] = {
    "ledger": "ledger_actions.json",
    "cards": "card_actions.json",
    "graph": "graph_actions.json",
}


class ChapterFinalizationError(RuntimeError):
    """Raised when a chapter finalization command cannot be completed."""


class ChapterFinalizationManager:
    """Manage chapter finalization with fixed-path action files.

    All action files live directly under ``planning/finalizations/``:
      - ``finalization.json`` — last completed chapter identity
      - ``ledger_actions.json`` — current chapter ledger ops
      - ``card_actions.json`` — current chapter card ops
      - ``graph_actions.json`` — current chapter graph ops
    """

    def __init__(
        self,
        workdir: Path,
        ledger_root: Path,
        finalization_dir: Optional[Path] = None,
        project_id: Optional[str] = None,
    ):
        self.workdir = Path(workdir).resolve()
        self.ledger_root = Path(ledger_root)
        self.finalization_dir = (
            Path(finalization_dir) if finalization_dir else self.workdir / "planning" / "finalizations"
        )
        self.project_id = project_id or os.getenv("NEO4J_PROJECT_ID", "my-novel-agent")

    # ------------------------------------------------------------------
    # Plan (finalization.json)
    # ------------------------------------------------------------------

    def load_plan(self) -> Optional[Dict[str, Any]]:
        """Read finalization.json. Returns None if missing."""
        path = self.finalization_dir / FINALIZATION_PLAN_FILENAME
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else None
        except (json.JSONDecodeError, OSError):
            return None

    def save_plan(self, chapter_id: str, chapter_path: str, chapter_hash: str) -> None:
        """Write finalization.json with chapter identity."""
        self.finalization_dir.mkdir(parents=True, exist_ok=True)
        plan: Dict[str, Any] = {
            "schema_version": FINALIZATION_SCHEMA_VERSION,
            "chapter_id": chapter_id,
            "chapter_path": chapter_path,
            "chapter_hash": chapter_hash,
        }
        (self.finalization_dir / FINALIZATION_PLAN_FILENAME).write_text(
            json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def update_chapter_id(self, chapter_id: str) -> None:
        """Update chapter_id in finalization.json (new chapter start)."""
        plan = self.load_plan()
        if plan is None:
            plan = {"schema_version": FINALIZATION_SCHEMA_VERSION}
        plan["chapter_id"] = chapter_id
        self.finalization_dir.mkdir(parents=True, exist_ok=True)
        (self.finalization_dir / FINALIZATION_PLAN_FILENAME).write_text(
            json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    # ------------------------------------------------------------------
    # Query helpers
    # ------------------------------------------------------------------

    def has_pending_actions(self) -> bool:
        """True if any action file has a non-empty actions array."""
        for domain in DOMAIN_FILENAMES:
            actions = self._load_actions(domain)
            if actions:
                return True
        return False

    def pending_summary(self) -> Dict[str, int]:
        """Return {domain: count} for non-empty action files."""
        summary: Dict[str, int] = {}
        for domain in DOMAIN_FILENAMES:
            count = len(self._load_actions(domain))
            if count > 0:
                summary[domain] = count
        return summary

    # ------------------------------------------------------------------
    # Apply
    # ------------------------------------------------------------------

    def apply_op(
        self,
        domain: str,
        op_index: int,
        ledger_apply: Optional[Callable[..., Dict[str, Any]]] = None,
        card_apply: Optional[Callable[..., Dict[str, Any]]] = None,
        graph_apply: Optional[Callable[..., Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """Apply a single op by index. On success, remove it from the action file."""
        self._validate_domain(domain)
        actions = self._load_actions(domain)
        if op_index < 0 or op_index >= len(actions):
            return {"ok": False, "errors": [f"op_index {op_index} out of range (0..{len(actions) - 1})"]}
        result = self._apply_single(domain, [actions[op_index]], ledger_apply, card_apply, graph_apply)
        if result.get("ok"):
            actions.pop(op_index)
            self._save_actions(domain, actions)
        return result

    def apply_all(
        self,
        domain: str,
        ledger_apply: Optional[Callable[..., Dict[str, Any]]] = None,
        card_apply: Optional[Callable[..., Dict[str, Any]]] = None,
        graph_apply: Optional[Callable[..., Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """Apply all ops in a domain. Removes successful ones, keeps failures."""
        self._validate_domain(domain)
        actions = self._load_actions(domain)
        if not actions:
            return {"ok": True, "applied": [], "errors": []}

        applied_indices: List[int] = []
        all_errors: List[str] = []
        all_applied: List[str] = []

        # Apply in reverse order so indices stay valid during removal
        for idx in range(len(actions) - 1, -1, -1):
            result = self._apply_single(domain, [actions[idx]], ledger_apply, card_apply, graph_apply)
            if result.get("ok"):
                applied_indices.append(idx)
                all_applied.extend(result.get("applied", []))
            else:
                all_errors.extend(result.get("errors", []))

        # Remove successful ops (highest index first keeps lower indices valid)
        for idx in sorted(applied_indices, reverse=True):
            actions.pop(idx)

        self._save_actions(domain, actions)
        return {"ok": len(all_errors) == 0, "applied": all_applied, "errors": all_errors}

    def clear_all(self) -> None:
        """Clear all action files (write empty actions arrays)."""
        for domain in DOMAIN_FILENAMES:
            self._save_actions(domain, [])

    # ------------------------------------------------------------------
    # Validation
    # ------------------------------------------------------------------

    def validate_actions(
        self,
        chapter_id: str,
        ledger_actions: List[Dict[str, Any]],
        graph_actions: List[Dict[str, Any]],
        card_actions: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """Validate actions using existing validators from each domain module."""
        card_actions = card_actions or []
        graph_store = NovelGraphStore(driver=None, project_id=self.project_id)
        return {
            "ledger": validate_ledger_updates(self.ledger_root, chapter_id, ledger_actions),
            "cards": validate_character_card_updates(self.workdir, chapter_id, card_actions),
            "graph": graph_store.validate_graph_actions(graph_actions),
        }

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _validate_domain(self, domain: str) -> None:
        if domain not in DOMAIN_FILENAMES:
            raise ChapterFinalizationError(
                f"Unknown domain '{domain}'. Expected one of: {', '.join(DOMAIN_FILENAMES)}"
            )

    def _action_path(self, domain: str) -> Path:
        return self.finalization_dir / DOMAIN_FILENAMES[domain]

    def _validate_actions_payload(self, domain: str, path: Path, payload: Any) -> tuple:
        """Validate action file payload, return (actions, errors).

        Returns:
            (actions_list, error_messages): actions_list is valid actions,
            error_messages is a list of diagnostic strings (empty if valid).
        """
        errors: List[str] = []

        # Case 1: bare list format
        if isinstance(payload, list):
            valid_actions = []
            for i, item in enumerate(payload):
                if not isinstance(item, dict):
                    errors.append(f"actions[{i}] 不是对象（类型: {type(item).__name__}）")
                    continue
                if "op" not in item:
                    errors.append(f"actions[{i}] 缺少必需字段 'op'，当前字段: {list(item.keys())}")
                    continue
                valid_actions.append(item)
            return valid_actions, errors

        # Case 2: dict with "actions" key
        if isinstance(payload, dict):
            # Check required top-level fields
            if "domain" in payload and payload["domain"] != domain:
                errors.append(f"文件中 domain='{payload['domain']}' 与期望的 '{domain}' 不匹配")

            actions = payload.get("actions")
            if actions is None:
                errors.append(f"缺少 'actions' 字段，当前顶层字段: {list(payload.keys())}")
                return [], errors
            if not isinstance(actions, list):
                errors.append(f"'actions' 字段类型错误：期望 list，实际 {type(actions).__name__}")
                return [], errors

            valid_actions = []
            for i, item in enumerate(actions):
                if not isinstance(item, dict):
                    errors.append(f"actions[{i}] 不是对象（类型: {type(item).__name__}）")
                    continue
                if "op" not in item:
                    errors.append(f"actions[{i}] 缺少必需字段 'op'，当前字段: {list(item.keys())}")
                    continue
                valid_actions.append(item)
            return valid_actions, errors

        # Case 3: neither list nor dict
        errors.append(f"JSON 根类型错误：期望 list 或 dict，实际 {type(payload).__name__}")
        return [], errors

    def _load_actions(self, domain: str) -> List[Dict[str, Any]]:
        """Read an action file. Handles both dict-with-actions-key and bare-list formats."""
        actions, _ = self.load_actions_with_diagnostics(domain)
        return actions

    def load_actions_with_diagnostics(self, domain: str) -> tuple:
        """Read an action file with detailed validation diagnostics.

        Returns:
            (actions, errors): actions is the list of valid action dicts,
            errors is a list of diagnostic strings describing format issues.
        """
        path = self._action_path(domain)
        if not path.exists():
            return [], [f"文件不存在: {path}"]

        try:
            raw_text = path.read_text(encoding="utf-8")
        except OSError as exc:
            return [], [f"读取文件失败: {exc}"]

        if not raw_text.strip():
            return [], [f"文件为空: {path}"]

        try:
            payload = json.loads(raw_text)
        except json.JSONDecodeError as exc:
            return [], [f"JSON 解析失败（第 {exc.lineno} 行第 {exc.colno} 列）: {exc.msg}", f"文件路径: {path}"]

        actions, validation_errors = self._validate_actions_payload(domain, path, payload)
        if validation_errors:
            validation_errors.insert(0, f"文件格式校验失败: {path.name}")
        return actions, validation_errors

    def _save_actions(self, domain: str, actions: List[Dict[str, Any]]) -> None:
        """Write action file. Preserves chapter_id from existing file if present."""
        self.finalization_dir.mkdir(parents=True, exist_ok=True)
        # Preserve chapter_id from existing file
        chapter_id: Optional[str] = None
        path = self._action_path(domain)
        if path.exists():
            try:
                existing = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(existing, dict):
                    chapter_id = existing.get("chapter_id")
            except (json.JSONDecodeError, OSError):
                pass
        payload: Dict[str, Any] = {
            "schema_version": 1,
            "domain": domain,
            "actions": actions,
        }
        if chapter_id:
            payload["chapter_id"] = chapter_id
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    def _apply_single(
        self,
        domain: str,
        ops: List[Dict[str, Any]],
        ledger_apply: Optional[Callable[..., Dict[str, Any]]],
        card_apply: Optional[Callable[..., Dict[str, Any]]],
        graph_apply: Optional[Callable[..., Dict[str, Any]]],
    ) -> Dict[str, Any]:
        """Dispatch to the appropriate apply callback, with sensible defaults."""
        plan = self.load_plan()
        chapter_id = plan.get("chapter_id", "CH-000") if plan else "CH-000"

        try:
            if domain == "ledger":
                callback = ledger_apply or (lambda _cid, _ops: update_ledgers(self.ledger_root, _cid, _ops))
                return callback(chapter_id, ops)
            elif domain == "cards":
                callback = card_apply or (lambda _cid, _ops: update_character_cards(self.workdir, _cid, _ops))
                return callback(chapter_id, ops)
            elif domain == "graph":
                if graph_apply:
                    return graph_apply(ops)
                store = NovelGraphStore.from_env()
                try:
                    return store.update_graph(ops)
                finally:
                    store.close()
            else:
                return {"ok": False, "applied": [], "errors": [f"Unknown domain: {domain}"]}
        except Exception as exc:
            return {"ok": False, "applied": [], "errors": [str(exc)]}

    def _safe_workspace_path(self, path: str | Path) -> Path:
        raw = Path(path)
        resolved = raw.resolve() if raw.is_absolute() else (self.workdir / raw).resolve()
        try:
            resolved.relative_to(self.workdir)
        except ValueError as exc:
            raise ChapterFinalizationError(f"Path escapes workspace: {path}") from exc
        return resolved

    def _hash_text(self, text: str) -> str:
        return hashlib.sha256(text.encode("utf-8")).hexdigest()
