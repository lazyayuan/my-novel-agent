"""工具执行函数深模块（从 novel_agent.py 抽取）。

包含文件操作、账本、角色卡、图谱、时间、用户交互等工具的执行函数与相关常量。
这些函数与 novel_agent 的编排逻辑无耦合，仅依赖少量运行时上下文。

依赖注入：_ctx 指向 novel_agent 的模块命名空间（globals() 字典本身，由
init_tool_runners 接入）。工具函数在调用时从 _ctx 读取
WORKDIR / PERMISSIONS_CONFIG / LEDGER_ROOT / log_event / USER_QUESTIONS /
FINALIZATION / check_permission，语义与抽取前的模块级全局变量查找完全一致
（运行时对 novel_agent 模块属性的替换——包括测试 monkey-patch——仍然生效），
同时避免 tool_runners 反向 import novel_agent 造成循环导入。
"""

import json
import os
import re
import subprocess
import sys
import threading
from pathlib import Path

from my_novel_agent.character_cards import get_character_cards as build_character_cards
from my_novel_agent.character_cards import resolve_character_ids as build_character_id_resolution
from my_novel_agent.character_cards import update_character_cards as apply_character_card_updates
from my_novel_agent.character_cards import validate_character_card_updates as preview_character_card_updates
from my_novel_agent.edit_tool import edit_file as _edit_file_fuzzy
from my_novel_agent.file_lock import get_file_lock_manager
from my_novel_agent.finalization_trial import read_finalization_chapter_id
from my_novel_agent.graph_dryrun import dryrun_graph_actions
from my_novel_agent.novel_graph import NovelGraphStore
from my_novel_agent.novel_ledgers import get_ledger_brief as build_ledger_brief
from my_novel_agent.novel_ledgers import update_ledgers as apply_ledger_updates
from my_novel_agent.story_time import calculate as story_calculate
from my_novel_agent.story_time import compare_story_time as story_compare_story_time
from my_novel_agent.story_time import shift_story_date as story_shift_story_date
from my_novel_agent.story_time import validate_timeline_order as story_validate_timeline_order

_ctx: dict = {}


def init_tool_runners(module_globals: dict):
    """在 novel_agent.py 完成 LEDGER_ROOT 定义后调用。

    传入 novel_agent 的模块命名空间（globals()），_ctx 直接指向该字典。
    """
    global _ctx
    _ctx = module_globals


def set_user_questions(uq):
    """在 USER_QUESTIONS 创建后调用。"""
    _ctx["USER_QUESTIONS"] = uq


def set_finalization(fin):
    """在 FINALIZATION 创建后调用。"""
    _ctx["FINALIZATION"] = fin


_READ_DENY_DEFAULT = "没有权限读取该文件"
_WRITE_DENY_DEFAULT = "没有权限写入该文件"


# === SECTION: base_tools ===
def safe_path(p: str) -> Path:
    workdir = _ctx["WORKDIR"]
    path = (workdir / p).resolve()
    if not path.is_relative_to(workdir):
        raise ValueError(f"Path escapes workspace: {p}")
    return path


# 章节文件名规范化：CH-012.md → chapter_12.md（CH-XXX 是模型幻觉，chapter_N 才是规范格式）
_CH_PREFIX_RE = re.compile(r'^CH-(\d{3})\.md$', re.IGNORECASE)

def normalize_chapter_path(path_str: str) -> str:
    """将章节文件路径规范化为 chapter_N.md 格式。

    支持转换：
      - chapters/CH-012.md → chapters/chapter_12.md
      - chapters/CH-005.md → chapters/chapter_5.md

    非章节路径保持不变。
    """
    p = Path(path_str)
    # 只处理顶层 chapters/ 目录下的文件，排除 planning/outlines/chapters/ 等嵌套路径
    if len(p.parts) < 2 or p.parts[0] != 'chapters':
        return path_str
    m = _CH_PREFIX_RE.match(p.name)
    if not m:
        return path_str
    num = int(m.group(1))
    # chapter_N 不补零
    return (p.parent / f'chapter_{num}.md').as_posix()

