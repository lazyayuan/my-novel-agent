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


def ensure_outline_dirs(workdir: Path) -> None:
    """确保大纲目录结构存在。"""
    outlines_root = Path(workdir) / "planning" / "outlines"
    for sub in ("", "volumes", "chapters"):
        (outlines_root / sub).mkdir(parents=True, exist_ok=True)


def _scan_outlines(directory: Path, id_re: "re.Pattern[str]", count: int) -> List[Dict[str, str]]:
    """扫描目录下的大纲文件，按 ID 倒序返回最近 count 个。"""
    if count <= 0 or not directory.is_dir():
        return []
    entries: List[Tuple[int, str, str]] = []
    for p in directory.glob("*.md"):
        m = id_re.match(p.stem)
        if not m:
            continue
        text = p.read_text(encoding="utf-8").strip()
        if text:
            entries.append((int(m.group(1)), p.stem, text))
    entries.sort(key=lambda e: e[0], reverse=True)
    return [{"id": item[1], "text": item[2]} for item in entries[:count]]


def get_outline_brief(
    workdir: Path,
    recent_chapter_count: int = 10,
    recent_volume_count: int = 5,
) -> str:
    if int(recent_chapter_count) < 0:
        raise ValueError("recent_chapter_count must be >= 0")
    if int(recent_volume_count) < 0:
        raise ValueError("recent_volume_count must be >= 0")

    ensure_outline_dirs(workdir)
    outlines_root = Path(workdir) / "planning" / "outlines"
    lines = ["# Outline Brief", ""]

    global_text = _read_text(outlines_root / "global.md")
    lines.append("## Global Outline")
    lines.append(global_text if global_text else "- Missing: planning/outlines/global.md")
    lines.append("")

    recent_volumes = _scan_outlines(outlines_root / "volumes", VOLUME_ID_RE, int(recent_volume_count))
    lines.append(f"## Recent Volume Outlines (max {int(recent_volume_count)})")
    if recent_volumes:
        for vol in recent_volumes:
            lines.append(f"### {vol['id']}")
            lines.append(vol["text"])
            lines.append("")
    else:
        lines.append("- No volume outlines found.")
    lines.append("")

    recent_chapters = _scan_outlines(outlines_root / "chapters", CHAPTER_ID_RE, int(recent_chapter_count))
    lines.append(f"## Recent Chapter Outlines (max {int(recent_chapter_count)})")
    if recent_chapters:
        for ch in recent_chapters:
            lines.append(f"### {ch['id']}")
            lines.append(ch["text"])
            lines.append("")
    else:
        lines.append("- No chapter outlines found.")

    return "\n".join(lines).strip()
