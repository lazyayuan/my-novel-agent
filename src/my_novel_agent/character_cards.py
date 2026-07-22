from __future__ import annotations

import re
import shutil
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

import yaml

from my_novel_agent.novel_ledgers import parse_chapter_id
from my_novel_agent.edit_tool import replace as edit_replace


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


def split_card_front_matter(text: str) -> Tuple[str, str]:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise ValueError("Character card is missing front matter")
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            return "\n".join(lines[1:index]), "\n".join(lines[index + 1 :])
    raise ValueError("Character card front matter is not closed")


def _read_character_identity(path: Path) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    try:
        front_matter_text, _ = split_card_front_matter(path.read_text(encoding="utf-8"))
        front_matter = yaml.safe_load(front_matter_text) or {}
        if not isinstance(front_matter, dict):
            raise ValueError("front matter must be a mapping")

        path_id = parse_character_id(path.stem)
        card_id = parse_character_id(front_matter.get("id"))
        if card_id != path_id:
            raise ValueError(f"front matter id {card_id} does not match filename id {path_id}")

        name = str(front_matter.get("name") or "").strip()
        if not name:
            raise ValueError("front matter name is required")

        aliases_raw = front_matter.get("aliases", [])
        if aliases_raw is None:
            aliases_raw = []
        if not isinstance(aliases_raw, list):
            raise ValueError("front matter aliases must be a list when present")

        aliases = [str(alias).strip() for alias in aliases_raw if str(alias).strip()]
        return {"id": card_id, "name": name, "aliases": aliases}, None
    except Exception as exc:
        return None, f"Skipped character card {path.name}: {exc}"


def _character_match_candidate(identity: Dict[str, Any], matched_on: str, matched_value: str) -> Dict[str, str]:
    return {
        "id": str(identity["id"]),
        "name": str(identity["name"]),
        "matched_on": matched_on,
        "matched_value": matched_value,
    }


def resolve_character_ids(workdir: Path, names: Iterable[str]) -> Dict[str, Any]:
    if names is None or isinstance(names, (str, bytes)):
        raise ValueError("names must be a non-empty list")
    queries = [str(name or "").strip() for name in names]
    if not queries:
        raise ValueError("names is required")

    result: Dict[str, Any] = {
        "ok": True,
        "matches": [],
        "unresolved": [],
        "ambiguous": [],
        "warnings": [],
    }
    index: Dict[str, List[Dict[str, str]]] = {}

    root = cards_root(workdir)
    if root.exists():
        for path in sorted(root.glob("*.md")):
            identity, warning = _read_character_identity(path)
            if warning:
                result["warnings"].append(warning)
                continue
            if not identity:
                continue

            seen_values = set()
            values = [("name", str(identity["name"]))]
            values.extend(("alias", str(alias)) for alias in identity.get("aliases", []))
            for matched_on, matched_value in values:
                if not matched_value or matched_value in seen_values:
                    continue
                seen_values.add(matched_value)
                index.setdefault(matched_value, []).append(
                    _character_match_candidate(identity, matched_on, matched_value)
                )

    for query in queries:
        candidates = index.get(query, [])
        if not candidates:
            result["unresolved"].append({"input": query})
        elif len(candidates) == 1:
            result["matches"].append({"input": query, **candidates[0]})
        else:
            result["ambiguous"].append({"input": query, "candidates": candidates})

    result["ok"] = not result["unresolved"] and not result["ambiguous"]
    return result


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
    op = action.get("op")
    if op == "update":
        old_content = action.get("old_content")
        new_content = action.get("new_content")
        if not isinstance(old_content, str) or not old_content.strip():
            raise ValueError(f"Action {index} update requires old_content")
        if not isinstance(new_content, str) or not new_content.strip():
            raise ValueError(f"Action {index} update requires new_content")
        return new_content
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

        # For update actions: conflict detection + partial replacement
        final_planned: List[Tuple[Dict[str, Any], Path, str]] = []
        for action, path, content in planned:
            if action["op"] == "update" and path.exists():
                old_content = action.get("old_content", "")
                new_content = action.get("new_content", content)
                current_text = path.read_text(encoding="utf-8")
                try:
                    final_text = edit_replace(current_text, old_content, new_content)
                except ValueError:
                    raise ValueError(
                        f"Character card conflict: old_content not found in {path.stem} "
                        "(file may have changed since draft was generated)"
                    )
                final_planned.append((action, path, final_text))
            else:
                final_planned.append((action, path, content))

        # Staging: validate add actions can be written
        stage_root = ensure_cards_dir(workdir).parent / ".tmp_card_apply"
        if stage_root.exists():
            shutil.rmtree(stage_root)
        stage_root.mkdir(parents=True, exist_ok=True)
        try:
            for action, path, content in final_planned:
                if action["op"] == "add":
                    staged = stage_root / path.name
                    staged.write_text(content, encoding="utf-8")
        finally:
            shutil.rmtree(stage_root, ignore_errors=True)

        for action, path, content in final_planned:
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
