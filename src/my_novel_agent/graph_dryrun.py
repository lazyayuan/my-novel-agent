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


def dryrun_graph_actions(store: Any, actions: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Execute graph actions in an explicit transaction without committing (auto-rollback).

    Args:
        store: NovelGraphStore instance
        actions: List of graph action dicts (same format as graph_actions.json)

    Returns:
        {"ok": True} if all actions passed, or
        {"ok": False, "errors": [str, ...], "affected_actions": int} with deduplicated root-cause errors.
    """
    session_kwargs = {"database": store.database} if store.database else {}
    with store.driver.session(**session_kwargs) as session:
        tx = session.begin_transaction()
        try:
            result = store.update_graph(actions, tx=tx)
        finally:
            tx.close()  # auto-rollback — never commit

    if result["ok"]:
        return {"ok": True}
    else:
        # 事务原子性：一个失败全部回滚，只报告根因错误，不逐 action 复制
        error_msgs = result["errors"] if result["errors"] else ["unknown error"]
        return {
            "ok": False,
            "errors": error_msgs,
            "affected_actions": len(actions),
        }
