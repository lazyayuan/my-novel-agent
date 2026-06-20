"""Dry-run tool for graph_agent — validates graph actions without committing."""

from typing import Any, Dict, List


def _action_id(action: dict) -> str:
    """Generate a human-readable ID for an action."""
    op = action.get("op", "?")
    if op == "upsert_node":
        node = action.get("node", {})
        return f"upsert_node:{node.get('kind', '?')}:{node.get('id', '?')}"
    elif op == "upsert_relationship":
        return f"upsert_relationship:{action.get('from_id', '?')}->{action.get('to_id', '?')}"
    elif op in ("replace_current_state", "record_belief", "record_info_gap", "link_ledger_ref"):
        subject = action.get("subject_id", action.get("holder_id", action.get("info_gap", {}).get("id", "?")))
        return f"{op}:{subject}"
    return op


def dryrun_graph_actions(store: Any, actions: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Execute graph actions in an explicit transaction without committing (auto-rollback).

    Args:
        store: NovelGraphStore instance
        actions: List of graph action dicts (same format as graph_actions.json)

    Returns:
        List of {"op": str, "ok": bool, "error": str (if failed)} per action.
    """
    session_kwargs = {"database": store.database} if store.database else {}
    with store.driver.session(**session_kwargs) as session:
        tx = session.begin_transaction()
        try:
            result = store.update_graph(actions, tx=tx)
        finally:
            tx.close()  # auto-rollback — never commit

    # Build per-action report from the aggregated result
    if result["ok"]:
        return [{"op": _action_id(action), "ok": True} for action in actions]
    else:
        # Validation failed — report failure for all actions
        error_msg = result["errors"][0] if result["errors"] else "unknown error"
        return [{"op": _action_id(action), "ok": False, "error": error_msg} for action in actions]