def run_bash(command: str) -> str:
    dangerous = ["rm -rf /", "sudo", "shutdown", "reboot", "> /dev/"]
    if sys.platform == "win32":
        dangerous.extend(["rd /s /q \\", "rd /s /q C:\\", "del /f /s /q C:\\",
                          "format ", "diskpart"])
    if any(d in command for d in dangerous):
        return "Error: Dangerous command blocked"
    try:
        r = subprocess.run(command, shell=True, cwd=_ctx["WORKDIR"],
                           capture_output=True, timeout=120)
        out_bytes = r.stdout + r.stderr
        try:
            out = out_bytes.decode("utf-8")
        except UnicodeDecodeError:
            out = out_bytes.decode("mbcs", errors="replace")
        out = out.strip()
        return out[:50000] if out else "(no output)"
    except subprocess.TimeoutExpired:
        return "Error: Timeout (120s)"

_READ_DEFAULT_LIMIT = 2000
_READ_MAX_LINE_LEN = 2000
_READ_MAX_LINE_SUFFIX = f"... (line truncated to {_READ_MAX_LINE_LEN} chars)"
_READ_MAX_BYTES = 50 * 1024  # 50 KB
_READ_MAX_BYTES_LABEL = f"{_READ_MAX_BYTES // 1024} KB"
_READ_SAMPLE_BYTES = 4096
_READ_BINARY_EXTS = frozenset({
    ".zip", ".tar", ".gz", ".exe", ".dll", ".so", ".class", ".jar", ".war",
    ".7z", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".odt", ".ods",
    ".odp", ".bin", ".dat", ".obj", ".o", ".a", ".lib", ".wasm", ".pyc", ".pyo",
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".ico", ".svg", ".mp3",
    ".mp4", ".wav", ".avi", ".mkv", ".mov", ".flv", ".ttf", ".otf", ".woff",
    ".woff2", ".eot", ".pdf",
})


def _is_binary(filepath: Path, sample: bytes) -> bool:
    """Detect binary files by extension and content sampling."""
    ext = filepath.suffix.lower()
    if ext in _READ_BINARY_EXTS:
        return True
    if not sample:
        return False
    non_printable = sum(1 for b in sample if b == 0 or (b < 9 or (13 < b < 32)))
    return non_printable / len(sample) > 0.3


def _suggest_similar(filepath: Path) -> list[str]:
    """Find files with similar names in the same directory."""
    try:
        parent = filepath.parent
        if not parent.is_dir():
            return []
        base = filepath.name.lower()
        matches = [
            str(parent / f)
            for f in os.listdir(parent)
            if base in f.lower() or f.lower() in base
        ]
        return matches[:3]
    except Exception:
        return []


def run_read(path: str, limit: int = None, start_line: int = None,
             role: str = "lead") -> str:
    """Read a file or directory with opencode-style structured output.

    Design inspired by opencode's read tool:
    - Line number prefix on every line
    - XML-structured output (<path>, <type>, <content>)
    - Directory listing support
    - Multi-layer truncation: line count → line width → total bytes
    - Binary file detection
    - "Did you mean?" suggestions for missing files

    Parameters:
        path: workspace-relative or absolute file path
        limit: max lines to read (default 2000)
        start_line: 1-based line number to start from (default 1)
        role: caller role for permission check
    """
    # --- resolve path ---
    try:
        target = safe_path(path)
    except ValueError as exc:
        return f"Error: {exc}"

    # --- permission check (lock-free) ---
    result = _ctx["check_permission"](_ctx["PERMISSIONS_CONFIG"], role, "read", target, _ctx["WORKDIR"])
    if not result.allowed:
        return f"Error: {result.reason or _READ_DENY_DEFAULT}"

    # --- acquire read lock: read读不互斥，读写互斥 ---
    _lock_mgr = get_file_lock_manager()
    return _lock_mgr.run_read_locked(str(target), _run_read_body, target, limit, start_line)


