from __future__ import annotations

import json
import re
from dataclasses import dataclass


GRAPH_EVIDENCE_TOOLS: set[str] = set()  # legacy; graph evidence now flows via send_message to graph_agent


def _is_graph_evidence(tool_name: str, tool_input: dict) -> bool:
    """Check if a tool call is a graph evidence query (send_message to graph_agent)."""
    if tool_name == "send_message" and str(tool_input.get("to", "")) == "graph_agent":
        return True
    return tool_name in GRAPH_EVIDENCE_TOOLS
STORY_SOURCE_TOOLS = {"get_ledger_brief", "get_character_cards"}
COORDINATION_TOOLS = {
    "TodoWrite",
    "ask_user",
    "task_list",
    "task_get",
    "task_create",
    "task_update",
    "claim_task",
    "read_inbox",
    "send_message",
    "broadcast",
    "shutdown_request",
    "plan_approval",
}
READ_FILE_TOOL = "read_file"
TRUNCATE_CHARS = 50


@dataclass
class CompactionDecision:
    tier: int
    projected_ratio: float | None
    estimated_input_tokens: int
    context_window: int | None


@dataclass
class CompactionResult:
    messages: list
    changed: bool
    tier: int
    stats: dict
    error: str | None = None


def decide_compaction_from_estimate(estimate: dict, *, context_window: int | None) -> CompactionDecision:
    input_estimate = int((estimate or {}).get("input_estimate") or 0)
    projected_ratio = (estimate or {}).get("projected_ratio")
    if not isinstance(context_window, int) or context_window <= 0:
        projected_ratio = None
    elif not isinstance(projected_ratio, (int, float)):
        projected_ratio = None

    tier = 0
    if projected_ratio is not None:
        if projected_ratio >= 0.95:
            tier = 3
        elif projected_ratio >= 0.80:
            tier = 2
        elif projected_ratio >= 0.60:
            tier = 1
    return CompactionDecision(
        tier=tier,
        projected_ratio=float(projected_ratio) if projected_ratio is not None else None,
        estimated_input_tokens=input_estimate,
        context_window=context_window if isinstance(context_window, int) and context_window > 0 else None,
    )


def rule_compact_messages(
    messages: list,
    *,
    tier: int,
    protected_tail_messages: int = 8,
    protected_tail_input_tokens: int = 12000,
) -> CompactionResult:
    if int(tier or 0) <= 0 or not messages:
        return CompactionResult(
            messages=list(messages or []),
            changed=False,
            tier=max(0, int(tier or 0)),
            stats={"protected_messages": len(messages or [])},
        )

    safe_tier = min(2, max(0, int(tier or 0)))
    protected_start = _find_protected_tail_start(
        list(messages),
        min_count=max(1, int(protected_tail_messages or 1)),
        min_tokens=max(0, int(protected_tail_input_tokens or 0)),
    )
    tool_meta = _collect_tool_metadata(messages)
    updated_messages = list(messages)
    stats = {
        "protected_messages": len(messages) - protected_start,
        "read_file_compacted": 0,
        "story_source_compacted": 0,
        "graph_evidence_preserved": 0,
        "coordination_state_preserved": 0,
        "assistant_compacted": 0,
        "noncritical_tool_result_compacted": 0,
    }
    changed = False

    for idx in range(protected_start):
        compacted_message, message_changed, message_stats = _compact_message(
            messages[idx],
            tier=safe_tier,
            tool_meta=tool_meta,
        )
        if message_changed:
            updated_messages[idx] = compacted_message
            changed = True
        for key, value in message_stats.items():
            stats[key] = int(stats.get(key) or 0) + int(value or 0)

    return CompactionResult(
        messages=updated_messages,
        changed=changed,
        tier=safe_tier,
        stats=stats,
    )


def split_messages_for_summary(
    messages: list,
    *,
    protected_tail_messages: int = 8,
    protected_tail_input_tokens: int = 12000,
) -> tuple[list, list, int]:
    safe_messages = list(messages or [])
    protected_start = _find_protected_tail_start(
        safe_messages,
        min_count=max(1, int(protected_tail_messages or 1)),
        min_tokens=max(0, int(protected_tail_input_tokens or 0)),
    )
    return safe_messages[:protected_start], safe_messages[protected_start:], protected_start


def extract_summary_text(text: str) -> str:
    raw = str(text or "").strip()
    match = re.search(r"<summary>(.*?)</summary>", raw, flags=re.DOTALL | re.IGNORECASE)
    if match:
        return match.group(1).strip()
    return raw


