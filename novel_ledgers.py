from __future__ import annotations

import copy
import json
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

import yaml

LEDGER_TYPES = ("desire", "cost", "info_gap")
LEDGER_STATES = ("active", "locked", "archived")
TYPE_TO_PREFIX = {"desire": "DES", "cost": "COST", "info_gap": "INFO"}
PREFIX_TO_TYPE = {prefix: ledger_type for ledger_type, prefix in TYPE_TO_PREFIX.items()}
DEFAULT_EXPOSURE_POLICY = {
    "can_use": True,
    "can_reveal": True,
    "can_intensify": True,
    "can_transform": True,
}
ARCHIVE_ALLOWED = {
    "desire": {"repaid", "revealed", "expired", "transformed", "merged", "invalidated"},
    "cost": {"collected", "revealed", "expired", "transformed", "merged", "invalidated"},
    "info_gap": {"revealed", "expired", "transformed", "merged", "invalidated"},
}
WEAK_COST_REASON_HINTS = ("不安", "以后", "可能", "暂时", "感觉", "也许", "似乎", "未来")
CHAPTER_RE = re.compile(r"^CH-(\d+)$")
UPDATABLE_LEDGER_FIELDS = {"title", "note", "graph_refs", "linked", "exposure_policy", "usage", "taboo"}
SECTION_HEADINGS = {
    "操盘备注": "note",
    "可用方式": "usage",
    "禁忌": "taboo",
    "操盘记录": "records",
}


@dataclass
class LedgerRecord:
    path: Path
    ledger_type: str
    status: str
    front_matter: Dict[str, Any]
    title: str
    note: str
    usage: List[str]
    taboo: List[str]
    records: List[str]

    @property
    def ledger_id(self) -> str:
        return str(self.front_matter["id"])


def ensure_ledger_dirs(root: Path) -> None:
    for ledger_type in LEDGER_TYPES:
        for status in LEDGER_STATES:
            (root / ledger_type / status).mkdir(parents=True, exist_ok=True)


def parse_chapter_id(chapter_id: str) -> int:
    match = CHAPTER_RE.match(str(chapter_id).strip())
    if not match:
        raise ValueError(f"Invalid chapter id: {chapter_id}")
    return int(match.group(1))


def normalize_ledger_types(ledger_types: Optional[Iterable[str]]) -> List[str]:
    if ledger_types is None:
        return list(LEDGER_TYPES)
    normalized = []
    for ledger_type in ledger_types:
        if ledger_type not in LEDGER_TYPES:
            raise ValueError(f"Unknown ledger type: {ledger_type}")
        normalized.append(ledger_type)
    return normalized


def infer_ledger_type_from_id(ledger_id: str) -> str:
    prefix = str(ledger_id).split("-", 1)[0]
    ledger_type = PREFIX_TO_TYPE.get(prefix)
    if not ledger_type:
        raise ValueError(f"Unknown ledger id prefix: {ledger_id}")
    return ledger_type


def split_front_matter(text: str) -> Tuple[str, str]:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise ValueError("Ledger file is missing front matter")
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            return "\n".join(lines[1:index]), "\n".join(lines[index + 1 :])
    raise ValueError("Ledger file front matter is not closed")


def parse_body_sections(body_text: str) -> Tuple[str, str, List[str], List[str], List[str]]:
    title = ""
    sections = {"note": [], "usage": [], "taboo": [], "records": []}
    current = None
    for raw_line in body_text.splitlines():
        line = raw_line.rstrip()
        if line.startswith("# "):
            title = line[2:].strip()
            current = None
            continue
        if line.startswith("## "):
            current = SECTION_HEADINGS.get(line[3:].strip())
            continue
        if current:
            sections[current].append(line)

    def as_text(lines: List[str]) -> str:
        stripped = [line for line in lines]
        return "\n".join(stripped).strip()

    def as_list(lines: List[str]) -> List[str]:
        values = []
        for line in lines:
            item = line.strip()
            if not item:
                continue
            if item.startswith("- "):
                item = item[2:].strip()
            elif item.startswith("* "):
                item = item[2:].strip()
            values.append(item)
        return values

    return title, as_text(sections["note"]), as_list(sections["usage"]), as_list(sections["taboo"]), as_list(sections["records"])