def _run_read_body(target, limit, start_line):
    """run_read 的文件 I/O 部分，在读锁保护下执行。"""
    # --- file not found with suggestions ---
    if not target.exists():
        suggestions = _suggest_similar(target)
        if suggestions:
            return f"Error: File not found: {target}\n\nDid you mean one of these?\n" + "\n".join(suggestions)
        return f"Error: File not found: {target}"

    # --- directory listing ---
    if target.is_dir():
        try:
            entries = sorted(os.listdir(target))
            formatted = []
            for name in entries:
                child = target / name
                if child.is_dir():
                    formatted.append(name + "/")
                else:
                    formatted.append(name)
            total = len(formatted)
            read_limit = limit or _READ_DEFAULT_LIMIT
            offset = max(1, start_line or 1) - 1
            sliced = formatted[offset:offset + read_limit]
            truncated = offset + len(sliced) < total
            entries_text = "\n".join(sliced)
            if truncated:
                next_entry = offset + len(sliced) + 1
                entries_text += f"\n\n(Showing {len(sliced)} of {total} entries. Use start_line={next_entry} to read beyond.)"
            else:
                entries_text += f"\n\n({total} entries)"
            return "\n".join([
                f"<path>{target}</path>",
                "<type>directory</type>",
                "<entries>",
                entries_text,
                "</entries>",
            ])
        except Exception as e:
            return f"Error: {e}"

    # --- read file ---
    try:
        # sample for binary detection
        with open(target, "rb") as f:
            sample = f.read(_READ_SAMPLE_BYTES)

        if _is_binary(target, sample):
            return f"Error: Cannot read binary file: {target}"

        # read all lines
        text = target.read_text(encoding="utf-8")
        all_lines = text.splitlines()
        total = len(all_lines)

        # determine range: offset-based like opencode
        read_limit = limit or _READ_DEFAULT_LIMIT
        offset = max(1, start_line or 1) - 1  # 0-based
        if offset >= total and total > 0:
            return f"Error: start_line ({start_line}) exceeds total lines ({total})"
        selected_lines = all_lines[offset:offset + read_limit]
        line_offset = offset + 1  # 1-based for display

        # --- multi-layer truncation ---
        byte_count = 0
        raw = []
        cut = False
        more = False

        for line in selected_lines:
            # layer 1: line width truncation
            if len(line) > _READ_MAX_LINE_LEN:
                line = line[:_READ_MAX_LINE_LEN] + _READ_MAX_LINE_SUFFIX
            # layer 2: total byte cap
            line_bytes = len(line.encode("utf-8")) + (1 if raw else 0)
            if byte_count + line_bytes > _READ_MAX_BYTES:
                cut = True
                break
            raw.append(line)
            byte_count += line_bytes

        # check if there are more lines beyond what we read
        if not cut:
            end_of_read = offset + len(selected_lines)
            if end_of_read < total and len(raw) == len(selected_lines):
                more = True

        # --- build output with line numbers ---
        last_line = line_offset + len(raw) - 1
        next_line = last_line + 1

        content_lines = [f"{line_offset + i}: {line}" for i, line in enumerate(raw)]
        content_text = "\n".join(content_lines)

        if cut:
            content_text += f"\n\n(Output capped at {_READ_MAX_BYTES_LABEL}. Showing lines {line_offset}-{last_line}. Use start_line={next_line} to continue.)"
        elif more:
            content_text += f"\n\n(Showing lines {line_offset}-{last_line} of {total}. Use start_line={next_line} to continue.)"
        else:
            content_text += f"\n\n(End of file - total {total} lines)"

        return "\n".join([
            f"<path>{target}</path>",
            "<type>file</type>",
            "<content>",
            content_text,
            "</content>",
        ])

    except Exception as e:
        return f"Error: {e}"

