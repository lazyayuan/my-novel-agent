from __future__ import annotations

import copy
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

import yaml

from novel_ledgers import parse_chapter_id


CHARACTER_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
REQUIRED_IDENTITY_FIELDS = ("id", "name", "role")
REQUIRED_SECTIONS = (
    "voice",
    "decision_rules",
    "dark_vectors",
    "relationships",
    "forbidden_voice",
    "evolution_history",
)

SECTION_ALIASES = {
    "voice": "voice",
    "decision rules": "decision_rules",
    "decision_rules": "decision_rules",
    "dark vectors": "dark_vectors",
    "dark_vectors": "dark_vectors",
    "relationship vectors": "relationships",
    "relationships": "relationships",
    "forbidden voice": "forbidden_voice",
    "forbidden_voice": "forbidden_voice",
    "evolution history": "evolution_history",
    "evolution_history": "evolution_history",
}

SECTION_TITLES = {
    "voice": "Voice",
    "decision_rules": "Decision Rules",
    "dark_vectors": "Dark Vectors",
    "relationships": "Relationships",
    "forbidden_voice": "Forbidden Voice",
    "evolution_history": "Evolution History",
}


@dataclass
class CharacterCard:
    path: Path
    front_matter: Dict[str, Any]
    sections: Dict[str, str]

    @property
    def character_id(self) -> str:
        return str(self.front_matter["id"])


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
    path = cards_root(workdir) / f"{normalized}.md"
    return path.resolve()


def split_front_matter(text: str) -> Tuple[str, str]:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise ValueError("Character card is missing front matter")
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            return "\n".join(lines[1:index]), "\n".join(lines[index + 1 :])
    raise ValueError("Character card front matter is not closed")


def normalize_section_name(name: str) -> str:
    lowered = str(name or "").strip().lower()
    if lowered in SECTION_ALIASES:
        return SECTION_ALIASES[lowered]
    return lowered.replace("-", "_").replace(" ", "_")


def parse_sections(body_text: str) -> Dict[str, str]:
    sections: Dict[str, List[str]] = {}
    current: Optional[str] = None
    for raw_line in body_text.splitlines():
        line = raw_line.rstrip()
        if line.startswith("## "):
            current = normalize_section_name(line[3:].strip())
            sections.setdefault(current, [])
            continue
        if current is not None:
            sections[current].append(line)
    parsed: Dict[str, str] = {}
    for name, values in sections.items():
        text = "\n".join(values).strip()
        if text:
            parsed[name] = text
    return parsed


def validate_front_matter(front_matter: Dict[str, Any], expected_id: Optional[str] = None) -> None:
    def has_value(value: Any) -> bool:
        return value is not None and str(value).strip() != ""

    missing = [field for field in REQUIRED_IDENTITY_FIELDS if not has_value(front_matter.get(field))]
    if missing:
        raise ValueError(f"Character card missing identity fields: {', '.join(missing)}")
    front_id = parse_character_id(str(front_matter["id"]))
    if expected_id and front_id != expected_id:
        raise ValueError(f"Character card id mismatch: expected {expected_id}, got {front_id}")


def validate_sections(sections: Dict[str, str]) -> None:
    missing = [name for name in REQUIRED_SECTIONS if not str(sections.get(name, "")).strip()]
    if missing:
        raise ValueError(f"Character card missing required sections: {', '.join(missing)}")


def load_character_card(workdir: Path, character_id: str) -> CharacterCard:
    cid = parse_character_id(character_id)
    path = card_path(workdir, cid)
    if not path.exists():
        raise ValueError(f"Character card not found: {cid}")
    front_matter_text, body_text = split_front_matter(path.read_text(encoding="utf-8"))
    front_matter = yaml.safe_load(front_matter_text) or {}
    if not isinstance(front_matter, dict):
        raise ValueError(f"Character card front matter must be an object: {cid}")
    validate_front_matter(front_matter, expected_id=cid)
    sections = parse_sections(body_text)
    validate_sections(sections)
    return CharacterCard(path=path, front_matter=front_matter, sections=sections)


def dump_character_card(card: CharacterCard) -> str:
    front_matter = copy.deepcopy(card.front_matter)
    yaml_text = yaml.safe_dump(front_matter, sort_keys=False, allow_unicode=True).strip()
    ordered_sections = list(REQUIRED_SECTIONS) + sorted(
        name for name in card.sections.keys() if name not in REQUIRED_SECTIONS
    )
    lines = ["---", yaml_text, "---", ""]
    for section_name in ordered_sections:
        content = str(card.sections.get(section_name, "")).strip()
        if not content:
            continue
        heading = SECTION_TITLES.get(section_name, section_name.replace("_", " ").title())
        lines.append(f"## {heading}")
        lines.append(content)
        lines.append("")
    return "\n".join(lines)