def validate_front_matter(front_matter: Dict[str, Any], ledger_type: str) -> None:
    required = {"id", "created_chapter", "last_touched_chapter", "graph_refs", "linked", "exposure_policy"}
    missing = sorted(required - set(front_matter.keys()))
    if missing:
        raise ValueError(f"Ledger is missing front matter fields: {', '.join(missing)}")
    parse_chapter_id(str(front_matter["created_chapter"]))
    parse_chapter_id(str(front_matter["last_touched_chapter"]))
    expected = TYPE_TO_PREFIX[ledger_type]
    ledger_id = str(front_matter["id"])
    if not ledger_id.startswith(f"{expected}-"):
        raise ValueError(f"Ledger id {ledger_id} does not match ledger type {ledger_type}")
    if not isinstance(front_matter["graph_refs"], list):
        raise ValueError("graph_refs must be a list")
    if not isinstance(front_matter["linked"], dict):
        raise ValueError("linked must be an object")
    policy = front_matter["exposure_policy"]
    if not isinstance(policy, dict):
        raise ValueError("exposure_policy must be an object")
    for key in DEFAULT_EXPOSURE_POLICY:
        if key not in policy or not isinstance(policy[key], bool):
            raise ValueError(f"exposure_policy.{key} must be a boolean")


def load_ledger(path: Path) -> LedgerRecord:
    parts = path.relative_to(path.parents[2]).parts
    ledger_type, status = parts[0], parts[1]
    if ledger_type not in LEDGER_TYPES or status not in LEDGER_STATES:
        raise ValueError(f"Unexpected ledger path: {path}")
    front_matter_text, body_text = split_front_matter(path.read_text(encoding="utf-8"))
    front_matter = yaml.safe_load(front_matter_text) or {}
    validate_front_matter(front_matter, ledger_type)
    title, note, usage, taboo, records = parse_body_sections(body_text)
    return LedgerRecord(
        path=path,
        ledger_type=ledger_type,
        status=status,
        front_matter=front_matter,
        title=title,
        note=note,
        usage=usage,
        taboo=taboo,
        records=records,
    )


def dump_ledger(record: LedgerRecord) -> str:
    front_matter = copy.deepcopy(record.front_matter)
    front_matter["exposure_policy"] = merge_exposure_policy(front_matter.get("exposure_policy"))
    yaml_text = yaml.safe_dump(front_matter, sort_keys=False, allow_unicode=True).strip()
    usage_block = "\n".join(f"- {item}" for item in record.usage)
    taboo_block = "\n".join(f"- {item}" for item in record.taboo)
    records_block = "\n".join(f"- {item}" for item in record.records)
    parts = [
        "---",
        yaml_text,
        "---",
        "",
        f"# {record.title}",
        "",
        "## 操盘备注",
        record.note.strip(),
        "",
        "## 可用方式",
        usage_block,
        "",
        "## 禁忌",
        taboo_block,
        "",
        "## 操盘记录",
        records_block,
        "",
    ]
    return "\n".join(parts)


def write_ledger(record: LedgerRecord) -> None:
    record.path.parent.mkdir(parents=True, exist_ok=True)
    record.path.write_text(dump_ledger(record), encoding="utf-8")


def merge_exposure_policy(policy: Optional[Dict[str, Any]]) -> Dict[str, bool]:
    merged = dict(DEFAULT_EXPOSURE_POLICY)
    if isinstance(policy, dict):
        for key in DEFAULT_EXPOSURE_POLICY:
            if key in policy:
                merged[key] = bool(policy[key])
    return merged


def flatten_linked(linked: Dict[str, Any]) -> List[str]:
    values: List[str] = []
    for value in linked.values():
        if isinstance(value, list):
            values.extend(str(item) for item in value)
        elif value:
            values.append(str(value))
    return values


def format_linked(linked: Dict[str, Any]) -> str:
    values = flatten_linked(linked)
    return ", ".join(values) if values else "-"


def chapter_diff(start: str, end: str) -> int:
    return parse_chapter_id(end) - parse_chapter_id(start)


def ledger_sort_key(record: LedgerRecord, current_chapter: str) -> Tuple[int, int, str]:
    idle = chapter_diff(str(record.front_matter["last_touched_chapter"]), current_chapter)
    age = chapter_diff(str(record.front_matter["created_chapter"]), current_chapter)
    return (-idle, -age, record.ledger_id)