def run_write(path: str, content: str, role: str = "lead") -> str:
    original_path = path
    path = normalize_chapter_path(path)
    if path != original_path:
        try:
            target = safe_path(path)
        except ValueError as exc:
            return f"Error: {exc}"
        result = _ctx["check_permission"](_ctx["PERMISSIONS_CONFIG"], role, "write", target, _ctx["WORKDIR"])
        if not result.allowed:
            return f"Error: {result.reason or _WRITE_DENY_DEFAULT}"
        _lock_mgr = get_file_lock_manager()
        return _lock_mgr.run_write_locked(
            str(target), _run_write_body, target, path, content,
            note=f"[路径已自动修正] {original_path} → {path}，请使用 chapter_N.md 格式",
        )
    try:
        target = safe_path(path)
    except ValueError as exc:
        return f"Error: {exc}"
    result = _ctx["check_permission"](_ctx["PERMISSIONS_CONFIG"], role, "write", target, _ctx["WORKDIR"])
    if not result.allowed:
        return f"Error: {result.reason or _WRITE_DENY_DEFAULT}"
    _lock_mgr = get_file_lock_manager()
    return _lock_mgr.run_write_locked(str(target), _run_write_body, target, path, content)


def _run_write_body(target, path, content, note=""):
    """run_write 的文件写入部分，在写锁保护下执行。"""
    try:
        fp = target
        fp.parent.mkdir(parents=True, exist_ok=True)
        fp.write_text(content, encoding="utf-8")
        msg = f"Wrote {len(content)} bytes to {path}"
        if note:
            msg += f"\n{note}"
        return msg
    except Exception as e:
        return f"Error: {e}"


def _read_finalization_chapter_id() -> str:
    """Read chapter_id from planning/finalizations/finalization.json, default CH-000."""
    return read_finalization_chapter_id(_ctx["WORKDIR"])


def run_edit(path: str, old_string: str, new_string: str,
             replace_all: bool = False, role: str = "lead") -> str:
    original_path = path
    path = normalize_chapter_path(path)
    path_note = ""
    if path != original_path:
        path_note = f"\n[路径已自动修正] {original_path} → {path}，请使用 chapter_N.md 格式"
    try:
        target = safe_path(path)
    except ValueError as exc:
        return f"Error: {exc}"
    result = _ctx["check_permission"](_ctx["PERMISSIONS_CONFIG"], role, "write", target, _ctx["WORKDIR"])
    if not result.allowed:
        return f"Error: {result.reason or _WRITE_DENY_DEFAULT}"
    # 使用支持模糊匹配的 edit_file（参照 opencode 实现）
    edit_result = _edit_file_fuzzy(
        path=str(target),
        old_string=old_string,
        new_string=new_string,
        replace_all=replace_all,
        workdir=str(_ctx["WORKDIR"]),
    )
    return edit_result + path_note


def run_get_ledger_brief(current_chapter: str, ledger_types: list = None,
                         include_locked: bool = True) -> str:
    return build_ledger_brief(
        _ctx["LEDGER_ROOT"],
        current_chapter=current_chapter,
        ledger_types=ledger_types,
        include_locked=include_locked,
    )


def run_update_ledgers(chapter_id: str, actions: list) -> str:
    result = apply_ledger_updates(_ctx["LEDGER_ROOT"], chapter_id=chapter_id, actions=actions)
    return json.dumps(result, ensure_ascii=False, indent=2)


def run_resolve_character_ids(names: list) -> str:
    result = build_character_id_resolution(_ctx["WORKDIR"], names=names)
    return json.dumps(result, ensure_ascii=False, indent=2)


def run_get_character_cards(character_ids: list) -> str:
    return build_character_cards(_ctx["WORKDIR"], character_ids=character_ids)


def run_validate_character_card_updates(chapter_id: str, actions: list) -> str:
    result = preview_character_card_updates(_ctx["WORKDIR"], chapter_id=chapter_id, actions=actions)
    return json.dumps(result, ensure_ascii=False, indent=2)


