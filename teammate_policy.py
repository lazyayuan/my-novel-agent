#!/usr/bin/env python3
"""Fixed teammate role policy helpers for the novel pipeline."""

from __future__ import annotations

from pathlib import Path


_FIXED_TEAMMATE_POLICY = {
    "plan_agent": {
        "role": "planner",
        "prompt": "plan_agent",
        "tools": [
            "read_file",
            "write_file",
            "get_outline_brief",
            "get_ledger_brief",
            "shift_story_date",
            "compare_story_time",
            "calculate",
            "ask_graph_explorer",
            "ask_user",
            "resolve_character_ids",
            "get_character_cards",
            "task",
            "TodoWrite",
            "send_message",
            "claim_task",
            "task_update",
            "idle",
        ],
        "write_roots": ["planning/outlines/chapters", "planning/outlines/volumes"],
    },
    "writer_agent": {
        "role": "writer",
        "prompt": "writer_agent",
        "tools": [
            "read_file",
            "write_file",
            "get_outline_brief",
            "resolve_character_ids",
            "get_character_cards",
            "shift_story_date",
            "compare_story_time",
            "calculate",
            "ask_graph_explorer",
            "ask_user",
            "task",
            "TodoWrite",
            "send_message",
            "claim_task",
            "task_update",
            "idle",
        ],
        "write_roots": ["chapters"],
    },
    "finalize_agent": {
        "role": "finalizer",
        "prompt": "finalize_agent",
        "tools": [
            "read_file",
            "write_ledger_finalization_draft",
            "write_character_card_finalization_draft",
            "write_graph_finalization_draft",
            "get_ledger_brief",
            "shift_story_date",
            "compare_story_time",
            "calculate",
            "validate_timeline_order",
            "ask_graph_explorer",
            "ask_user",
            "resolve_character_ids",
            "task",
            "TodoWrite",
            "send_message",
            "claim_task",
            "task_update",
            "idle",
        ],
        "write_roots": [],
    },
}

_LEAD_TOOL_NAMES = [
    "read_file",
    "get_ledger_brief",
    "get_outline_brief",
    "shift_story_date",
    "compare_story_time",
    "calculate",
    "validate_timeline_order",
    "ask_graph_explorer",
    "ask_user",
    "resolve_character_ids",
    "get_character_cards",
    "TodoWrite",
    "load_skill",
    "task_create",
    "task_get",
    "task_update",
    "task_list",
    "list_teammates",
    "send_message",
    "read_inbox",
    "broadcast",
    "shutdown_request",
    "plan_approval",
]


def lead_tool_names() -> list[str]:
    return list(_LEAD_TOOL_NAMES)


def fixed_teammate_names() -> tuple[str, ...]:
    return tuple(_FIXED_TEAMMATE_POLICY.keys())


def is_fixed_teammate(name: str) -> bool:
    return str(name) in _FIXED_TEAMMATE_POLICY


def fixed_teammate_role(name: str) -> str:
    policy = _FIXED_TEAMMATE_POLICY.get(str(name), {})
    return str(policy.get("role", ""))


def fixed_teammate_prompt(name: str) -> str:
    policy = _FIXED_TEAMMATE_POLICY.get(str(name), {})
    return str(policy.get("prompt", ""))


def fixed_teammate_tool_names(name: str) -> list[str]:
    policy = _FIXED_TEAMMATE_POLICY.get(str(name), {})
    tools = policy.get("tools", [])
    return [str(tool) for tool in tools]


def fixed_teammate_write_roots(name: str) -> list[str]:
    policy = _FIXED_TEAMMATE_POLICY.get(str(name), {})
    roots = policy.get("write_roots", [])
    return [str(root) for root in roots]


def is_pending_unblocked(task: dict) -> bool:
    if str(task.get("status", "")).strip().lower() != "pending":
        return False
    blocked = task.get("blockedBy") or []
    return len(blocked) == 0


def can_auto_claim_task(teammate_name: str, task: dict) -> bool:
    if not is_pending_unblocked(task):
        return False
    owner = str(task.get("owner") or "").strip()
    if is_fixed_teammate(teammate_name):
        return owner == teammate_name
    return owner == ""


def can_claim_task(teammate_name: str, task: dict, allow_ownerless_non_fixed: bool = True) -> bool:
    if not is_pending_unblocked(task):
        return False
    owner = str(task.get("owner") or "").strip()
    if owner:
        return owner == teammate_name
    if is_fixed_teammate(teammate_name):
        return False
    return allow_ownerless_non_fixed


def can_update_task(teammate_name: str, task: dict) -> bool:
    owner = str(task.get("owner") or "").strip()
    return owner == str(teammate_name)


def can_write_path(teammate_name: str, target_path: Path, workspace_root: Path) -> bool:
    if not is_fixed_teammate(teammate_name):
        return True

    roots = fixed_teammate_write_roots(teammate_name)
    if not roots:
        return False

    relative = target_path.resolve().relative_to(workspace_root.resolve())
    for root in roots:
        try:
            relative.relative_to(Path(root))
            return True
        except ValueError:
            continue
    return False