def ledger_title(ledger_type: str) -> str:
    return {"desire": "Desire", "cost": "Cost", "info_gap": "Info Gap"}[ledger_type]


def list_ledgers(
    root: Path,
    ledger_types: Optional[Iterable[str]] = None,
    states: Optional[Iterable[str]] = None,
    create_dirs: bool = True,
) -> List[LedgerRecord]:
    if create_dirs:
        ensure_ledger_dirs(root)
    selected_types = normalize_ledger_types(ledger_types)
    selected_states = list(states) if states is not None else list(LEDGER_STATES)
    records: List[LedgerRecord] = []
    for ledger_type in selected_types:
        for status in selected_states:
            if status not in LEDGER_STATES:
                raise ValueError(f"Unknown ledger state: {status}")
            status_dir = root / ledger_type / status
            if not status_dir.exists():
                continue
            for path in sorted(status_dir.glob("*.md")):
                records.append(load_ledger(path))
    return records


def collect_fuse_warnings(records: List[LedgerRecord], current_chapter: str) -> List[str]:
    warnings: List[str] = []
    for ledger_type in LEDGER_TYPES:
        active_count = sum(1 for record in records if record.ledger_type == ledger_type and record.status == "active")
        if active_count > 7:
            warnings.append(
                f"Warning: active {ledger_type} ledgers exceed threshold (count={active_count}); next chapter should reduce pressure."
            )

    for record in records:
        if record.status == "archived":
            continue
        idle = chapter_diff(str(record.front_matter["last_touched_chapter"]), current_chapter)
        threshold = 5 if record.ledger_type == "desire" else 8
        if idle > threshold:
            warnings.append(
                f"Warning: {record.ledger_id} has been idle for {idle} chapters and should be handled soon."
            )
    return warnings


def format_brief_item(record: LedgerRecord, current_chapter: str) -> List[str]:
    age = chapter_diff(str(record.front_matter["created_chapter"]), current_chapter)
    idle = chapter_diff(str(record.front_matter["last_touched_chapter"]), current_chapter)
    usage = " / ".join(record.usage) if record.usage else "-"
    taboo = " / ".join(record.taboo) if record.taboo else "-"
    policy = ", ".join(
        f"{key}={str(value).lower()}" for key, value in merge_exposure_policy(record.front_matter.get("exposure_policy")).items()
    )
    graph_refs = ", ".join(str(ref) for ref in record.front_matter.get("graph_refs", [])) or "-"
    lines = [
        f"- {record.ledger_id}｜{record.title}",
        f"  - use: {usage}",
        f"  - taboo: {taboo}",
        f"  - linked: {format_linked(record.front_matter.get('linked', {}))}",
        f"  - exposure_policy: {policy}",
        f"  - age: {age} chapters",
        f"  - idle: {idle} chapters",
        f"  - graph_refs: {graph_refs}",
    ]
    return lines


def get_ledger_brief(
    root: Path,
    current_chapter: str,
    ledger_types: Optional[Iterable[str]] = None,
    include_locked: bool = True,
    max_items_per_type: int = 10,
) -> str:
    parse_chapter_id(current_chapter)
    states = ["active", "locked"] if include_locked else ["active"]
    records = list_ledgers(root, ledger_types=ledger_types, states=states)
    warnings = collect_fuse_warnings(records, current_chapter)
    lines = ["# Ledger Brief", ""]
    if warnings:
        lines.append("## Warnings")
        lines.extend(f"- {warning}" for warning in warnings)
        lines.append("")
    if not records:
        lines.append("No ledgers.")
        return "\n".join(lines).strip()

    selected_types = normalize_ledger_types(ledger_types)
    for ledger_type in selected_types:
        for status in states:
            section_records = [record for record in records if record.ledger_type == ledger_type and record.status == status]
            if not section_records:
                continue
            section_records = sorted(section_records, key=lambda record: ledger_sort_key(record, current_chapter))
            lines.append(f"## {ledger_title(ledger_type)} / {status.capitalize()}")
            lines.append("")
            for record in section_records[:max_items_per_type]:
                lines.extend(format_brief_item(record, current_chapter))
                lines.append("")
    return "\n".join(lines).strip()


