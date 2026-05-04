from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple


CHAPTER_ID_RE = re.compile(r"^CH-(\d{3})$")
VOLUME_ID_RE = re.compile(r"^VOL-(\d{3})$")


def parse_chapter_id(chapter_id: str) -> int:
    match = CHAPTER_ID_RE.match(str(chapter_id).strip().upper())
    if not match:
        raise ValueError(f"Invalid chapter id: {chapter_id}")
    return int(match.group(1))


def parse_volume_id(volume_id: str) -> int:
    match = VOLUME_ID_RE.match(str(volume_id).strip().upper())
    if not match:
        raise ValueError(f"Invalid volume id: {volume_id}")
    return int(match.group(1))


def safe_workspace_path(workdir: Path, relative_path: str | Path) -> Path:
    root = Path(workdir).resolve()
    raw = Path(relative_path)
    resolved = raw.resolve() if raw.is_absolute() else (root / raw).resolve()
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise ValueError(f"Path escapes workspace: {relative_path}") from exc
    return resolved


def resolve_outline_paths(workdir: Path, chapter_id: str, volume_id: Optional[str] = None) -> Dict[str, Path]:
    chapter_number = parse_chapter_id(chapter_id)
    normalized_chapter = f"CH-{chapter_number:03d}"
    normalized_volume = None
    if volume_id:
        volume_number = parse_volume_id(volume_id)
        normalized_volume = f"VOL-{volume_number:03d}"

    paths: Dict[str, Path] = {
        "global": safe_workspace_path(workdir, Path("planning") / "outlines" / "global.md"),
        "chapter": safe_workspace_path(
            workdir,
            Path("planning") / "outlines" / "chapters" / f"{normalized_chapter}.md",
        ),
        "legacy_chapter": safe_workspace_path(workdir, Path("planning") / f"chapter_{chapter_number}_plan.md"),
    }
    if normalized_volume:
        paths["volume"] = safe_workspace_path(
            workdir,
            Path("planning") / "outlines" / "volumes" / f"{normalized_volume}.md",
        )
    return paths


def _read_text(path: Path) -> Optional[str]:
    if not path.exists():
        return None
    return path.read_text(encoding="utf-8").strip()


def _load_chapter_outline(workdir: Path, chapter_id: str) -> Tuple[Optional[str], str]:
    paths = resolve_outline_paths(workdir, chapter_id)
    canonical = _read_text(paths["chapter"])
    if canonical:
        return canonical, "canonical"
    legacy = _read_text(paths["legacy_chapter"])
    if legacy:
        return legacy, "legacy"
    return None, "missing"


def _load_recent_chapters(workdir: Path, current_chapter: str, max_recent: int) -> List[Dict[str, str]]:
    current_number = parse_chapter_id(current_chapter)
    recent: List[Dict[str, str]] = []
    for number in range(current_number - 1, 0, -1):
        if len(recent) >= max_recent:
            break
        chapter_id = f"CH-{number:03d}"
        text, source = _load_chapter_outline(workdir, chapter_id)
        if not text:
            continue
        recent.append({"chapter_id": chapter_id, "source": source, "text": text})
    return recent


def get_outline_brief(
    workdir: Path,
    current_chapter: str,
    current_volume: Optional[str] = None,
    recent_chapter_count: int = 10,
) -> str:
    if int(recent_chapter_count) < 0:
        raise ValueError("recent_chapter_count must be >= 0")
    chapter_number = parse_chapter_id(current_chapter)
    chapter_id = f"CH-{chapter_number:03d}"
    volume_id = None
    if current_volume:
        volume_id = f"VOL-{parse_volume_id(current_volume):03d}"

    paths = resolve_outline_paths(workdir, chapter_id, volume_id)
    lines = [f"# Outline Brief: {chapter_id}", ""]

    global_text = _read_text(paths["global"])
    lines.append("## Global Outline")
    lines.append(global_text if global_text else "- Missing: planning/outlines/global.md")
    lines.append("")

    lines.append(f"## Current Volume Outline ({volume_id or 'N/A'})")
    if volume_id:
        volume_text = _read_text(paths["volume"])
        lines.append(volume_text if volume_text else f"- Missing: planning/outlines/volumes/{volume_id}.md")
    else:
        lines.append("- Current volume id not provided.")
    lines.append("")

    lines.append(f"## Current Chapter Outline ({chapter_id})")
    chapter_text, chapter_source = _load_chapter_outline(workdir, chapter_id)
    if chapter_text:
        source_text = "canonical" if chapter_source == "canonical" else "legacy fallback"
        lines.append(f"Source: {source_text}")
        lines.append("")
        lines.append(chapter_text)
    else:
        lines.append(f"- Missing: planning/outlines/chapters/{chapter_id}.md")
        lines.append(f"- Fallback missing: planning/chapter_{chapter_number}_plan.md")
    lines.append("")

    lines.append(f"## Recent Chapter Outlines (max {int(recent_chapter_count)})")
    for item in _load_recent_chapters(workdir, chapter_id, int(recent_chapter_count)):
        lines.append(f"### {item['chapter_id']} ({item['source']})")
        lines.append(item["text"])
        lines.append("")
    if lines[-1] == f"## Recent Chapter Outlines (max {int(recent_chapter_count)})":
        lines.append("- No prior chapter outlines found.")

    return "\n".join(lines).strip()
