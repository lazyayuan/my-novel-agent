"""Trial finalize: real apply in isolated tmp area, auto-cleanup."""

from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
from pathlib import Path
from typing import Any, Dict, List

from my_novel_agent.novel_ledgers import (
    _check_ledger_conflict,
    locate_ledger,
    parse_chapter_id,
    validate_action,
    validate_add_action,
    validate_non_add_action,
)
from my_novel_agent.character_cards import (
    _validate_content,
    cards_root,
    parse_character_id,
)


def _validate_each_ledger_action(
    root: Path, chapter_id: str, actions: list
) -> List[str]:
    """Validate ledger actions one by one, collecting ALL errors (not just first)."""
    errors: List[str] = []
    try:
        parse_chapter_id(chapter_id)
    except ValueError as exc:
        errors.append(str(exc))
        return errors
    if not isinstance(actions, list):
        return ["actions must be a list"]
    for index, action in enumerate(actions):
        try:
            validate_action(action, index)
            op = action["op"]
            if op == "add":
                validate_add_action(action, index)
            else:
                ledger_type = validate_non_add_action(action, index)
                existing = locate_ledger(root, action["id"])
                if not existing:
                    errors.append(f"Action {index} references missing ledger: {action['id']}")
                    continue
                if existing.ledger_type != ledger_type:
                    errors.append(
                        f"Action {index} ledger type does not match stored ledger: {action['id']}"
                    )
                    continue
                if "old" in action and "new" in action:
                    _check_ledger_conflict(existing, action["old"], index)
        except ValueError as exc:
            errors.append(str(exc))
    return errors


def _validate_each_card_action(workdir: Path, actions: list) -> List[str]:
    """Validate card actions one by one, collecting ALL errors."""
    if not isinstance(actions, list):
        return ["actions must be a list"]
    exists: Dict[str, bool] = {}
    for p in sorted(cards_root(workdir).glob("*.md")):
        exists[parse_character_id(p.stem)] = True
    errors: List[str] = []
    for index, action in enumerate(actions):
        try:
            if not isinstance(action, dict):
                raise ValueError(f"Action {index} must be an object")
            op = action.get("op")
            if op not in {"add", "update"}:
                raise ValueError(f"Action {index} has invalid op: {op}")
            cid = parse_character_id(action.get("id"))
            _validate_content(action, index)
            present = bool(exists.get(cid))
            if op == "add" and present:
                raise ValueError(f"Action {index} add references existing card: {cid}")
            if op == "update" and not present:
                raise ValueError(f"Action {index} update references missing card: {cid}")
            exists[cid] = True  # allow same-batch add-then-update
        except ValueError as exc:
            errors.append(str(exc))
    return errors