def next_ledger_id(root: Path, ledger_type: str, create_dirs: bool = True) -> str:
    highest = 0
    for record in list_ledgers(root, ledger_types=[ledger_type], create_dirs=create_dirs):
        try:
            highest = max(highest, int(record.ledger_id.split("-", 1)[1]))
        except (IndexError, ValueError):
            continue
    return f"{TYPE_TO_PREFIX[ledger_type]}-{highest + 1:03d}"


def ledger_path(root: Path, ledger_type: str, status: str, ledger_id: str) -> Path:
    return root / ledger_type / status / f"{ledger_id}.md"


def locate_ledger(root: Path, ledger_id: str) -> Optional[LedgerRecord]:
    ledger_type = infer_ledger_type_from_id(ledger_id)
    for status in LEDGER_STATES:
        path = ledger_path(root, ledger_type, status, ledger_id)
        if path.exists():
            return load_ledger(path)
    return None


def make_history_entry(chapter_id: str, action: Dict[str, Any], ledger_id: str) -> str:
    op = action["op"]
    if op == "add":
        return f"{chapter_id}：创建。{action['note']}"
    if op == "update":
        note = action.get("note", "updated")
        return f"{chapter_id}：{note}"
    if op == "archive":
        return f"{chapter_id}：归档（{action['archive_reason']}）。{action['reason']}"
    if op == "lock":
        return f"{chapter_id}：锁定。{action['reason']}"
    if op == "unlock":
        return f"{chapter_id}：解锁。{action['reason']}"
    return f"{chapter_id}：更新 {ledger_id}"


def apply_optional_updates(record: LedgerRecord, action: Dict[str, Any]) -> None:
    if action.get("title"):
        record.title = str(action["title"])
    if "note" in action and action["note"] is not None:
        record.note = str(action["note"])
    if "graph_refs" in action and action["graph_refs"] is not None:
        record.front_matter["graph_refs"] = list(action["graph_refs"])
    if "linked" in action and action["linked"] is not None:
        record.front_matter["linked"] = dict(action["linked"])
    if "exposure_policy" in action and action["exposure_policy"] is not None:
        record.front_matter["exposure_policy"] = merge_exposure_policy(action["exposure_policy"])
    if "usage" in action and action["usage"] is not None:
        record.usage = [str(item) for item in action["usage"]]
    if "taboo" in action and action["taboo"] is not None:
        record.taboo = [str(item) for item in action["taboo"]]


def _check_ledger_conflict(existing: LedgerRecord, old: Dict[str, Any], index: int) -> None:
    """Compare old dict against current disk values; raise ValueError on any mismatch."""
    if not old:
        raise ValueError(f"Action {index} stale: unable to verify old values (injection failed)")
    disk_values = {
        "title": existing.title,
        "note": existing.note,
        "graph_refs": list(existing.front_matter.get("graph_refs", [])),
        "linked": dict(existing.front_matter.get("linked", {})),
        "exposure_policy": merge_exposure_policy(existing.front_matter.get("exposure_policy")),
        "usage": list(existing.usage),
        "taboo": list(existing.taboo),
    }
    for field in UPDATABLE_LEDGER_FIELDS:
        if field not in old:
            continue
        current = disk_values.get(field)
        expected = old[field]
        if field == "exposure_policy":
            expected = merge_exposure_policy(expected)
        if expected != current:
            raise ValueError(f"Action {index} stale: {field} changed since draft was generated")


def validate_action(action: Dict[str, Any], index: int) -> None:
    if not isinstance(action, dict):
        raise ValueError(f"Action {index} must be an object")
    op = action.get("op")
    if op not in {"add", "update", "archive", "lock", "unlock"}:
        raise ValueError(f"Action {index} has invalid op: {op}")


def validate_add_action(action: Dict[str, Any], index: int) -> None:
    for field in ("ledger", "title", "graph_refs", "note"):
        if not action.get(field):
            raise ValueError(f"Action {index} add is missing required field: {field}")
    if action["ledger"] not in LEDGER_TYPES:
        raise ValueError(f"Action {index} add has unknown ledger type: {action['ledger']}")
    if not isinstance(action["graph_refs"], list):
        raise ValueError(f"Action {index} add graph_refs must be a list")