def run_update_character_cards(chapter_id: str, actions: list) -> str:
    result = apply_character_card_updates(_ctx["WORKDIR"], chapter_id=chapter_id, actions=actions)
    return json.dumps(result, ensure_ascii=False, indent=2)


def with_graph_store(callback):
    store = NovelGraphStore.from_env()
    try:
        return callback(store)
    finally:
        store.close()


def run_init_graph_schema(reset_project: bool = False) -> str:
    def work(store: NovelGraphStore):
        result = store.init_schema()
        if reset_project:
            result["reset"] = store.reset_project(confirm_project_id=store.project_id)
        return result

    return json.dumps(with_graph_store(work), ensure_ascii=False, indent=2)


def run_graph_read_cypher(cypher: str, params: dict = None, limit: int = None) -> str:
    def work(store: NovelGraphStore):
        return store.read_cypher(cypher=cypher, params=params or {}, limit=limit)

    return json.dumps(with_graph_store(work), ensure_ascii=False, indent=2)


def run_update_graph(actions: list) -> str:
    def work(store: NovelGraphStore):
        return store.update_graph(actions or [])

    return json.dumps(with_graph_store(work), ensure_ascii=False, indent=2)


def run_dryrun_graph_actions(actions: list = None) -> str:
    effective_actions = actions
    diagnostics = []
    if not effective_actions:
        effective_actions, diagnostics = _ctx["FINALIZATION"].load_actions_with_diagnostics("graph")
    if not effective_actions:
        note = "无 graph actions 可试执行（finalization 草案中也没有）"
        if diagnostics:
            note += "\n\n格式诊断:\n" + "\n".join(f"  - {d}" for d in diagnostics)
        return json.dumps({"ok": True, "results": [], "note": note}, ensure_ascii=False)

    def work(store: NovelGraphStore):
        return dryrun_graph_actions(store, effective_actions)

    return json.dumps(with_graph_store(work), ensure_ascii=False, indent=2)


def run_shift_story_date(base_date: str, offset_days: int, day_part: str = None) -> str:
    result = story_shift_story_date(base_date, offset_days, day_part)
    return json.dumps(result, ensure_ascii=False, indent=2)


def run_compare_story_time(a, b) -> str:
    result = story_compare_story_time(a, b)
    return json.dumps(result, ensure_ascii=False, indent=2)


def run_calculate(expression: str) -> str:
    result = story_calculate(expression)
    return json.dumps(result, ensure_ascii=False, indent=2)


def run_validate_timeline_order(timepoints: list = None, chapter_id: str = None, timeline_id: str = "TL-MAIN") -> str:
    result = story_validate_timeline_order(timepoints or [], chapter_id=chapter_id, timeline_id=timeline_id or "TL-MAIN")
    return json.dumps(result, ensure_ascii=False, indent=2)


def run_ask_user(
    question: str,
    context: str = None,
    options: list = None,
    caller_name: str = "lead",
) -> str:
    agent_name = str(caller_name or "").strip() or "lead"
    if threading.current_thread() is threading.main_thread():
        result = _ctx["USER_QUESTIONS"].ask_direct(
            agent_name,
            question,
            context=context or "",
            options=options,
        )
    else:
        result = _ctx["USER_QUESTIONS"].ask_and_wait(
            agent_name,
            question,
            context=context or "",
            options=options,
        )
    _ctx["log_event"](
        "ask_user_answered",
        "ask_user",
        {
            "agent": agent_name,
            "question_id": result.get("question_id"),
            "ok": bool(result.get("ok")),
            "source": result.get("source"),
        },
    )
    return json.dumps(result, ensure_ascii=False, indent=2)


def apply_graph_actions(actions: list) -> dict:
    def work(store: NovelGraphStore):
        store.init_schema()
        return store.update_graph(actions or [])

    return with_graph_store(work)
