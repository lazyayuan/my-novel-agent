"""REPL slash-command handlers, extracted from novel_agent.py.

Each handler receives a ``ReplCtx`` that holds references to all module-level
runtime objects.  Handlers are plain functions – no classes, no registry.
"""
from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional


# ---------------------------------------------------------------------------
# ReplCtx – typed bag of module-level runtime objects
# ---------------------------------------------------------------------------

@dataclass
class ReplCtx:
    """Shared context for REPL command handlers."""

    # Mutable – written back to novel_agent after dispatch
    model: list          # [model_id: str]
    current_focus: list  # [focus_name: str]

    # Read-only references (set once at init, may be refreshed)
    model_runtime: Any
    novel_workspace: Any
    logger: Any          # RuntimeLogger | None
    session_store: Any   # SessionStore | None
    memory_runtime: Any
    team: Any
    bus: Any
    task_mgr: Any
    mcp_runtime: Any
    skills: Any
    finalization: Any
    progress: Any
    focusable_agents: set = field(default_factory=set)
    workdir: Path = field(default_factory=Path.cwd)
    ledger_root: Path = field(default_factory=lambda: Path.cwd() / "ledgers")


# ---------------------------------------------------------------------------
# Helper functions (only called by REPL handlers)
# ---------------------------------------------------------------------------

def _relative_workdir_path(ctx: ReplCtx, path: Path) -> str:
    try:
        return str(Path(path).relative_to(ctx.workdir))
    except Exception:
        return str(path)


def _render_session_current(ctx: ReplCtx) -> str:
    import my_novel_agent.novel_agent as _na
    if ctx.logger is None:
        return "session: (not started)"
    lines = [
        f"session_id: {ctx.logger.session_id}",
        f"log_file: {_relative_workdir_path(ctx, ctx.logger.log_path) if ctx.logger.log_path else '(none)'}",
        f"openviking_session_id: {getattr(ctx.memory_runtime, 'session_id', '') or ctx.logger.session_id}",
    ]
    if ctx.memory_runtime is not None:
        lines.append(f"memory_enabled: {'on' if ctx.memory_runtime.enabled else 'off'}")
        lines.append(f"memory_ready: {'yes' if ctx.memory_runtime.ready else 'no'}")
    return "\n".join(lines)


def _render_session_list(ctx: ReplCtx) -> str:
    import my_novel_agent.novel_agent as _na
    items = _na.list_session_logs(ctx.workdir)
    if not items:
        return "(no sessions)"
    name_map: dict = {}
    if ctx.session_store is not None:
        for s in ctx.session_store.list_sessions():
            name_map[s["session_id"]] = s.get("name", "")
    lines = []
    for item in items:
        marker = "*" if item.get("is_current") else " "
        sid = item["session_id"]
        name = name_map.get(sid, "")
        name_suffix = f" — {name}" if name else ""
        lines.append(f"{marker} {sid}{name_suffix}")
    return "\n".join(lines)


def _render_memory_status(ctx: ReplCtx) -> str:
    import my_novel_agent.novel_agent as _na
    if ctx.memory_runtime is None:
        return "OpenViking memory runtime unavailable."
    if getattr(ctx.memory_runtime, "last_commit", {}).get("task_id"):
        task_result = ctx.memory_runtime.refresh_commit_status()
        if task_result.get("ok"):
            _na.log_event(
                "openviking_commit_status",
                "memory",
                {
                    "session_id": getattr(ctx.memory_runtime, "session_id", ""),
                    "reason": "status_poll",
                    **dict(task_result.get("result") or {}),
                },
            )
        elif task_result.get("error"):
            _na._log_openviking_error(
                "task_status",
                task_result.get("error"),
                session_id=getattr(ctx.memory_runtime, "session_id", ""),
            )
    return ctx.memory_runtime.render_status()


def _render_pending_questions() -> str:
    import my_novel_agent.novel_agent as _na
    return _na.USER_QUESTIONS.render_pending()


def _current_session_id(ctx: ReplCtx) -> str:
    return ctx.logger.session_id if ctx.logger is not None else ""


def _current_log_path(ctx: ReplCtx):
    return ctx.logger.log_path if ctx.logger is not None else None


# ---------------------------------------------------------------------------
# REPL handler functions
# ---------------------------------------------------------------------------