def validate_non_add_action(action: Dict[str, Any], index: int) -> str:
    ledger_id = action.get("id")
    if not ledger_id:
        raise ValueError(f"Action {index} {action['op']} requires id")
    inferred_type = infer_ledger_type_from_id(ledger_id)
    provided_type = action.get("ledger")
    if provided_type and provided_type != inferred_type:
        raise ValueError(f"Action {index} ledger type does not match id {ledger_id}")
    if action["op"] == "update":
        if "new" in action:
            # New old/new format: validate new is a dict
            if not isinstance(action["new"], dict):
                raise ValueError(f"Action {index} update new must be an object")
        else:
            # Legacy format: require note
            if not action.get("note"):
                raise ValueError(f"Action {index} update requires note")
    if action["op"] == "archive":
        if not action.get("archive_reason"):
            raise ValueError(f"Action {index} archive requires archive_reason")
        if not action.get("reason"):
            raise ValueError(f"Action {index} archive requires reason")
        if action["archive_reason"] not in ARCHIVE_ALLOWED[inferred_type]:
            raise ValueError(f"Action {index} archive_reason {action['archive_reason']} is invalid for {inferred_type}")
    if action["op"] in {"lock", "unlock"} and not action.get("reason"):
        raise ValueError(f"Action {index} {action['op']} requires reason")
    return inferred_type


def collect_domain_warnings(actions: List[Dict[str, Any]]) -> List[str]:
    warnings: List[str] = []
    has_add = any(action["op"] == "add" for action in actions)
    for action in actions:
        ledger_type = action.get("ledger") or infer_ledger_type_from_id(action["id"])
        if action["op"] == "archive" and ledger_type == "desire" and not has_add:
            warnings.append(
                f"Warning: archiving {action['id']} without a new ledger in the same batch may reduce follow-reading traction."
            )
        if action["op"] == "archive" and ledger_type == "cost":
            reason = str(action.get("reason", ""))
            if len(reason.strip()) < 6 or any(hint in reason for hint in WEAK_COST_REASON_HINTS):
                warnings.append(
                    f"Warning: archive reason for {action['id']} may not show a concrete cost payment."
                )
        if action["op"] == "archive" and ledger_type == "info_gap" and action.get("archive_reason") == "transformed" and not has_add:
            warnings.append(
                f"Warning: transformed info gap {action['id']} should usually create a new related ledger in the same batch."
            )
    return warnings


def _plan_ledger_updates(root: Path, chapter_id: str, actions: List[Dict[str, Any]]) -> List[Tuple[Dict[str, Any], LedgerRecord, str]]:
    parse_chapter_id(chapter_id)
    if not isinstance(actions, list):
        raise ValueError("actions must be a list")

    planned: List[Tuple[Dict[str, Any], LedgerRecord, str]] = []
    reserved: Dict[str, int] = {}
    for index, action in enumerate(actions):
        validate_action(action, index)
        op = action["op"]
        if op == "add":
            validate_add_action(action, index)
            ledger_type = action["ledger"]
            next_id = next_ledger_id(root, ledger_type, create_dirs=False)
            if ledger_type in reserved:
                next_number = reserved[ledger_type] + 1
                next_id = f"{TYPE_TO_PREFIX[ledger_type]}-{next_number:03d}"
                reserved[ledger_type] = next_number
            else:
                reserved[ledger_type] = int(next_id.split("-", 1)[1])
            record = LedgerRecord(
                path=ledger_path(root, ledger_type, "active", next_id),
                ledger_type=ledger_type,
                status="active",
                front_matter={
                    "id": next_id,
                    "created_chapter": chapter_id,
                    "last_touched_chapter": chapter_id,
                    "graph_refs": list(action["graph_refs"]),
                    "linked": dict(action.get("linked") or {}),
                    "exposure_policy": merge_exposure_policy(action.get("exposure_policy")),
                },
                title=str(action["title"]),
                note=str(action["note"]),
                usage=[str(item) for item in action.get("usage") or []],
                taboo=[str(item) for item in action.get("taboo") or []],
                records=[make_history_entry(chapter_id, action, next_id)],
            )
            planned.append((action, record, next_id))
            continue

        ledger_type = validate_non_add_action(action, index)
        existing = locate_ledger(root, action["id"])
        if not existing:
            raise ValueError(f"Action {index} references missing ledger: {action['id']}")
        if existing.ledger_type != ledger_type:
            raise ValueError(f"Action {index} ledger type does not match stored ledger: {action['id']}")

        # Conflict detection for old/new format
        has_old_new = "old" in action and "new" in action
        if has_old_new:
            _check_ledger_conflict(existing, action["old"], index)
            effective_action = {k: v for k, v in action.items() if k not in ("old", "new")}
            effective_action.update(action["new"])
        else:
            effective_action = action

        record = LedgerRecord(
            path=existing.path,
            ledger_type=existing.ledger_type,
            status=existing.status,
            front_matter=copy.deepcopy(existing.front_matter),
            title=existing.title,
            note=existing.note,
            usage=list(existing.usage),
            taboo=list(existing.taboo),
            records=list(existing.records),
        )
        apply_optional_updates(record, effective_action)
        record.front_matter["last_touched_chapter"] = chapter_id
        record.records.append(make_history_entry(chapter_id, effective_action, existing.ledger_id))
        if op == "archive":
            record.status = "archived"
            record.path = ledger_path(root, record.ledger_type, "archived", record.ledger_id)
        elif op == "lock":
            record.status = "locked"
            record.path = ledger_path(root, record.ledger_type, "locked", record.ledger_id)
        elif op == "unlock":
            record.status = "active"
            record.path = ledger_path(root, record.ledger_type, "active", record.ledger_id)
        planned.append((action, record, record.ledger_id))
    return planned