def _snapshot_tree(root: Path) -> Dict[str, str]:
    """Walk a directory tree, return {relative_posix_path: sha256_hex}."""
    snapshot: Dict[str, str] = {}
    if not root.exists():
        return snapshot
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(root).as_posix()
        snapshot[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
    return snapshot


def _diff_snapshots(before: Dict[str, str], after: Dict[str, str], prefix: str) -> List[str]:
    """Compare two snapshot dicts, return [+/-/M] prefixed relative paths."""
    diff: List[str] = []
    all_keys = sorted(set(before) | set(after))
    for key in all_keys:
        in_before = key in before
        in_after = key in after
        if in_after and not in_before:
            diff.append(f"+ {prefix}/{key}")
        elif in_before and not in_after:
            diff.append(f"- {prefix}/{key}")
        elif before[key] != after[key]:
            diff.append(f"M {prefix}/{key}")
    return diff


def trial_apply(
    workdir: Path,
    ledger_root: Path,
    chapter_id: str,
    domain: str,
    actions: list,
) -> Dict[str, Any]:
    """Real apply in isolated tmp, return {ok, applied, created_ids, warnings, errors, file_diff}."""
    if domain not in ("ledger", "cards"):
        return {
            "ok": False, "applied": [], "created_ids": {}, "warnings": [],
            "errors": [f"Unknown domain: {domain}"], "file_diff": [],
        }
    if not isinstance(actions, list):
        return {
            "ok": False, "applied": [], "created_ids": {}, "warnings": [],
            "errors": ["actions must be a list"], "file_diff": [],
        }
    if not actions:
        return {
            "ok": True, "applied": [], "created_ids": {}, "warnings": [],
            "errors": [], "file_diff": [],
        }

    tmp = Path(tempfile.mkdtemp(prefix="novel_trial_"))
    try:
        # Phase 1: copy real trees to tmp
        tmp_ledgers = tmp / "ledgers"
        src_ledgers = Path(ledger_root).resolve()
        if src_ledgers.exists():
            shutil.copytree(src_ledgers, tmp_ledgers)
        else:
            tmp_ledgers.mkdir(parents=True)

        tmp_charbase = tmp / "characters" / "base"
        src_charbase = Path(workdir).resolve() / "characters" / "base"
        if src_charbase.exists():
            shutil.copytree(src_charbase, tmp_charbase, dirs_exist_ok=True)
        else:
            tmp_charbase.mkdir(parents=True)

        # Phase 2: per-action validation (aggregate ALL errors)
        if domain == "ledger":
            errors = _validate_each_ledger_action(tmp_ledgers, chapter_id, actions)
        else:
            errors = _validate_each_card_action(tmp, actions)

        if errors:
            return {
                "ok": False, "applied": [], "created_ids": {}, "warnings": [],
                "errors": errors, "file_diff": [],
            }

        # Phase 3: snapshot before real apply
        before_ledgers = _snapshot_tree(tmp_ledgers)
        before_chars = _snapshot_tree(tmp_charbase)

        # Phase 4: real apply
        if domain == "ledger":
            from my_novel_agent.novel_ledgers import update_ledgers
            result = update_ledgers(tmp_ledgers, chapter_id, actions)
        else:
            from my_novel_agent.character_cards import update_character_cards
            result = update_character_cards(tmp, chapter_id, actions)

        # Phase 5: file_diff (what apply would change in real workspace)
        after_ledgers = _snapshot_tree(tmp_ledgers)
        after_chars = _snapshot_tree(tmp_charbase)
        file_diff = _diff_snapshots(before_ledgers, after_ledgers, "ledgers") + \
                    _diff_snapshots(before_chars, after_chars, "characters/base")

        return {**result, "file_diff": file_diff}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# --- path matching for trial trigger ---

_TRIAL_TARGETS = {
    "planning/finalizations/ledger_actions.json": "ledger",
    "planning/finalizations/card_actions.json": "cards",
}


def read_finalization_chapter_id(workdir: Path) -> str:
    """Read chapter_id from planning/finalizations/finalization.json, default CH-000."""
    path = Path(workdir) / "planning" / "finalizations" / "finalization.json"
    if not path.exists():
        return "CH-000"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return str(data.get("chapter_id", "CH-000"))
    except (json.JSONDecodeError, OSError):
        return "CH-000"


# --- report formatting ---

_MAX_REPORT_CHARS = 2000


def format_trial_report(domain: str, chapter_id: str, report: Dict[str, Any]) -> str:
    """Format trial_apply report into compact Markdown for write_file return."""
    status = "PASS" if report.get("ok") else "FAIL"
    lines = [
        "",
        f"--- Trial Apply (domain={domain}, {chapter_id}) ---",
        f"status: {status}",
    ]

    # applied
    applied = report.get("applied", [])
    if applied:
        lines.append(f"applied: {applied}")

    # created_ids
    created_ids = report.get("created_ids", {})
    if created_ids:
        lines.append(f"created_ids: {created_ids}")

    # warnings
    warnings = report.get("warnings", [])
    if warnings:
        lines.append("warnings:")
        for w in warnings:
            lines.append(f"  - {w}")

    # errors (with truncation)
    errors = report.get("errors", [])
    if errors:
        lines.append("errors:")
        truncated = False
        remaining = 0
        budget = _MAX_REPORT_CHARS - 500  # reserve for header/footer/diff
        for i, e in enumerate(errors):
            entry = f"  - {e}"
            if budget - len(entry) < 0:
                truncated = True
                remaining = len(errors) - i
                break
            budget -= len(entry)
            lines.append(entry)
        if truncated:
            lines.append(f"  ... (truncated, {remaining} more)")

    # file_diff
    file_diff = report.get("file_diff", [])
    if file_diff:
        lines.append("file_diff:")
        budget = _MAX_REPORT_CHARS - sum(len(l) + 1 for l in lines) - 50
        truncated = False
        remaining = 0
        for i, d in enumerate(file_diff):
            entry = f"  {d}"
            if budget - len(entry) < 0:
                truncated = True
                remaining = len(file_diff) - i
                break
            budget -= len(entry)
            lines.append(entry)
        if truncated:
            lines.append(f"  ... (truncated, {remaining} more)")

    lines.append("----------------------------------------")
    return "\n".join(lines)
