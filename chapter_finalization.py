from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from character_cards import update_character_cards
from character_cards import validate_character_card_updates
from novel_graph import NovelGraphStore
from novel_ledgers import get_ledger_brief
from novel_ledgers import parse_chapter_id
from novel_ledgers import update_ledgers
from novel_ledgers import validate_ledger_updates


FINALIZATION_SCHEMA_VERSION = 1
LEGACY_BASELINE_CHAPTERS = {"CH-001"}
NEXT_CHAPTER_PATTERNS = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"下一章",
        r"下章",
        r"next\s+chapter",
        r"\bchapter\s+\d+\b",
        r"\bch-\d{3}\b",
        r"第[0-9一二三四五六七八九十百]+章",
        r"继续写",
        r"续写",
        r"规划.*章",
        r"计划.*章",
        r"生成.*章",
        r"写.*章",
    )
)


Finalizer = Callable[[Dict[str, Any]], Dict[str, Any] | str]
GraphContextProvider = Callable[[str], str]
LedgerApply = Callable[[str, List[Dict[str, Any]]], Dict[str, Any]]
CardApply = Callable[[str, List[Dict[str, Any]]], Dict[str, Any]]
GraphApply = Callable[[List[Dict[str, Any]]], Dict[str, Any]]


class ChapterFinalizationError(RuntimeError):
    """Raised when a chapter finalization command cannot be completed."""