def _records_after_plan(root: Path, planned: List[Tuple[Dict[str, Any], LedgerRecord, str]]) -> List[LedgerRecord]:
    records_by_id = {
        record.ledger_id: record
        for record in list_ledgers(root, states=["active", "locked", "archived"], create_dirs=False)
    }
    for _, record, ledger_id in planned:
        records_by_id[ledger_id] = record
    return list(records_by_id.values())


def _summarize_plan(
    root: Path,
    chapter_id: str,
    actions: List[Dict[str, Any]],
    planned: List[Tuple[Dict[str, Any], LedgerRecord, str]],
) -> Dict[str, Any]:
    result = {"ok": True, "planned": [], "created_ids": {}, "warnings": [], "errors": []}
    for action, _, ledger_id in planned:
        result["planned"].append(f"{action['op']}:{ledger_id}")
        if action["op"] == "add":
            result["created_ids"][str(len(result["created_ids"]))] = ledger_id
    current_records = _records_after_plan(root, planned)
    result["warnings"].extend(collect_fuse_warnings(current_records, chapter_id))
    result["warnings"].extend(collect_domain_warnings(actions))
    return result


def validate_ledger_updates(root: Path, chapter_id: str, actions: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Validate and preview ledger updates without writing ledger files."""
    try:
        planned = _plan_ledger_updates(root, chapter_id, actions)
        return _summarize_plan(root, chapter_id, actions, planned)
    except Exception as exc:
        return {"ok": False, "planned": [], "created_ids": {}, "warnings": [], "errors": [str(exc)]}


def update_ledgers(root: Path, chapter_id: str, actions: List[Dict[str, Any]]) -> Dict[str, Any]:
    ensure_ledger_dirs(root)
    result = {"ok": False, "applied": [], "created_ids": {}, "warnings": [], "errors": []}
    try:
        planned = _plan_ledger_updates(root, chapter_id, actions)

        temp_root = root / ".tmp_ledger_apply"
        if temp_root.exists():
            shutil.rmtree(temp_root)
        temp_root.mkdir(parents=True, exist_ok=True)

        try:
            # Write staged copies first to ensure content is renderable before mutating live files.
            for _, record, ledger_id in planned:
                staged_path = temp_root / f"{ledger_id}.md"
                staged_path.write_text(dump_ledger(record), encoding="utf-8")
        finally:
            shutil.rmtree(temp_root, ignore_errors=True)

        for action, record, ledger_id in planned:
            if action["op"] != "add":
                current = locate_ledger(root, ledger_id)
                if current and current.path != record.path and current.path.exists():
                    current.path.unlink()
            write_ledger(record)
            result["applied"].append(f"{action['op']}:{ledger_id}")
            if action["op"] == "add":
                result["created_ids"][str(len(result["created_ids"]))] = ledger_id

        current_records = _records_after_plan(root, planned)
        result["warnings"].extend(collect_fuse_warnings(current_records, chapter_id))
        result["warnings"].extend(collect_domain_warnings(actions))
        result["ok"] = True
        return result
    except Exception as exc:
        result["errors"].append(str(exc))
        return result