def write_character_card(card: CharacterCard) -> None:
    card.path.parent.mkdir(parents=True, exist_ok=True)
    card.path.write_text(dump_character_card(card), encoding="utf-8")


def _bullet_items(text: str) -> List[str]:
    items: List[str] = []
    for raw in str(text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("- "):
            items.append(line[2:].strip())
        elif line.startswith("* "):
            items.append(line[2:].strip())
        else:
            items.append(line)
    return items


def _bounded_text(text: str, max_chars: int = 2000) -> str:
    value = str(text or "").strip()
    if len(value) <= max_chars:
        return value
    return value[: max_chars - 15].rstrip() + "\n... (truncated)"


def _graph_slice_for_character(graph_context: str, character_id: str, character_name: str, max_lines: int = 16) -> str:
    lines = []
    needle_id = str(character_id).lower()
    needle_name = str(character_name).lower()
    for raw in str(graph_context or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        lowered = line.lower()
        if needle_id in lowered or (needle_name and needle_name in lowered):
            lines.append(line)
        if len(lines) >= max_lines:
            break
    if not lines:
        return "- No direct graph rows for this character in provided context."
    return "\n".join(f"- {line}" if not line.startswith("- ") else line for line in lines)


def _normalize_dark_activation(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    if not isinstance(value, list):
        raise ValueError("dark_vector_activation values must be string or list of strings")
    result: List[str] = []
    for item in value:
        text = str(item or "").strip()
        if text:
            result.append(text)
    return result


def _validate_dark_activation(card: CharacterCard, triggers: List[str]) -> None:
    if not triggers:
        return
    base_vectors = _bullet_items(card.sections.get("dark_vectors", ""))
    merged = "\n".join(base_vectors).lower()
    for trigger in triggers:
        if trigger.lower() not in merged:
            raise ValueError(f"Dark-vector trigger '{trigger}' is not defined in base dark_vectors for {card.character_id}")


def get_character_cards(
    workdir: Path,
    chapter_id: str,
    character_ids: Iterable[str],
    chapter_outline: str = "",
    ledger_brief: str = "",
    graph_context: str = "",
    dark_vector_activation: Optional[Dict[str, Any]] = None,
    include_dark_vectors: bool = True,
) -> str:
    parse_chapter_id(chapter_id)
    normalized_ids = [parse_character_id(character_id) for character_id in character_ids or []]
    if not normalized_ids:
        raise ValueError("character_ids is required")

    activation_map = dark_vector_activation or {}
    lines = [f"# Runtime Character Cards: {chapter_id}", ""]
    outline_block = _bounded_text(chapter_outline, 1800) or "- No chapter outline provided."
    ledger_block = _bounded_text(ledger_brief, 1800) or "- No ledger brief provided."
    graph_block = _bounded_text(graph_context, 1800)

    for character_id in normalized_ids:
        card = load_character_card(workdir, character_id)
        triggers = _normalize_dark_activation(activation_map.get(character_id))
        _validate_dark_activation(card, triggers)

        lines.append(f"## {card.character_id} | {card.front_matter.get('name')}")
        lines.append("")
        lines.append("### Identity")
        lines.append(f"- role: {card.front_matter.get('role')}")
        for key in sorted(card.front_matter.keys()):
            if key in {"id", "name", "role"}:
                continue
            lines.append(f"- {key}: {card.front_matter.get(key)}")
        lines.append("")

        lines.append("### Voice")
        lines.append(card.sections["voice"])
        lines.append("")

        lines.append("### Decision Rules")
        lines.append(card.sections["decision_rules"])
        lines.append("")

        lines.append("### Relationships")
        lines.append(card.sections["relationships"])
        lines.append("")

        lines.append("### Forbidden Voice")
        lines.append(card.sections["forbidden_voice"])
        lines.append("")

        lines.append(f"### Chapter Outline Context ({chapter_id})")
        lines.append(outline_block)
        lines.append("")

        lines.append("### Ledger Pressure")
        lines.append(ledger_block)
        lines.append("")

        lines.append("### Graph Context")
        if graph_block:
            lines.append(_graph_slice_for_character(graph_block, card.character_id, str(card.front_matter.get("name", ""))))
        else:
            lines.append("- No graph context provided.")
        lines.append("")

        if include_dark_vectors:
            lines.append("### Dark Vector Injection")
            lines.append("Base vectors:")
            lines.extend(f"- {item}" for item in _bullet_items(card.sections["dark_vectors"]))
            if triggers:
                lines.append("Activated triggers:")
                lines.extend(f"- {item}" for item in triggers)
            else:
                lines.append("Activated triggers:")
                lines.append("- none")
            lines.append(
                "Constraint: treat dark vectors as private motives, pressure responses, self-justifications, and subtext cues; never violate established facts or cognition locks."
            )
            lines.append("")

        lines.append("### Evolution History")
        lines.append(card.sections["evolution_history"])
        lines.append("")

    return "\n".join(lines).strip()


def _merge_sections(base_sections: Dict[str, str], updates: Optional[Dict[str, Any]]) -> Dict[str, str]:
    merged = dict(base_sections)
    for key, value in (updates or {}).items():
        normalized_key = normalize_section_name(key)
        merged[normalized_key] = str(value).strip()
    return merged


def _append_evolution(sections: Dict[str, str], chapter_id: str, note: str) -> Dict[str, str]:
    merged = dict(sections)
    entry = f"- {chapter_id}: {note.strip()}"
    current = str(merged.get("evolution_history", "")).strip()
    merged["evolution_history"] = f"{current}\n{entry}".strip() if current else entry
    return merged


def _plan_character_card_updates(
    workdir: Path,
    chapter_id: str,
    actions: List[Dict[str, Any]],
) -> List[Tuple[Dict[str, Any], CharacterCard]]:
    parse_chapter_id(chapter_id)
    if not isinstance(actions, list):
        raise ValueError("actions must be a list")
    ensure_cards_dir(workdir)

    live_cards: Dict[str, CharacterCard] = {}
    for path in sorted(cards_root(workdir).glob("*.md")):
        cid = parse_character_id(path.stem)
        live_cards[cid] = load_character_card(workdir, cid)

    planned_cards: Dict[str, CharacterCard] = dict(live_cards)
    planned: List[Tuple[Dict[str, Any], CharacterCard]] = []

    for index, action in enumerate(actions):
        if not isinstance(action, dict):
            raise ValueError(f"Action {index} must be an object")
        op = action.get("op")
        if op not in {"add", "update"}:
            raise ValueError(f"Action {index} has invalid op: {op}")
        cid = parse_character_id(action.get("id"))
        note = str(action.get("evolution_note") or action.get("note") or "").strip()
        if op == "add":
            if cid in planned_cards:
                raise ValueError(f"Action {index} add references existing card: {cid}")
            front_matter = dict(action.get("front_matter") or {})
            front_matter.setdefault("id", cid)
            front_matter.setdefault("name", action.get("name"))
            front_matter.setdefault("role", action.get("role"))
            validate_front_matter(front_matter, expected_id=cid)
            sections = _merge_sections({}, action.get("sections"))
            if not note:
                note = "base card created"
            sections = _append_evolution(sections, chapter_id, note)
            validate_sections(sections)
            card = CharacterCard(path=card_path(workdir, cid), front_matter=front_matter, sections=sections)
            planned_cards[cid] = card
            planned.append((action, card))
            continue

        if cid not in planned_cards:
            raise ValueError(f"Action {index} update references missing card: {cid}")
        current = planned_cards[cid]
        front_matter = dict(current.front_matter)
        incoming_front = action.get("front_matter") or {}
        if not isinstance(incoming_front, dict):
            raise ValueError(f"Action {index} front_matter must be an object")
        front_matter.update(incoming_front)
        front_matter["id"] = cid
        validate_front_matter(front_matter, expected_id=cid)
        sections = _merge_sections(current.sections, action.get("sections"))
        if not note:
            note = "card updated"
        sections = _append_evolution(sections, chapter_id, note)
        validate_sections(sections)
        card = CharacterCard(path=card_path(workdir, cid), front_matter=front_matter, sections=sections)
        planned_cards[cid] = card
        planned.append((action, card))

    return planned


def _summarize_plan(planned: List[Tuple[Dict[str, Any], CharacterCard]]) -> Dict[str, Any]:
    result = {"ok": True, "planned": [], "created_ids": {}, "warnings": [], "errors": []}
    for action, card in planned:
        op = str(action["op"])
        cid = card.character_id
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
            for _, card in planned:
                staged = stage_root / f"{card.character_id}.md"
                staged.write_text(dump_character_card(card), encoding="utf-8")
        finally:
            shutil.rmtree(stage_root, ignore_errors=True)

        for action, card in planned:
            write_character_card(card)
            op = str(action["op"])
            cid = card.character_id
            result["applied"].append(f"{op}:{cid}")
            if op == "add":
                result["created_ids"][str(len(result["created_ids"]))] = cid
        result["ok"] = True
        return result
    except Exception as exc:
        result["errors"].append(str(exc))
        return result