class ChapterFinalizationManager:
    """Manage explicit chapter finalization drafts, review, apply, and retry."""

    def __init__(
        self,
        workdir: Path,
        ledger_root: Path,
        finalization_dir: Optional[Path] = None,
        project_id: Optional[str] = None,
    ):
        self.workdir = Path(workdir).resolve()
        self.ledger_root = Path(ledger_root)
        self.finalization_dir = Path(finalization_dir) if finalization_dir else self.workdir / "planning" / "finalizations"
        self.project_id = project_id or os.getenv("NEO4J_PROJECT_ID", "my-novel-agent")

    def draft_chapter(
        self,
        chapter_id: str,
        chapter_path: str,
        finalizer: Finalizer,
        graph_context_provider: Optional[GraphContextProvider] = None,
    ) -> Dict[str, Any]:
        chapter_id = self._normalize_chapter_id(chapter_id)
        path = self._safe_workspace_path(chapter_path)
        if not path.exists():
            raise ChapterFinalizationError(f"Chapter file does not exist: {chapter_path}")
        derived_id = self._chapter_id_from_path(path)
        if derived_id and derived_id != chapter_id:
            raise ChapterFinalizationError(f"Chapter path looks like {derived_id}, not {chapter_id}")

        chapter_text = path.read_text(encoding="utf-8")
        chapter_hash = self._hash_text(chapter_text)
        warnings: List[str] = []
        try:
            ledger_brief = get_ledger_brief(self.ledger_root, chapter_id)
        except Exception as exc:
            ledger_brief = ""
            warnings.append(f"Ledger brief unavailable: {exc}")

        graph_context = ""
        if graph_context_provider:
            try:
                graph_context = graph_context_provider(chapter_id)
            except Exception as exc:
                warnings.append(f"Graph context unavailable: {exc}")

        finalizer_input = {
            "chapter_id": chapter_id,
            "chapter_path": self._relative_path(path),
            "chapter_hash": chapter_hash,
            "chapter_text": chapter_text,
            "ledger_brief": ledger_brief,
            "graph_context": graph_context,
        }
        generated = self._parse_finalizer_output(finalizer(finalizer_input))
        ledger_actions = self._ensure_action_list(generated.get("ledger_actions"), "ledger_actions")
        card_actions = self._ensure_action_list(generated.get("card_actions"), "card_actions")
        graph_actions = self._ensure_action_list(generated.get("graph_actions"), "graph_actions")
        warnings.extend(str(item) for item in generated.get("warnings") or [])
        validation = self.validate_actions(chapter_id, ledger_actions, graph_actions, card_actions)
        status = (
            "draft"
            if validation["ledger"]["ok"] and validation["graph"]["ok"] and validation["cards"]["ok"]
            else "draft_invalid"
        )

        plan = {
            "schema_version": FINALIZATION_SCHEMA_VERSION,
            "chapter_id": chapter_id,
            "chapter_path": self._relative_path(path),
            "chapter_hash": chapter_hash,
            "summary": str(generated.get("summary") or ""),
            "ledger_actions": ledger_actions,
            "card_actions": card_actions,
            "graph_actions": graph_actions,
            "warnings": warnings,
            "validation": validation,
            "ledger_status": "draft",
            "card_status": "draft",
            "graph_status": "draft",
            "status": status,
            "created_at": self._now(),
            "updated_at": self._now(),
        }
        self._write_plan(plan)
        return plan

    def apply_chapter(
        self,
        chapter_id: str,
        ledger_apply: Optional[LedgerApply] = None,
        card_apply: Optional[CardApply] = None,
        graph_apply: Optional[GraphApply] = None,
    ) -> Dict[str, Any]:
        plan = self._load_plan(self._normalize_chapter_id(chapter_id))
        if plan.get("status") == "skipped":
            return {"ok": True, "plan": plan, "message": f"{plan['chapter_id']} is skipped."}

        stale = self._stale_reason(plan)
        if stale:
            plan["status"] = "stale"
            plan["updated_at"] = self._now()
            plan.setdefault("errors", []).append(stale)
            self._write_plan(plan)
            return {"ok": False, "plan": plan, "errors": [stale]}

        ledger_actions = self._ensure_action_list(plan.get("ledger_actions"), "ledger_actions")
        card_actions = self._ensure_action_list(plan.get("card_actions"), "card_actions")
        plan["card_actions"] = card_actions
        graph_actions = self._ensure_action_list(plan.get("graph_actions"), "graph_actions")
        validation = self.validate_actions(plan["chapter_id"], ledger_actions, graph_actions, card_actions)
        plan["validation"] = validation
        if not validation["ledger"]["ok"]:
            plan["status"] = "draft_invalid"
            plan["updated_at"] = self._now()
            self._write_plan(plan)
            return {"ok": False, "plan": plan, "errors": validation["ledger"]["errors"]}
        if not validation["cards"]["ok"]:
            plan["status"] = "draft_invalid"
            plan["updated_at"] = self._now()
            self._write_plan(plan)
            return {"ok": False, "plan": plan, "errors": validation["cards"]["errors"]}
        if not validation["graph"]["ok"]:
            plan["status"] = "draft_invalid"
            plan["updated_at"] = self._now()
            self._write_plan(plan)
            return {"ok": False, "plan": plan, "errors": validation["graph"]["errors"]}

        if plan.get("ledger_status") != "applied":
            ledger_apply = ledger_apply or self._default_ledger_apply
            ledger_result = ledger_apply(plan["chapter_id"], ledger_actions)
            plan["ledger_result"] = ledger_result
            if not ledger_result.get("ok"):
                plan["ledger_status"] = "failed"
                plan["status"] = "ledger_failed"
                plan["updated_at"] = self._now()
                self._write_plan(plan)
                return {"ok": False, "plan": plan, "errors": ledger_result.get("errors", [])}
            plan["ledger_status"] = "applied"

        if plan.get("card_status") != "applied":
            if not card_actions:
                plan["card_status"] = "skipped"
                plan["card_result"] = {"ok": True, "applied": [], "errors": []}
            else:
                card_apply = card_apply or self._default_card_apply
                card_result = card_apply(plan["chapter_id"], card_actions)
                plan["card_result"] = card_result
                if not card_result.get("ok"):
                    plan["card_status"] = "failed"
                    plan["status"] = "card_failed"
                    plan["updated_at"] = self._now()
                    self._write_plan(plan)
                    return {"ok": False, "plan": plan, "errors": card_result.get("errors", [])}
                plan["card_status"] = "applied"

        if not graph_actions:
            plan["graph_status"] = "skipped"
            plan["graph_result"] = {"ok": True, "applied": [], "errors": []}
            plan["status"] = "finalized"
        else:
            graph_result = self._apply_graph_actions(graph_actions, graph_apply)
            plan["graph_result"] = graph_result
            if graph_result.get("ok"):
                plan["graph_status"] = "applied"
                plan["status"] = "finalized"
            else:
                plan["graph_status"] = "pending"
                plan["status"] = "graph_pending"
                plan.setdefault("warnings", []).append("Graph update is pending; use /finalize_retry_graph to retry.")

        plan["updated_at"] = self._now()
        self._write_plan(plan)
        return {"ok": plan["status"] in {"finalized", "graph_pending"}, "plan": plan}

    def retry_graph(self, chapter_id: str, graph_apply: Optional[GraphApply] = None) -> Dict[str, Any]:
        plan = self._load_plan(self._normalize_chapter_id(chapter_id))
        if plan.get("ledger_status") != "applied":
            return {"ok": False, "plan": plan, "errors": ["Ledger updates must be applied before graph retry."]}
        if plan.get("card_status") not in {"applied", "skipped"}:
            return {"ok": False, "plan": plan, "errors": ["Character card updates must be applied before graph retry."]}
        graph_actions = self._ensure_action_list(plan.get("graph_actions"), "graph_actions")
        if not graph_actions:
            plan["graph_status"] = "skipped"
            plan["status"] = "finalized"
            plan["updated_at"] = self._now()
            self._write_plan(plan)
            return {"ok": True, "plan": plan}

        validation = self.validate_actions(plan["chapter_id"], [], graph_actions)["graph"]
        if not validation["ok"]:
            plan["graph_status"] = "pending"
            plan.setdefault("validation", {})["graph"] = validation
            plan["updated_at"] = self._now()
            self._write_plan(plan)
            return {"ok": False, "plan": plan, "errors": validation["errors"]}

        graph_result = self._apply_graph_actions(graph_actions, graph_apply)
        plan["graph_result"] = graph_result
        if graph_result.get("ok"):
            plan["graph_status"] = "applied"
            plan["status"] = "finalized"
        else:
            plan["graph_status"] = "pending"
            plan["status"] = "graph_pending"
        plan["updated_at"] = self._now()
        self._write_plan(plan)
        return {"ok": bool(graph_result.get("ok")), "plan": plan, "errors": graph_result.get("errors", [])}

    def skip_chapter(self, chapter_id: str, reason: str) -> Dict[str, Any]:
        chapter_id = self._normalize_chapter_id(chapter_id)
        if not reason.strip():
            raise ChapterFinalizationError("Skip reason is required.")
        path = self._find_chapter_path(chapter_id)
        chapter_hash = None
        chapter_path = None
        if path and path.exists():
            chapter_text = path.read_text(encoding="utf-8")
            chapter_hash = self._hash_text(chapter_text)
            chapter_path = self._relative_path(path)
        plan = {
            "schema_version": FINALIZATION_SCHEMA_VERSION,
            "chapter_id": chapter_id,
            "chapter_path": chapter_path,
            "chapter_hash": chapter_hash,
            "summary": "",
            "ledger_actions": [],
            "card_actions": [],
            "graph_actions": [],
            "warnings": [f"Finalization skipped: {reason.strip()}"],
            "validation": {
                "ledger": {"ok": True, "planned": [], "created_ids": {}, "warnings": [], "errors": []},
                "cards": {"ok": True, "planned": [], "created_ids": {}, "warnings": [], "errors": []},
                "graph": {"ok": True, "planned": [], "errors": []},
            },
            "ledger_status": "skipped",
            "card_status": "skipped",
            "graph_status": "skipped",
            "status": "skipped",
            "skip_reason": reason.strip(),
            "created_at": self._now(),
            "updated_at": self._now(),
        }
        self._write_plan(plan)
        return plan

    def validate_actions(
        self,
        chapter_id: str,
        ledger_actions: List[Dict[str, Any]],
        graph_actions: List[Dict[str, Any]],
        card_actions: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        graph_store = NovelGraphStore(driver=None, project_id=self.project_id)
        card_actions = card_actions or []
        return {
            "ledger": validate_ledger_updates(self.ledger_root, chapter_id, ledger_actions),
            "cards": validate_character_card_updates(self.workdir, chapter_id, card_actions),
            "graph": graph_store.validate_graph_actions(graph_actions),
        }

    def render_status(self) -> str:
        rows = self.chapter_status_rows()
        if not rows:
            return "No chapter files or finalization drafts found."
        lines = ["# Chapter Finalization Status", ""]
        for row in rows:
            line = f"- {row['chapter_id']}: {row['status']}"
            if row.get("chapter_path"):
                line += f" ({row['chapter_path']})"
            if row.get("graph_status") == "pending":
                line += " [graph pending]"
            if row.get("message"):
                line += f" - {row['message']}"
            lines.append(line)
        return "\n".join(lines)

    def chapter_status_rows(self) -> List[Dict[str, Any]]:
        chapter_ids = set()
        chapter_paths: Dict[str, Path] = {}
        for path in self._chapter_files():
            chapter_id = self._chapter_id_from_path(path)
            if chapter_id:
                chapter_ids.add(chapter_id)
                chapter_paths[chapter_id] = path
        for path in self.finalization_dir.glob("CH-*.json"):
            chapter_ids.add(path.stem)

        rows = []
        for chapter_id in sorted(chapter_ids, key=parse_chapter_id):
            plan = self._try_load_plan(chapter_id)
            path = chapter_paths.get(chapter_id) or self._path_from_plan(plan)
            rows.append(self._status_row(chapter_id, path, plan))
        return rows

    def guard_query(self, query: str) -> Optional[str]:
        if not self._looks_like_next_chapter_request(query):
            return None
        row = self.first_unfinished_chapter()
        if not row:
            return None
        chapter_id = row["chapter_id"]
        chapter_path = row.get("chapter_path") or "<chapter-path>"
        if row["status"] == "stale":
            return (
                f"{chapter_id} finalization draft is stale because the chapter file changed. "
                f"Regenerate it with /chapter_done {chapter_id} {chapter_path} before starting the next chapter."
            )
        return (
            f"{chapter_id} is not finalized ({row['status']}). "
            f"Run /chapter_done {chapter_id} {chapter_path}, review planning/finalizations/{chapter_id}.json, "
            f"then run /finalize_apply {chapter_id} before starting the next chapter."
        )

    def graph_pending_notice(self, query: str) -> Optional[str]:
        if not self._looks_like_next_chapter_request(query):
            return None
        pending = self.graph_pending_chapters()
        if not pending:
            return None
        ids = ", ".join(item["chapter_id"] for item in pending)
        return f"Graph update pending for {ids}. Continuing is allowed; run /finalize_retry_graph {pending[0]['chapter_id']} when Neo4j is available."

    def first_unfinished_chapter(self) -> Optional[Dict[str, Any]]:
        for row in self.chapter_status_rows():
            if not self._is_complete_enough(row):
                return row
        return None

    def graph_pending_chapters(self) -> List[Dict[str, Any]]:
        return [row for row in self.chapter_status_rows() if row.get("graph_status") == "pending"]

    def plan_path(self, chapter_id: str) -> Path:
        return self.finalization_dir / f"{self._normalize_chapter_id(chapter_id)}.json"

    def _status_row(self, chapter_id: str, path: Optional[Path], plan: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        if chapter_id in LEGACY_BASELINE_CHAPTERS and not plan:
            return {
                "chapter_id": chapter_id,
                "chapter_path": self._relative_path(path) if path else None,
                "status": "legacy_baseline",
                "ledger_status": "legacy",
                "card_status": "legacy",
                "graph_status": "legacy",
                "message": "Existing CH-001 seed is treated as finalized baseline.",
            }
        if not plan:
            return {
                "chapter_id": chapter_id,
                "chapter_path": self._relative_path(path) if path else None,
                "status": "needs_finalization",
                "ledger_status": "missing",
                "card_status": "missing",
                "graph_status": "missing",
            }
        stale = self._stale_reason(plan)
        status = "stale" if stale else str(plan.get("status") or "draft")
        return {
            "chapter_id": chapter_id,
            "chapter_path": plan.get("chapter_path") or (self._relative_path(path) if path else None),
            "status": status,
            "ledger_status": plan.get("ledger_status"),
            "card_status": plan.get("card_status"),
            "graph_status": plan.get("graph_status"),
            "message": stale,
        }

    def _is_complete_enough(self, row: Dict[str, Any]) -> bool:
        if row["status"] in {"legacy_baseline", "finalized", "skipped", "graph_pending"}:
            return True
        if row.get("ledger_status") != "applied":
            return False
        if row.get("graph_status") != "pending":
            return False
        return row.get("card_status") in {None, "applied", "skipped"}

    def _looks_like_next_chapter_request(self, query: str) -> bool:
        text = str(query or "")
        return any(pattern.search(text) for pattern in NEXT_CHAPTER_PATTERNS)

    def _apply_graph_actions(self, graph_actions: List[Dict[str, Any]], graph_apply: Optional[GraphApply]) -> Dict[str, Any]:
        try:
            apply = graph_apply or self._default_graph_apply
            result = apply(graph_actions)
            if not isinstance(result, dict):
                return {"ok": False, "applied": [], "errors": ["Graph apply did not return an object."]}
            return result
        except Exception as exc:
            return {"ok": False, "applied": [], "errors": [str(exc)]}

    def _default_ledger_apply(self, chapter_id: str, actions: List[Dict[str, Any]]) -> Dict[str, Any]:
        return update_ledgers(self.ledger_root, chapter_id, actions)

    def _default_card_apply(self, chapter_id: str, actions: List[Dict[str, Any]]) -> Dict[str, Any]:
        return update_character_cards(self.workdir, chapter_id, actions)

    def _default_graph_apply(self, actions: List[Dict[str, Any]]) -> Dict[str, Any]:
        store = NovelGraphStore.from_env()
        try:
            return store.update_graph(actions)
        finally:
            store.close()

    def _parse_finalizer_output(self, value: Dict[str, Any] | str) -> Dict[str, Any]:
        if isinstance(value, dict):
            data = value
        elif isinstance(value, str):
            text = value.strip()
            if text.startswith("```"):
                text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
                text = re.sub(r"\s*```$", "", text)
            try:
                data = json.loads(text)
            except json.JSONDecodeError:
                start = text.find("{")
                end = text.rfind("}")
                if start == -1 or end == -1 or end <= start:
                    raise ChapterFinalizationError("Finalizer did not return JSON.")
                data = json.loads(text[start : end + 1])
        else:
            raise ChapterFinalizationError("Finalizer output must be a JSON object.")
        if not isinstance(data, dict):
            raise ChapterFinalizationError("Finalizer output must be a JSON object.")
        return data

    def _ensure_action_list(self, value: Any, field: str) -> List[Dict[str, Any]]:
        if value is None:
            return []
        if not isinstance(value, list):
            raise ChapterFinalizationError(f"{field} must be a list.")
        for index, item in enumerate(value):
            if not isinstance(item, dict):
                raise ChapterFinalizationError(f"{field}[{index}] must be an object.")
        return value

    def _load_plan(self, chapter_id: str) -> Dict[str, Any]:
        path = self.plan_path(chapter_id)
        if not path.exists():
            raise ChapterFinalizationError(f"No finalization draft found for {chapter_id}.")
        plan = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(plan, dict):
            raise ChapterFinalizationError(f"Invalid finalization draft for {chapter_id}.")
        if plan.get("schema_version") != FINALIZATION_SCHEMA_VERSION:
            raise ChapterFinalizationError(f"Unsupported finalization schema for {chapter_id}.")
        return plan

    def _try_load_plan(self, chapter_id: str) -> Optional[Dict[str, Any]]:
        path = self.plan_path(chapter_id)
        if not path.exists():
            return None
        try:
            return self._load_plan(chapter_id)
        except Exception:
            return {"schema_version": FINALIZATION_SCHEMA_VERSION, "chapter_id": chapter_id, "status": "invalid_draft"}

    def _write_plan(self, plan: Dict[str, Any]) -> None:
        self.finalization_dir.mkdir(parents=True, exist_ok=True)
        self.plan_path(plan["chapter_id"]).write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")

    def _stale_reason(self, plan: Dict[str, Any]) -> Optional[str]:
        chapter_path = plan.get("chapter_path")
        chapter_hash = plan.get("chapter_hash")
        if not chapter_path or not chapter_hash:
            return None
        path = self._safe_workspace_path(chapter_path)
        if not path.exists():
            return f"Chapter file is missing: {chapter_path}"
        current_hash = self._hash_text(path.read_text(encoding="utf-8"))
        if current_hash != chapter_hash:
            return "Chapter file changed after finalization draft was generated."
        return None

    def _path_from_plan(self, plan: Optional[Dict[str, Any]]) -> Optional[Path]:
        if not plan or not plan.get("chapter_path"):
            return None
        try:
            return self._safe_workspace_path(plan["chapter_path"])
        except Exception:
            return None

    def _chapter_files(self) -> List[Path]:
        chapters_dir = self.workdir / "chapters"
        if not chapters_dir.exists():
            return []
        return sorted(path for path in chapters_dir.glob("*.md") if self._chapter_id_from_path(path))

    def _find_chapter_path(self, chapter_id: str) -> Optional[Path]:
        for path in self._chapter_files():
            if self._chapter_id_from_path(path) == chapter_id:
                return path
        return None

    def _chapter_id_from_path(self, path: Path) -> Optional[str]:
        stem = path.stem
        match = re.search(r"(?:chapter|ch)[_-]?(\d+)$", stem, re.IGNORECASE)
        if not match:
            match = re.search(r"CH-(\d{3})", stem, re.IGNORECASE)
        if not match:
            return None
        return f"CH-{int(match.group(1)):03d}"

    def _safe_workspace_path(self, path: str | Path) -> Path:
        raw = Path(path)
        resolved = raw.resolve() if raw.is_absolute() else (self.workdir / raw).resolve()
        try:
            resolved.relative_to(self.workdir)
        except ValueError as exc:
            raise ChapterFinalizationError(f"Path escapes workspace: {path}") from exc
        return resolved

    def _relative_path(self, path: Optional[Path]) -> Optional[str]:
        if path is None:
            return None
        return str(path.resolve().relative_to(self.workdir)).replace("\\", "/")

    def _normalize_chapter_id(self, chapter_id: str) -> str:
        normalized = str(chapter_id).strip().upper()
        parse_chapter_id(normalized)
        return normalized

    def _hash_text(self, text: str) -> str:
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    def _now(self) -> str:
        return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
