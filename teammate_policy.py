#!/usr/bin/env python3
"""Fixed teammate role policy helpers for the novel pipeline."""

from __future__ import annotations

import os
from pathlib import Path


_FIXED_TEAMMATE_POLICY = {
    "plan_agent": {
        "role": "planner",
        "prompt": "plan_agent",
        "tools": [
            "bash",
            "read_file",
            "write_file",
            "edit_file",
            "get_ledger_brief",
            "shift_story_date",
            "compare_story_time",
            "calculate",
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
        "write_roots": ["."],
    },
    "writer_agent": {
        "role": "writer",
        "prompt": "writer_agent",
        "tools": [
            "bash",
            "read_file",
            "write_file",
            "edit_file",
            "resolve_character_ids",
            "get_character_cards",
            "get_ledger_brief",
            "shift_story_date",
            "compare_story_time",
            "calculate",
            "ask_user",
            "task",
            "TodoWrite",
            "send_message",
            "claim_task",
            "task_update",
            "idle",
        ],
        "write_roots": ["chapters", "planning/finalizations"],
    },
    "graph_agent": {
        "role": "graph_agent",
        "prompt": "graph_agent",
        "tools": [
            "bash",
            "read_file",
            "write_file",
            "edit_file",
            "graph_read_cypher",
            "shift_story_date",
            "compare_story_time",
            "calculate",
            "ask_user",
            "resolve_character_ids",
            "get_ledger_brief",
            "task",
            "TodoWrite",
            "send_message",
            "claim_task",
            "task_update",
            "idle",
        ],
        "write_roots": ["planning/finalizations"],
    },
}

_LEAD_TOOL_NAMES = [
    "bash",
    "read_file",
    "get_ledger_brief",
    "shift_story_date",
    "compare_story_time",
    "calculate",
    "validate_timeline_order",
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


_GRAPH_DIRECT_APPLY_FALSE_VALUES = {"", "0", "false", "no", "off"}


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
    tools = [str(tool) for tool in policy.get("tools", [])]
    # graph_agent 条件性开放 update_graph
    if name == "graph_agent" and "update_graph" not in tools:
        val = os.environ.get("GRAPH_AGENT_DIRECT_APPLY", "").strip().lower()
        if val and val not in _GRAPH_DIRECT_APPLY_FALSE_VALUES:
            tools.append("update_graph")
    return tools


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