def shrink_summary_delta(messages: list) -> list:
    safe_messages = list(messages or [])
    if len(safe_messages) <= 1:
        return safe_messages
    tool_meta = _collect_tool_metadata(safe_messages)
    keep_indices = set()
    for index, message in enumerate(safe_messages):
        if _is_priority_summary_message(message, tool_meta):
            keep_indices.add(index)
            if _message_is_tool_result(message) and index > 0 and _message_has_tool_use(safe_messages[index - 1]):
                keep_indices.add(index - 1)
    reduced = [safe_messages[index] for index in sorted(keep_indices)]
    trailing_count = max(1, len(safe_messages) // 2)
    trailing_start = max(0, len(safe_messages) - trailing_count)
    for index in range(trailing_start, len(safe_messages)):
        if index in keep_indices:
            continue
        reduced.append(safe_messages[index])
    if not reduced:
        reduced = safe_messages[-trailing_count:]
    return reduced


def _compact_message(message: dict, *, tier: int, tool_meta: dict) -> tuple[dict, bool, dict]:
    stats = {
        "read_file_compacted": 0,
        "story_source_compacted": 0,
        "graph_evidence_preserved": 0,
        "coordination_state_preserved": 0,
        "assistant_compacted": 0,
        "noncritical_tool_result_compacted": 0,
    }
    role = str((message or {}).get("role") or "")
    content = (message or {}).get("content")

    if role == "assistant":
        if _message_has_tool_use(message):
            return message, False, stats
        if tier < 2:
            return message, False, stats
        assistant_text = _assistant_text_content(content)
        if assistant_text is None:
            return message, False, stats
        truncated = _truncate_text(assistant_text)
        if truncated == assistant_text:
            return message, False, stats
        stats["assistant_compacted"] = 1
        return _replace_message_content(message, _assistant_replacement_content(content, truncated)), True, stats

    if role != "user" or not isinstance(content, list):
        return message, False, stats

    changed = False
    new_parts = list(content)
    for index, part in enumerate(content):
        if _part_type(part) != "tool_result":
            continue
        if _part_is_error(part):
            continue
        tool_use_id = _part_value(part, "tool_use_id")
        tool_name = str((tool_meta.get(tool_use_id) or {}).get("name") or "")
        tool_input = dict((tool_meta.get(tool_use_id) or {}).get("input") or {})
        original_text = str(_part_value(part, "content") or "")
        new_text = None
        if _is_graph_evidence(tool_name, tool_input):
            stats["graph_evidence_preserved"] += 1
            continue
        if tool_name in COORDINATION_TOOLS:
            stats["coordination_state_preserved"] += 1
            continue
        if tool_name == READ_FILE_TOOL:
            new_text = _read_file_placeholder(tool_input, original_text)
            stats["read_file_compacted"] += 1
        elif tool_name in STORY_SOURCE_TOOLS:
            new_text = _story_source_placeholder(tool_name, tool_input)
            stats["story_source_compacted"] += 1
        elif tier >= 2:
            new_text = _truncate_text(original_text)
            if new_text != original_text:
                stats["noncritical_tool_result_compacted"] += 1
        if new_text is None or new_text == original_text:
            continue
        new_parts[index] = _replace_part_content(part, new_text)
        changed = True

    if not changed:
        return message, False, stats
    return _replace_message_content(message, new_parts), True, stats


def _find_protected_tail_start(messages: list, *, min_count: int, min_tokens: int) -> int:
    if not messages:
        return 0
    count = 0
    token_total = 0
    start = len(messages)
    while start > 0 and (count < min_count or token_total < min_tokens):
        start -= 1
        count += 1
        token_total += _estimate_message_tokens(messages[start])
    while start > 0 and _message_is_tool_result(messages[start]) and _message_has_tool_use(messages[start - 1]):
        start -= 1
    return start


def _collect_tool_metadata(messages: list) -> dict:
    tool_meta = {}
    for message in messages:
        if not _message_has_tool_use(message):
            continue
        for block in _content_as_list((message or {}).get("content")):
            if _block_type(block) != "tool_use":
                continue
            block_id = _block_value(block, "id")
            if not block_id:
                continue
            tool_meta[str(block_id)] = {
                "name": str(_block_value(block, "name") or ""),
                "input": dict(_block_value(block, "input") or {}),
            }
    return tool_meta


def _assistant_text_content(content) -> str | None:
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return None
    texts = []
    for block in content:
        if _block_type(block) != "text":
            return None
        texts.append(str(_block_value(block, "text") or ""))
    return "".join(texts)


def _assistant_replacement_content(original_content, text: str):
    if isinstance(original_content, str):
        return text
    if isinstance(original_content, list):
        return [{"type": "text", "text": text}]
    return text


def _replace_message_content(message: dict, content) -> dict:
    new_message = dict(message)
    new_message["content"] = content
    return new_message


def _replace_part_content(part, content: str) -> dict:
    data = dict(part) if isinstance(part, dict) else {
        "type": _part_type(part),
        "tool_use_id": _part_value(part, "tool_use_id"),
        "content": _part_value(part, "content"),
    }
    data["content"] = content
    return data


def _message_has_tool_use(message: dict) -> bool:
    if str((message or {}).get("role") or "") != "assistant":
        return False
    return any(_block_type(block) == "tool_use" for block in _content_as_list((message or {}).get("content")))


def _message_is_tool_result(message: dict) -> bool:
    if str((message or {}).get("role") or "") != "user":
        return False
    return any(_part_type(part) == "tool_result" for part in _content_as_list((message or {}).get("content")))


def _content_as_list(content) -> list:
    return content if isinstance(content, list) else []


def _block_type(block) -> str:
    return str(_block_value(block, "type") or "")


def _part_type(part) -> str:
    return str(_part_value(part, "type") or "")


def _block_value(block, key: str):
    if isinstance(block, dict):
        return block.get(key)
    return getattr(block, key, None)


def _part_value(part, key: str):
    if isinstance(part, dict):
        return part.get(key)
    return getattr(part, key, None)


def _part_is_error(part) -> bool:
    if bool(_part_value(part, "is_error")):
        return True
    text = str(_part_value(part, "content") or "")
    return text.startswith("Tool blocked by PreToolUse hook:") or text.startswith("Error:")


def _read_file_placeholder(tool_input: dict, content: str) -> str:
    path = str(tool_input.get("path") or "?")
    return f"[read_file compacted: path={path}, chars={len(str(content or ''))}; reread if exact text is needed]"


def _story_source_placeholder(tool_name: str, tool_input: dict) -> str:
    if tool_name == "get_ledger_brief":
        chapter = str(tool_input.get("current_chapter") or "?")
        ledger_types = tool_input.get("ledger_types")
        if isinstance(ledger_types, list) and ledger_types:
            ledger_type_text = ",".join(str(item) for item in ledger_types)
        else:
            ledger_type_text = "all"
        include_locked = "true" if bool(tool_input.get("include_locked", True)) else "false"
        return (
            "[ledger_brief compacted: "
            f"current_chapter={chapter}, ledger_types={ledger_type_text}, "
            f"include_locked={include_locked}; "
            "rerun get_ledger_brief if needed]"
        )
    if tool_name == "get_character_cards":
        character_ids = tool_input.get("character_ids") or []
        if isinstance(character_ids, list):
            character_text = ",".join(str(item) for item in character_ids)
        else:
            character_text = str(character_ids)
        return (
            "[character_cards compacted: "
            f"character_ids={character_text}; rerun get_character_cards if needed]"
        )
    return "[story_source compacted; rerun the original tool if needed]"


def _truncate_text(text: str) -> str:
    raw = str(text or "")
    if len(raw) <= TRUNCATE_CHARS:
        return raw
    return raw[:TRUNCATE_CHARS] + f"... [truncated; original_chars={len(raw)}]"


def _estimate_message_tokens(message) -> int:
    return max(1, len(_stable_json_text(message)) // 4)


def _stable_json_text(value) -> str:
    try:
        return json.dumps(value, ensure_ascii=False, default=str, sort_keys=True)
    except Exception:
        return str(value)


def _is_priority_summary_message(message: dict, tool_meta: dict) -> bool:
    role = str((message or {}).get("role") or "")
    content = (message or {}).get("content")
    if role == "user" and not isinstance(content, list):
        return True
    if role == "assistant" and _message_has_tool_use(message):
        for block in _content_as_list(content):
            if _block_type(block) != "tool_use":
                continue
            name = str(_block_value(block, "name") or "")
            block_input = dict(_block_value(block, "input") or {})
            if _is_graph_evidence(name, block_input) or name in COORDINATION_TOOLS:
                return True
        return False
    if role == "user" and isinstance(content, list):
        for part in content:
            if _part_type(part) != "tool_result":
                continue
            tool_id = _part_value(part, "tool_use_id")
            tool_entry = tool_meta.get(tool_id) or {}
            tool_name = str(tool_entry.get("name") or "")
            tool_input = dict(tool_entry.get("input") or {})
            if _is_graph_evidence(tool_name, tool_input) or tool_name in COORDINATION_TOOLS:
                return True
    return False
