#!/usr/bin/env python3
"""Fixed teammate role policy helpers for the novel pipeline."""

from __future__ import annotations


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
            "dryrun_graph_actions",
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
    "restart_teammate",
    "plan_approval",
    "idle",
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