def handle_root_commands(ctx: ReplCtx, cmd: str, query: str, history: list) -> Optional[str]:
    import my_novel_agent.novel_agent as _na

    if cmd == "/":
        output = _na.render_repl_command_help()
        _na.safe_print_text(output)
        _na.log_event("repl_command", "repl", {"command": "/", "output": output})
        return "continue"

    if cmd.strip() in ("/setup", "/model setup"):
        print("[setup] 模型配置", flush=True)
        base_url = os.getenv("ANTHROPIC_BASE_URL", "")
        api_key = os.getenv("ANTHROPIC_API_KEY", "")
        if not base_url or not api_key:
            print("[x] 缺少 ANTHROPIC_BASE_URL 或 ANTHROPIC_API_KEY，请先配置 .env。", flush=True)
            return "continue"
        print("正在从 API 获取可用模型列表...", flush=True)
        result = _na.ModelRuntime.fetch_models_from_api(base_url, api_key)
        if isinstance(result, str):
            print(f"[x] {result}", flush=True)
            return "continue"
        model_ids = result
        print(f"可用模型（共 {len(model_ids)} 个）：", flush=True)
        for i, mid in enumerate(model_ids, 1):
            print(f"  {i}. {mid}", flush=True)
        try:
            choice = input("请输入模型编号（或直接输入模型 ID）: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("已取消。", flush=True)
            return "continue"
        if not choice:
            print("已取消。", flush=True)
            return "continue"
        if choice.isdigit():
            idx = int(choice)
            if idx < 1 or idx > len(model_ids):
                print(f"[x] 无效编号，请输入 1-{len(model_ids)}。", flush=True)
                return "continue"
            selected_model = model_ids[idx - 1]
        else:
            selected_model = choice
        print(f"已选择: {selected_model}", flush=True)
        msg = ctx.model_runtime.save_model_from_setup(selected_model)
        ctx.model[0] = ctx.model_runtime.active_model_id()
        print(msg, flush=True)
        print("提示：运行 /novel new 初始化小说后，图谱 project_id 会自动配置。", flush=True)
        _na.log_event("repl_command", "repl", {"command": "/setup", "model": selected_model})
        return "continue"

    if cmd.startswith("/model"):
        ok, output = _na.execute_model_command(ctx.model_runtime, cmd)
        _na.safe_print_text(output)
        _na.log_event(
            "repl_command" if ok else "repl_command_error",
            "repl",
            {
                "command": cmd,
                "ok": ok,
                "output": output,
                "active_model": _na.current_model_id(),
            },
        )
        return "continue"

    if cmd == "/compact":
        if history:
            print("[manual compact via /compact]")
            try:
                history[:] = _na.auto_compact(history)
            except Exception as exc:
                _na.safe_print_text(f"/compact failed: {exc}")
        _na.log_event("repl_command", "repl", {"command": "/compact", "history_len": len(history)})
        return "continue"

    return None


def handle_novel_workspace_commands(ctx: ReplCtx, cmd: str, _query: str, _history: list) -> Optional[str]:
    import my_novel_agent.novel_agent as _na

    if cmd == "/novel status":
        output = ctx.novel_workspace.render_status()
        _na.safe_print_text(output)
        _na.log_event("repl_command", "novel_workspace", {"command": "/novel status", "output": output})
        return "continue"

    if cmd == "/novel list":
        output = ctx.novel_workspace.render_archive_list()
        _na.safe_print_text(output)
        _na.log_event("repl_command", "novel_workspace", {"command": "/novel list", "output": output})
        return "continue"

    if cmd.startswith("/novel new"):
        raw = cmd.removeprefix("/novel new").strip()
        project_id = ""
        name = raw
        if "--pid" in raw:
            parts = raw.split("--pid", 1)
            name = parts[0].strip()
            project_id = parts[1].strip()
        _na._memory_flush_before_replace("novel_new", _history)
        try:
            result = ctx.novel_workspace.start_new_novel(
                name=name,
                project_id=project_id,
                current_session_id=_current_session_id(ctx),
                current_log_path=_current_log_path(ctx),
            )
            active = result["active"]
            _na.safe_print_text(
                f"New novel ready: {active['name']}\n"
                f"graph_project_id={active['graph_project_id']}\n"
                "Current workspace was archived and cleared. Restart the novel agent process to continue."
            )
            _na.log_event(
                "repl_command",
                "novel_workspace",
                {
                    "command": "/novel new",
                    "name": active.get("name"),
                    "graph_project_id": active.get("graph_project_id"),
                    "archive_id": (result.get("archived_current") or {}).get("archive_id"),
                },
            )
            _na.log_event("session_end", "repl", {"reason": "novel_new", "archive_id": (result.get("archived_current") or {}).get("archive_id")})
            return "break"
        except _na.NovelWorkspaceError as exc:
            _na.safe_print_text(f"Novel workspace error: {exc}")
            _na.log_event("repl_command_error", "novel_workspace", {"command": "/novel new", "error": str(exc)})
            return "continue"

    if cmd.startswith("/novel restore"):
        parts = cmd.split(maxsplit=2)
        if len(parts) != 3:
            output = "Usage: /novel restore <archive-id>"
            _na.safe_print_text(output)
            _na.log_event("repl_command_error", "novel_workspace", {"command": "/novel restore", "error": "invalid_usage"})
            return "continue"
        _na._memory_flush_before_replace("novel_restore", _history)
        try:
            result = ctx.novel_workspace.restore_archive(
                parts[2],
                current_session_id=_current_session_id(ctx),
                current_log_path=_current_log_path(ctx),
            )
            active = result["active"]
            _na.safe_print_text(
                f"Archive restored: {parts[2]}\n"
                f"name={active['name']} graph_project_id={active['graph_project_id']}\n"
                "Current workspace was archived before restore. Restart the novel agent process to continue."
            )
            _na.log_event(
                "repl_command",
                "novel_workspace",
                {
                    "command": "/novel restore",
                    "archive_id": parts[2],
                    "name": active.get("name"),
                    "graph_project_id": active.get("graph_project_id"),
                    "pre_restore_archive_id": (result.get("pre_restore_archive") or {}).get("archive_id"),
                },
            )
            _na.log_event("session_end", "repl", {"reason": "novel_restore", "archive_id": parts[2]})
            return "break"
        except _na.NovelWorkspaceError as exc:
            _na.safe_print_text(f"Novel workspace error: {exc}")
            _na.log_event("repl_command_error", "novel_workspace", {"command": "/novel restore", "error": str(exc)})
            return "continue"

    return None


def handle_session_commands(ctx: ReplCtx, cmd: str, _query: str, history: list) -> Optional[str]:
    import my_novel_agent.novel_agent as _na

    if cmd == "/session current":
        output = _render_session_current(ctx)
        _na.safe_print_text(output)
        _na.log_event("repl_command", "repl", {"command": "/session current", "output": output})
        return "continue"

    if cmd == "/session list":
        output = _render_session_list(ctx)
        _na.safe_print_text(output)
        _na.log_event("repl_command", "repl", {"command": "/session list", "output": output})
        return "continue"

    if cmd.startswith("/session show"):
        parts = cmd.split(maxsplit=2)
        if len(parts) != 3:
            output = "Usage: /session show <session-id>"
            _na.safe_print_text(output)
            _na.log_event("repl_command_error", "repl", {"command": "/session show", "error": "invalid_usage"})
            return "continue"
        try:
            output = _na.render_session_view(ctx.workdir, parts[2])
            _na.safe_print_text(output)
            _na.log_event(
                "repl_command",
                "repl",
                {"command": "/session show", "session_id": parts[2], "output": output},
            )
        except Exception as exc:
            _na.safe_print_text(str(exc))
            _na.log_event(
                "repl_command_error",
                "repl",
                {"command": "/session show", "session_id": parts[2], "error": str(exc)},
            )
        return "continue"

    if cmd.startswith("/session switch"):
        parts = cmd.split(maxsplit=2)
        if len(parts) != 3:
            _na.safe_print_text("Usage: /session switch <session-id>")
            _na.log_event("repl_command_error", "repl", {"command": "/session switch", "error": "invalid_usage"})
            return "continue"
        target_id = parts[2].strip()
        target_history, target_meta = ctx.session_store.load(target_id)
        if target_meta is None:
            _na.safe_print_text(f"会话 {target_id} 不存在。")
            _na.log_event("repl_command_error", "repl", {"command": "/session switch", "error": "not_found"})
            return "continue"
        old_id = ctx.logger.session_id
        if history:
            ctx.session_store.append_messages(old_id, [])
        ctx.session_store.update_meta(old_id, last_active_at=_na.datetime.now(_na._CST).isoformat(timespec="seconds"))
        _na._memory_flush_before_replace("session_switch", history)
        history.clear()
        history.extend(target_history)
        if ctx.memory_runtime is not None:
            ctx.memory_runtime.reset_cursor(history)
        _na._start_repl_session(session_id=target_id)
        restart_results = []
        for name in _na.fixed_teammate_names():
            result = ctx.team.restart_teammate(name)
            restart_results.append(result)
        _na.safe_print_text(f"[team] {'; '.join(restart_results)}")
        _na.log_event("teammates_restarted_on_switch", "team", {"results": restart_results})
        _na._replay_history(history) if history else None
        _na.safe_print_text(f"[session] 已切换到会话 {target_id} ({target_meta.get('name', '?')}) — {len(history)} 条消息")
        _na.log_event("session_switch", "repl", {"from": old_id, "to": target_id, "history_len": len(history)})
        return "continue"

    if cmd == "/session new":
        _na._memory_flush_before_replace("session_new", history)
        _na.log_event("session_end", "repl", {"reason": "session_new"})
        ctx.session_store.update_meta(ctx.logger.session_id, last_active_at=_na.datetime.now(_na._CST).isoformat(timespec="seconds"))
        history.clear()
        if ctx.memory_runtime is not None:
            ctx.memory_runtime.reset_cursor(history)
        _na._start_repl_session()
        ctx.session_store.create(ctx.logger.session_id, name="(新会话)", model=_na.current_model_id())
        team_restart_result = ctx.team.restart_fixed_teammates()
        _na.safe_print_text(f"[team] {team_restart_result}")
        _na.log_event("teammates_restarted", "team", {"result": team_restart_result})
        output = _render_session_current(ctx)
        _na.safe_print_text(output)
        _na.log_event("repl_command", "repl", {"command": "/session new", "output": output})
        return "continue"

    return None


def handle_memory_commands(ctx: ReplCtx, cmd: str, _query: str, _history: list) -> Optional[str]:
    import my_novel_agent.novel_agent as _na

    if cmd == "/memory status":
        output = _render_memory_status(ctx)
        _na.safe_print_text(output)
        _na.log_event("repl_command", "repl", {"command": "/memory status", "output": output})
        return "continue"

    if cmd == "/memory commit":
        result = _na._request_openviking_commit("manual", allow_disabled=True, messages=_history)
        if result.get("ok"):
            output = json.dumps(result.get("result") or {}, ensure_ascii=False, indent=2)
        else:
            output = str(result.get("error") or result.get("skipped") or "memory commit skipped")
        _na.safe_print_text(output)
        _na.log_event("repl_command", "repl", {"command": "/memory commit", "output": output})
        return "continue"

    if cmd == "/memory on":
        if ctx.memory_runtime is not None:
            ctx.memory_runtime.set_enabled(True)
            if not ctx.memory_runtime.ready and ctx.logger is not None:
                retry = ctx.memory_runtime.start_session(ctx.logger.session_id)
                if retry.get("ok"):
                    _na.log_event(
                        "openviking_session_ready",
                        "memory",
                        {
                            "session_id": ctx.logger.session_id,
                            "path": getattr(ctx.memory_runtime, "path", ""),
                        },
                    )
                elif retry.get("error"):
                    _na._log_openviking_error(
                        "session_ready",
                        retry.get("error"),
                        session_id=ctx.logger.session_id,
                        path=getattr(ctx.memory_runtime, "path", ""),
                    )
        output = _render_memory_status(ctx)
        _na.safe_print_text(output)
        _na.log_event("repl_command", "repl", {"command": "/memory on", "output": output})
        return "continue"

    if cmd == "/memory off":
        if ctx.memory_runtime is not None:
            ctx.memory_runtime.set_enabled(False)
        output = _render_memory_status(ctx)
        _na.safe_print_text(output)
        _na.log_event("repl_command", "repl", {"command": "/memory off", "output": output})
        return "continue"

    return None


def handle_questions_commands(ctx: ReplCtx, cmd: str, _query: str, _history: list) -> Optional[str]:
    import my_novel_agent.novel_agent as _na

    if cmd == "/questions":
        output = _render_pending_questions()
        _na.safe_print_text(output)
        _na.log_event("repl_command", "repl", {"command": "/questions", "output": output})
        return "continue"

    if cmd.startswith("/answer"):
        parts = cmd.split(maxsplit=2)
        if len(parts) != 3:
            output = "Usage: /answer <question_id> <answer>"
            _na.safe_print_text(output)
            _na.log_event("repl_command_error", "repl", {"command": "/answer", "error": "invalid_usage"})
            return "continue"
        result = _na._submit_pending_answer(parts[2], question_id=parts[1], source="slash_answer")
        output = _na._answer_result_text(result)
        _na.safe_print_text(output)
        _na.log_event(
            "repl_command" if bool(result.get("ok")) else "repl_command_error",
            "repl",
            {"command": "/answer", "question_id": parts[1], "output": output},
        )
        return "continue"

    return None


def handle_runtime_commands(ctx: ReplCtx, cmd: str, _query: str, _history: list) -> Optional[str]:
    import my_novel_agent.novel_agent as _na

    if cmd == "/mcp status":
        output = ctx.mcp_runtime.render_status()
        _na.safe_print_text(output)
        _na.log_event("repl_command", "repl", {"command": "/mcp status", "output": output})
        return "continue"

    if cmd == "/tasks":
        task_output = ctx.task_mgr.list_all()
        print(task_output)
        _na.log_event("repl_command", "repl", {"command": "/tasks", "output": task_output})
        return "continue"

    if cmd == "/team":
        team_output = ctx.team.list_all()
        print(team_output)
        _na.log_event("repl_command", "repl", {"command": "/team", "output": team_output})
        return "continue"

    if cmd == "/inbox":
        inbox_output = json.dumps(ctx.bus.read_inbox("lead_agent"), indent=2, ensure_ascii=False)
        print(inbox_output)
        _na.log_event("repl_command", "repl", {"command": "/inbox", "output": inbox_output})
        return "continue"

    return None


def handle_finalization_commands(ctx: ReplCtx, cmd: str, _query: str, _history: list) -> Optional[str]:
    import my_novel_agent.novel_agent as _na

    if cmd == "/finalize_apply" or cmd.startswith("/finalize_apply "):
        parts = cmd.split()
        if len(parts) != 1:
            print("Usage: /finalize_apply")
            _na.log_event("repl_command_error", "chapter_finalization", {"command": "/finalize_apply", "error": "invalid_usage"})
            return "continue"
        if not ctx.finalization.has_pending_actions():
            _na.safe_print_text("无待落盘内容")
            return "continue"
        plan = ctx.finalization.load_plan()
        chapter_id = plan.get("chapter_id", "UNKNOWN") if plan else "UNKNOWN"
        ledger_apply = lambda cid, ops: _na.apply_ledger_updates(ctx.ledger_root, cid, ops)
        card_apply = lambda cid, ops: _na.apply_character_card_updates(ctx.workdir, cid, ops)
        results = {}
        for domain in ("ledger", "cards", "graph"):
            r = ctx.finalization.apply_all(domain, ledger_apply=ledger_apply, card_apply=card_apply, graph_apply=_na.apply_graph_actions)
            results[domain] = r
        ctx.finalization.clear_all()
        lines = []
        for domain, r in results.items():
            status = "ok" if r["ok"] else "failed"
            lines.append(f"  {domain}: {status} (applied={len(r.get('applied', []))}, errors={len(r.get('errors', []))})")
            for err in r.get("errors", []):
                lines.append(f"    - {err}")
        _na.safe_print_text("finalize_apply 结果:\n" + "\n".join(lines))
        _na.log_event("finalize_apply", "chapter_finalization", {"chapter_id": chapter_id, "results": {k: {"ok": v["ok"]} for k, v in results.items()}})
        return "continue"

    return None


def handle_checkpoint_commands(ctx: ReplCtx, cmd: str, _query: str, _history: list) -> Optional[str]:
    import my_novel_agent.novel_agent as _na

    if not cmd.startswith("/checkpoint"):
        return None

    parts = cmd.split(maxsplit=2)
    subcmd = parts[1] if len(parts) > 1 else ""
    args = parts[2] if len(parts) > 2 else ""

    manager = _na.CheckpointManager(workdir=ctx.workdir)

    try:
        from my_novel_agent.novel_graph import NovelGraphStore
        graph_store = NovelGraphStore.from_env()
        manager.set_graph_store(graph_store)
    except Exception:
        pass

    if subcmd == "create":
        if not args:
            _na.safe_print_text("错误：请提供检查点名称。用法：/checkpoint create <name>")
            _na.log_event("repl_command_error", "checkpoint", {"command": cmd, "error": "missing_name"})
            return "continue"
        result = manager.create_checkpoint(args)
        if result["ok"]:
            _na.safe_print_text(f"检查点已创建：{result['checkpoint_id']}")
            _na.log_event("repl_command", "checkpoint", {"command": cmd, "checkpoint_id": result["checkpoint_id"]})
        else:
            _na.safe_print_text(f"创建检查点失败：{result.get('error', '未知错误')}")
            _na.log_event("repl_command_error", "checkpoint", {"command": cmd, "error": result.get("error", "unknown")})
        return "continue"

    if subcmd == "list":
        checkpoints = manager.list_checkpoints()
        if not checkpoints:
            _na.safe_print_text("没有找到检查点。")
        else:
            lines = ["检查点列表："]
            for cp in checkpoints:
                lines.append(f"  {cp['checkpoint_id']}  名称={cp['name']}  类型={cp['type']}  文件数={cp['file_count']}")
            _na.safe_print_text("\n".join(lines))
        _na.log_event("repl_command", "checkpoint", {"command": cmd, "count": len(checkpoints)})
        return "continue"

    if subcmd == "restore":
        if not args:
            _na.safe_print_text("错误：请提供检查点ID。用法：/checkpoint restore <checkpoint_id>")
            _na.log_event("repl_command_error", "checkpoint", {"command": cmd, "error": "missing_checkpoint_id"})
            return "continue"
        try:
            backup_input = input("是否备份当前状态？(y/n): ").strip().lower()
            backup_current = backup_input == 'y'
            result = manager.restore_checkpoint(args, backup_current=backup_current)
            if result["ok"]:
                message = f"已回溯到检查点：{result['checkpoint_id']}"
                if result.get("backup_checkpoint_id"):
                    message += f"\n已创建备份：{result['backup_checkpoint_id']}"
                _na.safe_print_text(message)
                _na.log_event("repl_command", "checkpoint", {"command": cmd, "checkpoint_id": args, "backup": backup_current})
            else:
                _na.safe_print_text(f"回溯失败：{result.get('error', '未知错误')}")
                _na.log_event("repl_command_error", "checkpoint", {"command": cmd, "error": result.get("error", "unknown")})
        except ValueError as exc:
            _na.safe_print_text(f"回溯失败：{exc}")
            _na.log_event("repl_command_error", "checkpoint", {"command": cmd, "error": str(exc)})
        return "continue"

    _na.safe_print_text(f"未知检查点命令：{subcmd}")
    _na.log_event("repl_command_error", "checkpoint", {"command": cmd, "error": "unknown_subcommand"})
    return "continue"


def handle_skill_commands(ctx: ReplCtx, cmd: str, _query: str, _history: list) -> Optional[str]:
    import my_novel_agent.novel_agent as _na

    if cmd.startswith("/") and not cmd.startswith("/skill"):
        skill_name = cmd[1:].strip()
        if skill_name in ctx.skills.skills:
            agent_target = ctx.skills.get_agent_target(skill_name)
            if agent_target:
                skill_content = ctx.skills.load(skill_name)
                try:
                    result_json = ctx.task_mgr.create(
                        subject=f"执行 skill: {skill_name}",
                        context=skill_content,
                        owner=agent_target,
                    )
                    task = json.loads(result_json)
                    _na.safe_print_text(f"已创建任务 #{task['id']}，{agent_target} 将自动执行 [{skill_name}]")
                    _na.log_event("repl_command", "skill", {
                        "command": cmd, "skill_name": skill_name,
                        "agent": agent_target, "task_id": task["id"],
                    })
                except Exception as exc:
                    _na.safe_print_text(f"创建任务失败：{exc}")
                    _na.log_event("repl_command_error", "skill", {"command": cmd, "error": str(exc)})
            else:
                result = ctx.skills.load(skill_name)
                _na.safe_print_text(result)
                _na.log_event("repl_command", "skill", {"command": cmd, "skill_name": skill_name})
            return "continue"

    return None


def handle_focus_command(ctx: ReplCtx, cmd: str, query: str, history: list) -> Optional[str]:
    import my_novel_agent.novel_agent as _na

    if not cmd.startswith("/focus"):
        return None

    parts = cmd.split(None, 1)
    if len(parts) < 2:
        _na.safe_print_text(f"当前视角: {ctx.current_focus[0]}\n可用: {', '.join(sorted(ctx.focusable_agents))}")
        return "continue"

    target = parts[1].strip()
    if target not in ctx.focusable_agents:
        _na.safe_print_text(f"无效目标 '{target}'。可用: {', '.join(sorted(ctx.focusable_agents))}")
        return "continue"
    if target == ctx.current_focus[0]:
        _na.safe_print_text(f"已在 {target} 视角。")
        return "continue"

    ctx.current_focus[0] = target

    if target == "lead":
        ctx.progress.set_focus_all()
        os.system("cls" if sys.platform == "win32" else "clear")
        assistant_msgs = [m for m in history if m.get("role") == "assistant"]
        for msg in assistant_msgs[-10:]:
            content = msg.get("content", "")
            if isinstance(content, list):
                for block in content:
                    if isinstance(block, dict):
                        btype = block.get("type", "")
                        if btype == "text" and block.get("text", "").strip():
                            _na.print_formatted_text(_na.ANSI(f"\033[36m{block['text']}\033[0m"))
                        elif btype == "thinking" and block.get("thinking", "").strip():
                            _na.print_formatted_text(_na.ANSI(f"\033[90m{block['thinking']}\033[0m"))
                        elif btype == "tool_use":
                            display = _na._format_tool_display(block.get("name", "?"), block.get("input"))
                            _na.print_formatted_text(_na.ANSI(f"\033[33m[lead] {display}\033[0m"))
            elif isinstance(content, str) and content.strip():
                _na.print_formatted_text(_na.ANSI(f"\033[36m{content}\033[0m"))
        _na.safe_print_text("已切回 lead 视角。")
    else:
        ctx.progress.set_focus(target)
        os.system("cls" if sys.platform == "win32" else "clear")
        member_history = ctx.team._load_member_history(target)
        assistant_msgs = [m for m in member_history if m.get("role") == "assistant"]
        for msg in assistant_msgs[-10:]:
            content = msg.get("content", "")
            if isinstance(content, list):
                for block in content:
                    if isinstance(block, dict):
                        btype = block.get("type", "")
                        if btype == "text" and block.get("text", "").strip():
                            _na.print_formatted_text(_na.ANSI(f"\033[36m{block['text']}\033[0m"))
                        elif btype == "thinking" and block.get("thinking", "").strip():
                            _na.print_formatted_text(_na.ANSI(f"\033[90m{block['thinking']}\033[0m"))
                        elif btype == "tool_use":
                            display = _na._format_tool_display(block.get("name", "?"), block.get("input"))
                            _na.print_formatted_text(_na.ANSI(f"\033[33m[{target}] {display}\033[0m"))
            elif isinstance(content, str) and content.strip():
                _na.print_formatted_text(_na.ANSI(f"\033[36m{content}\033[0m"))
        _na.safe_print_text(f"已切换到 {target} 视角。输入文本直接发送给 {target}，/focus lead 切回。")

    _na.log_event("focus_switch", "repl", {"target": target})
    return "continue"


# ---------------------------------------------------------------------------
# Dispatch
# ---------------------------------------------------------------------------

def dispatch_repl_command(ctx: ReplCtx, query: str, history: list) -> Optional[str]:
    """Dispatch a REPL slash-command.  Returns ``'continue'`` / ``'break'`` / ``None``."""
    cmd = query.strip()
    if ctx.current_focus[0] != "lead" and not cmd.startswith("/focus"):
        import my_novel_agent.novel_agent as _na
        _na.safe_print_text(f"当前在 {ctx.current_focus[0]} 视角，请切回 lead 视角后使用此命令。（/focus lead）")
        return "continue"
    handlers = (
        handle_focus_command,
        handle_root_commands,
        handle_novel_workspace_commands,
        handle_session_commands,
        handle_memory_commands,
        handle_questions_commands,
        handle_runtime_commands,
        handle_finalization_commands,
        handle_checkpoint_commands,
        handle_skill_commands,
    )
    for handler in handlers:
        action = handler(ctx, cmd, query, history)
        if action:
            return action
    return None
