from __future__ import annotations

import json
import re
import shutil
import time
import uuid
from pathlib import Path
from typing import Optional
from typing import Union


NOVELS_ROOT = Path(".novels")
CURRENT_NOVEL_REL_PATH = NOVELS_ROOT / "current.json"
ARCHIVES_REL_DIR = NOVELS_ROOT / "archives"
SNAPSHOT_DIRNAME = "snapshot"
LOGS_DIRNAME = "logs"
CURRENT_STATE_VERSION = 1
LEGACY_NOVEL_ID = "legacy-workspace"
LEGACY_NOVEL_NAME = "legacy-workspace"
MANAGED_STATE_PATHS = (
    Path("chapters"),
    Path("ledgers"),
    Path("characters") / "base",
    Path("planning") / "outlines",
    Path("planning") / "finalizations",
    Path(".tasks"),
    Path(".team"),
    Path(".transcripts"),
)


class NovelWorkspaceError(RuntimeError):
    pass


def _safe_slug(value: str, default: str = "untitled") -> str:
    text = re.sub(r"[^a-z0-9]+", "-", str(value or "").strip().lower())
    text = text.strip("-")
    return text or default


def _timestamp_text(now_epoch: Optional[float] = None) -> str:
    return time.strftime("%Y%m%d%H%M%S", time.localtime(float(now_epoch or time.time())))


def _safe_workspace_path(workdir: Path, relative_path: Union[Path, str]) -> Path:
    root = Path(workdir).resolve()
    resolved = (root / Path(relative_path)).resolve()
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise NovelWorkspaceError(f"Path escapes workspace: {relative_path}") from exc
    return resolved


def _copy_tree_if_exists(source: Path, destination: Path):
    if not source.exists():
        return
    if source.is_dir():
        shutil.copytree(source, destination, dirs_exist_ok=True)
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, destination)


def apply_active_novel_graph_project(
    workdir: Path,
    *,
    env: Optional[dict] = None,
    fallback_project_id: str = "my-novel-agent",
) -> str:
    target_env = env if env is not None else {}
    current_path = Path(workdir).resolve() / CURRENT_NOVEL_REL_PATH
    project_id = str(fallback_project_id or "my-novel-agent").strip() or "my-novel-agent"
    if current_path.exists():
        try:
            payload = json.loads(current_path.read_text(encoding="utf-8"))
        except Exception:
            payload = {}
        current_project_id = str(payload.get("graph_project_id") or "").strip()
        if current_project_id:
            project_id = current_project_id
    target_env["NEO4J_PROJECT_ID"] = project_id
    return project_id


