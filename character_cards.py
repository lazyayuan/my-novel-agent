from __future__ import annotations

import re
import shutil
from pathlib import Path
from typing import Any, Dict, Iterable, List, Tuple

from novel_ledgers import parse_chapter_id


CHARACTER_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")


def parse_character_id(character_id: str) -> str:
    value = str(character_id or "").strip()
    if not CHARACTER_ID_RE.match(value):
        raise ValueError(f"Invalid character id: {character_id}")
    return value


def cards_root(workdir: Path) -> Path:
    return Path(workdir).resolve() / "characters" / "base"


def ensure_cards_dir(workdir: Path) -> Path:
    root = cards_root(workdir)
    root.mkdir(parents=True, exist_ok=True)
    return root


def card_path(workdir: Path, character_id: str) -> Path:
    normalized = parse_character_id(character_id)
    return (cards_root(workdir) / f"{normalized}.md").resolve()


def get_character_cards(
    workdir: Path,
    character_ids: Iterable[str],
) -> str:
    normalized_ids = [parse_character_id(character_id) for character_id in character_ids or []]
    if not normalized_ids:
        raise ValueError("character_ids is required")

    raw_cards: List[str] = []
    for character_id in normalized_ids:
        path = card_path(workdir, character_id)
        if not path.exists():
            raise ValueError(f"Character card not found: {character_id}")
        raw_cards.append(path.read_text(encoding="utf-8"))

    if len(raw_cards) == 1:
        return raw_cards[0]
    return "\n\n".join(raw_cards)


def _validate_content(action: Dict[str, Any], index: int) -> str:
    content = action.get("content")
    if not isinstance(content, str) or not content.strip():
        raise ValueError(f"Action {index} content must be a non-empty string")
    return content


def _plan_character_card_updates(
    workdir: Path,
    chapter_id: str,
    actions: List[Dict[str, Any]],
) -> List[Tuple[Dict[str, Any], Path, str]]:
    parse_chapter_id(chapter_id)
    if not isinstance(actions, list):
        raise ValueError("actions must be a list")
    ensure_cards_dir(workdir)

    exists: Dict[str, bool] = {}
    for path in sorted(cards_root(workdir).glob("*.md")):
        exists[parse_character_id(path.stem)] = True

    planned: List[Tuple[Dict[str, Any], Path, str]] = []
    for index, action in enumerate(actions):
        if not isinstance(action, dict):
            raise ValueError(f"Action {index} must be an object")
        op = action.get("op")
        if op not in {"add", "update"}:
            raise ValueError(f"Action {index} has invalid op: {op}")

        cid = parse_character_id(action.get("id"))
        content = _validate_content(action, index)
        present = bool(exists.get(cid))

        if op == "add" and present:
            raise ValueError(f"Action {index} add references existing card: {cid}")
        if op == "update" and not present:
            raise ValueError(f"Action {index} update references missing card: {cid}")

        path = card_path(workdir, cid)
        exists[cid] = True
        planned.append((action, path, content))

    return planned


def _summarize_plan(planned: List[Tuple[Dict[str, Any], Path, str]]) -> Dict[str, Any]:
    result = {"ok": True, "planned": [], "created_ids": {}, "warnings": [], "errors": []}
    for action, path, _ in planned:
        op = str(action["op"])
        cid = parse_character_id(path.stem)
        result["planned"].append(f"{op}:{cid}")
        if op == "add":
            result["created_ids"][str(len(result["created_ids"]))] = cid
    return result


def validate_character_card_updates(workdir: Path, chapter_id: str, actions: List[Dict[str, Any]]) -> Dict[str, Any]:
    try:
        planned = _plan_character_card_updates(workdir, chapter_id, actions)
        return _summarize_plan(planned)
    except Exception as exc:
        return {"ok": False, "planned": [], "created_ids": {}, "warnings": [], "errors": [str(exc)]}


def update_character_cards(workdir: Path, chapter_id: str, actions: List[Dict[str, Any]]) -> Dict[str, Any]:
    result = {"ok": False, "applied": [], "created_ids": {}, "warnings": [], "errors": []}
    try:
        planned = _plan_character_card_updates(workdir, chapter_id, actions)
        stage_root = ensure_cards_dir(workdir).parent / ".tmp_card_apply"
        if stage_root.exists():
            shutil.rmtree(stage_root)
        stage_root.mkdir(parents=True, exist_ok=True)
        try:
            for _, path, content in planned:
                staged = stage_root / path.name
                staged.write_text(content, encoding="utf-8")
        finally:
            shutil.rmtree(stage_root, ignore_errors=True)

        for action, path, content in planned:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
            op = str(action["op"])
            cid = parse_character_id(path.stem)
            result["applied"].append(f"{op}:{cid}")
            if op == "add":
                result["created_ids"][str(len(result["created_ids"]))] = cid
        result["ok"] = True
        return result
    except Exception as exc:
        result["errors"].append(str(exc))
        return result