class NovelWorkspaceManager:
    def __init__(self, workdir: Path, *, env_graph_project_id: str = "my-novel-agent"):
        self.workdir = Path(workdir).resolve()
        self.env_graph_project_id = str(env_graph_project_id or "my-novel-agent").strip() or "my-novel-agent"

    @property
    def novels_root(self) -> Path:
        return self.workdir / NOVELS_ROOT

    @property
    def current_path(self) -> Path:
        return self.workdir / CURRENT_NOVEL_REL_PATH

    @property
    def archives_root(self) -> Path:
        return self.workdir / ARCHIVES_REL_DIR

    def status_snapshot(self) -> dict:
        current = self._load_current_novel()
        source = "saved_state" if self.current_path.exists() else "implicit_env"
        return {
            "ok": True,
            "source": source,
            "current": current,
            "archive_count": len(self.list_archives()),
            "archives_root": str(self.archives_root.relative_to(self.workdir)),
        }

    def render_status(self) -> str:
        snapshot = self.status_snapshot()
        current = snapshot["current"]
        lines = [
            f"name: {current['name']}",
            f"novel_id: {current['novel_id']}",
            f"graph_project_id: {current['graph_project_id']}",
            f"source: {snapshot['source']}",
            f"archives: {snapshot['archive_count']}",
            f"archives_root: {snapshot['archives_root']}",
        ]
        return "\n".join(lines)

    def list_archives(self) -> list[dict]:
        items = []
        if not self.archives_root.exists():
            return items
        for manifest_path in sorted(self.archives_root.glob("*/manifest.json"), reverse=True):
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            except Exception:
                continue
            novel = manifest.get("novel") or {}
            items.append(
                {
                    "archive_id": str(manifest.get("archive_id") or manifest_path.parent.name),
                    "name": str(novel.get("name") or ""),
                    "graph_project_id": str(novel.get("graph_project_id") or ""),
                    "archived_at": str(manifest.get("archived_at") or ""),
                    "reason": str(manifest.get("reason") or ""),
                }
            )
        return items

    def render_archive_list(self) -> str:
        items = self.list_archives()
        if not items:
            return "(no novel archives)"
        lines = []
        for item in items:
            lines.append(
                f"{item['archive_id']}  name={item['name'] or '(unnamed)'}  "
                f"graph={item['graph_project_id']}  reason={item['reason'] or '(none)'}"
            )
        return "\n".join(lines)

    def start_new_novel(
        self,
        *,
        name: str = "",
        project_id: str = "",
        current_session_id: str = "",
        current_log_path: Optional[Path] = None,
    ) -> dict:
        current = self._load_current_novel()
        archived_current = self._archive_current_state(
            current,
            current_session_id=current_session_id,
            current_log_path=current_log_path,
            reason="new",
        )
        self._clear_managed_state()
        self._ensure_base_directories()
        active = self._build_active_novel(name=name, project_id=project_id)
        self._write_current_novel(active)
        return {
            "ok": True,
            "action": "new",
            "archived_current": archived_current,
            "active": active,
        }

    def restore_archive(
        self,
        archive_id: str,
        *,
        current_session_id: str = "",
        current_log_path: Optional[Path] = None,
    ) -> dict:
        manifest = self._load_archive_manifest(archive_id)
        current = self._load_current_novel()
        pre_restore_archive = self._archive_current_state(
            current,
            current_session_id=current_session_id,
            current_log_path=current_log_path,
            reason="pre_restore",
        )
        self._clear_managed_state()
        self._ensure_base_directories()
        self._restore_snapshot(archive_id)
        active = self._active_novel_from_manifest(manifest, restored_from_archive_id=archive_id)
        self._write_current_novel(active)
        return {
            "ok": True,
            "action": "restore",
            "restored_archive_id": archive_id,
            "pre_restore_archive": pre_restore_archive,
            "active": active,
        }

    def _load_current_novel(self) -> dict:
        if not self.current_path.exists():
            return self._legacy_current_novel()
        try:
            payload = json.loads(self.current_path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise NovelWorkspaceError(f"Invalid novel state file: {exc}") from exc
        graph_project_id = str(payload.get("graph_project_id") or "").strip()
        if not graph_project_id:
            raise NovelWorkspaceError("Current novel state is missing graph_project_id")
        novel_id = str(payload.get("novel_id") or "").strip() or _safe_slug(payload.get("name") or "", "untitled")
        name = str(payload.get("name") or "").strip() or novel_id
        return {
            "version": int(payload.get("version") or CURRENT_STATE_VERSION),
            "novel_id": novel_id,
            "name": name,
            "graph_project_id": graph_project_id,
            "activated_at": str(payload.get("activated_at") or ""),
            "source": dict(payload.get("source") or {}),
        }

    def _legacy_current_novel(self) -> dict:
        return {
            "version": CURRENT_STATE_VERSION,
            "novel_id": LEGACY_NOVEL_ID,
            "name": LEGACY_NOVEL_NAME,
            "graph_project_id": self.env_graph_project_id,
            "activated_at": "",
            "source": {"type": "implicit_env"},
        }

    def _build_active_novel(self, *, name: str, project_id: str = "") -> dict:
        stamp = _timestamp_text()
        slug = _safe_slug(name or "", "untitled")
        novel_id = f"novel-{stamp}-{slug}"
        display_name = str(name or "").strip() or f"Novel {stamp}"
        gid = project_id.strip() or novel_id
        return {
            "version": CURRENT_STATE_VERSION,
            "novel_id": novel_id,
            "name": display_name,
            "graph_project_id": gid,
            "activated_at": stamp,
            "source": {"type": "new"},
        }

    def _active_novel_from_manifest(self, manifest: dict, *, restored_from_archive_id: str) -> dict:
        novel = dict(manifest.get("novel") or {})
        graph_project_id = str(novel.get("graph_project_id") or "").strip()
        if not graph_project_id:
            raise NovelWorkspaceError(f"Archive {restored_from_archive_id} is missing graph_project_id")
        novel_id = str(novel.get("novel_id") or "").strip() or graph_project_id
        name = str(novel.get("name") or "").strip() or novel_id
        return {
            "version": CURRENT_STATE_VERSION,
            "novel_id": novel_id,
            "name": name,
            "graph_project_id": graph_project_id,
            "activated_at": _timestamp_text(),
            "source": {"type": "restore", "archive_id": restored_from_archive_id},
        }

    def _write_current_novel(self, payload: dict):
        self.current_path.parent.mkdir(parents=True, exist_ok=True)
        self.current_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    def _archive_current_state(
        self,
        current: dict,
        *,
        current_session_id: str,
        current_log_path: Optional[Path],
        reason: str,
    ) -> dict:
        archive_id = self._new_archive_id(current.get("name") or current.get("novel_id") or "archive")
        staging_dir = self.archives_root / f".staging-{archive_id}-{uuid.uuid4().hex[:8]}"
        archive_dir = self.archives_root / archive_id
        staging_dir.parent.mkdir(parents=True, exist_ok=True)
        if staging_dir.exists() or archive_dir.exists():
            raise NovelWorkspaceError(f"Archive directory already exists for {archive_id}")

        snapshot_dir = staging_dir / SNAPSHOT_DIRNAME
        snapshot_dir.mkdir(parents=True, exist_ok=True)
        copied_paths = []
        for relative_path in MANAGED_STATE_PATHS:
            source = _safe_workspace_path(self.workdir, relative_path)
            if not source.exists():
                continue
            destination = snapshot_dir / relative_path
            _copy_tree_if_exists(source, destination)
            copied_paths.append(relative_path.as_posix())

        copied_logs = self._copy_active_logs(staging_dir / LOGS_DIRNAME, current_log_path=current_log_path)
        manifest = {
            "version": CURRENT_STATE_VERSION,
            "archive_id": archive_id,
            "archived_at": _timestamp_text(),
            "reason": str(reason or ""),
            "session_id": str(current_session_id or "").strip(),
            "novel": {
                "novel_id": str(current.get("novel_id") or "").strip(),
                "name": str(current.get("name") or "").strip(),
                "graph_project_id": str(current.get("graph_project_id") or "").strip(),
            },
            "snapshot_paths": copied_paths,
            "log_files": copied_logs,
        }
        (staging_dir / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        staging_dir.rename(archive_dir)
        return {"archive_id": archive_id, "archive_dir": str(archive_dir.relative_to(self.workdir))}

    def _copy_active_logs(self, destination_root: Path, *, current_log_path: Optional[Path]) -> list[str]:
        copied = []
        pointer_path = _safe_workspace_path(self.workdir, Path(".logs") / "current.json")
        destination_root.mkdir(parents=True, exist_ok=True)
        if pointer_path.exists():
            shutil.copy2(pointer_path, destination_root / "current.json")
            copied.append("current.json")
        if current_log_path is None:
            return copied
        source_log_path = Path(current_log_path)
        if not source_log_path.exists():
            return copied
        resolved_log_path = source_log_path.resolve()
        workspace_logs_root = _safe_workspace_path(self.workdir, ".logs")
        try:
            resolved_log_path.relative_to(workspace_logs_root)
        except ValueError as exc:
            raise NovelWorkspaceError(f"Log path escapes .logs: {current_log_path}") from exc
        shutil.copy2(resolved_log_path, destination_root / resolved_log_path.name)
        copied.append(resolved_log_path.name)
        return copied

    def _clear_managed_state(self):
        for relative_path in MANAGED_STATE_PATHS:
            target = _safe_workspace_path(self.workdir, relative_path)
            if not target.exists():
                continue
            if target.is_dir():
                shutil.rmtree(target)
                continue
            target.unlink()

    def _ensure_base_directories(self):
        for relative_path in MANAGED_STATE_PATHS:
            target = _safe_workspace_path(self.workdir, relative_path)
            target.mkdir(parents=True, exist_ok=True)

    def _load_archive_manifest(self, archive_id: str) -> dict:
        normalized = str(archive_id or "").strip()
        if not normalized:
            raise NovelWorkspaceError("archive_id is required")
        manifest_path = self.archives_root / normalized / "manifest.json"
        if not manifest_path.exists():
            raise NovelWorkspaceError(f"Archive not found: {normalized}")
        try:
            return json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise NovelWorkspaceError(f"Invalid archive manifest for {normalized}: {exc}") from exc

    def _restore_snapshot(self, archive_id: str):
        snapshot_dir = self.archives_root / str(archive_id).strip() / SNAPSHOT_DIRNAME
        if not snapshot_dir.exists():
            raise NovelWorkspaceError(f"Archive snapshot missing: {archive_id}")
        for relative_path in MANAGED_STATE_PATHS:
            source = snapshot_dir / relative_path
            if not source.exists():
                continue
            destination = _safe_workspace_path(self.workdir, relative_path)
            _copy_tree_if_exists(source, destination)

    def _new_archive_id(self, label: str) -> str:
        return f"{_timestamp_text()}-{_safe_slug(label, 'archive')}"
