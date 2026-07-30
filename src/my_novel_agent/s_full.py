#!/usr/bin/env python3
# Harness: all mechanisms combined -- the complete cockpit for the model.

import contextlib
import json
import hashlib
import os
import re
import subprocess
import sys
import threading
import time
import traceback
import types
import uuid
from pathlib import Path
from datetime import datetime, timezone, timedelta
from typing import Optional
from queue import Empty, Queue

_CST = timezone(timedelta(hours=8))

from anthropic import Anthropic, BadRequestError
from my_novel_agent.agent_loop import AgentLoop
from my_novel_agent.agent_loop import AgentLoopConfig
from my_novel_agent.agent_loop import LoopExit
from my_novel_agent.agent_loop import LoopPolicy
from my_novel_agent.agent_loop import ToolResult
from my_novel_agent.character_cards import get_character_cards as build_character_cards
from my_novel_agent.character_cards import resolve_character_ids as build_character_id_resolution
from my_novel_agent.character_cards import update_character_cards as apply_character_card_updates
from my_novel_agent.character_cards import validate_character_card_updates as preview_character_card_updates
from my_novel_agent.chapter_finalization import ChapterFinalizationError
from my_novel_agent.chapter_finalization import ChapterFinalizationManager
from my_novel_agent.context_compaction import CompactionDecision
from my_novel_agent.context_compaction import decide_compaction_from_estimate
from my_novel_agent.context_compaction import extract_summary_text
from my_novel_agent.context_compaction import rule_compact_messages
from my_novel_agent.context_compaction import shrink_summary_delta
from my_novel_agent.context_compaction import split_messages_for_summary
from dotenv import load_dotenv
from my_novel_agent.permissions import check_permission, load_permissions

from my_novel_agent.hook_runtime import HookManager
from my_novel_agent.finalization_trial import trial_apply, format_trial_report, read_finalization_chapter_id, _TRIAL_TARGETS
from my_novel_agent.novel_ledgers import get_ledger_brief as build_ledger_brief
from my_novel_agent.novel_ledgers import parse_chapter_id
from my_novel_agent.novel_ledgers import update_ledgers as apply_ledger_updates
from my_novel_agent.novel_graph import GraphConfig
from my_novel_agent.novel_graph import NovelGraphStore
from my_novel_agent.novel_graph import build_graph_contract
from my_novel_agent.graph_dryrun import dryrun_graph_actions
from my_novel_agent.checkpoint_manager import CheckpointManager
from my_novel_agent.model_runtime import execute_model_command
from my_novel_agent.model_runtime import ContextUsageTracker
from my_novel_agent.model_runtime import ModelConfigError
from my_novel_agent.model_runtime import ModelRuntime
from my_novel_agent.mcp_runtime import MCPRuntime
from my_novel_agent.openviking_memory import flatten_text_content
from my_novel_agent.edit_tool import edit_file as _edit_file_fuzzy, EDIT_FILE_TOOL_DEF
from my_novel_agent.file_lock import get_file_lock_manager
from my_novel_agent.openviking_memory import OpenVikingMemoryRuntime
from my_novel_agent.prompt_runtime import PromptRuntime
from my_novel_agent.repl_commands import ReplCommand
from my_novel_agent.repl_commands import REPL_COMMANDS
from my_novel_agent.repl_commands import render_repl_command_help
from my_novel_agent.repl_input import create_repl_prompt
from my_novel_agent.repl_input import read_repl_input
from my_novel_agent.repl_input import patch_stdout
from prompt_toolkit import print_formatted_text
from prompt_toolkit.formatted_text import ANSI
from my_novel_agent.novel_workspace import apply_active_novel_graph_project
from my_novel_agent.novel_workspace import NovelWorkspaceError
from my_novel_agent.novel_workspace import NovelWorkspaceManager
from my_novel_agent.runtime_logging import list_session_logs
from my_novel_agent.session_store import SessionStore
from my_novel_agent.runtime_logging import render_session_view
from my_novel_agent.runtime_logging import RuntimeLogger
from my_novel_agent.trace_logging import TraceLogger
from my_novel_agent.story_time import calculate as story_calculate
from my_novel_agent.story_time import compare_story_time as story_compare_story_time
from my_novel_agent.story_time import shift_story_date as story_shift_story_date
from my_novel_agent.story_time import validate_timeline_order as story_validate_timeline_order
from my_novel_agent.teammate_policy import can_auto_claim_task
from my_novel_agent.teammate_policy import can_claim_task
from my_novel_agent.teammate_policy import can_update_task

from my_novel_agent.teammate_policy import fixed_teammate_names
from my_novel_agent.teammate_policy import fixed_teammate_prompt
from my_novel_agent.teammate_policy import fixed_teammate_role
from my_novel_agent.teammate_policy import fixed_teammate_tool_names

from my_novel_agent.teammate_policy import is_fixed_teammate
from my_novel_agent.teammate_policy import lead_tool_names

WORKDIR = Path.cwd()
PKG_DIR = Path(__file__).resolve().parent

# --- 环境变量加载 ---
# 只从工作目录加载 .env（包内不含 .env，发布时不会有）
_dotenv_path = WORKDIR / ".env"
if _dotenv_path.exists():
    load_dotenv(_dotenv_path, override=True)
# 不设兜底：用户必须自己在工作目录创建 .env 或设置系统环境变量

# 2. 检测关键环境变量
_missing_env = []
_optional_env = []
if not os.getenv("ANTHROPIC_API_KEY"):
    _missing_env.append("ANTHROPIC_API_KEY（必需，用于调用 Claude API）")
if not os.getenv("ANTHROPIC_BASE_URL"):
    _missing_env.append("ANTHROPIC_BASE_URL（必需，API 端点地址）")
if not os.getenv("NEO4J_URI"):
    _optional_env.append("NEO4J_URI（图谱功能需要）")
if not os.getenv("NEO4J_PASSWORD"):
    _optional_env.append("NEO4J_PASSWORD（图谱功能需要）")

if _missing_env:
    print("\n[!] 以下必需环境变量未设置：")
    for var in _missing_env:
        print(f"  - {var}")
    if _optional_env:
        print("\n以下可选变量也未设置（图谱功能将不可用）：")
        for var in _optional_env:
            print(f"  - {var}")
    print("\n请在当前目录创建 .env 文件，示例：")
    print("  ANTHROPIC_API_KEY=sk-xxx")
    print("  ANTHROPIC_BASE_URL=https://api.anthropic.com")
    print("  NEO4J_URI=bolt://localhost:7687  # 可选，图谱功能需要")
    print("  NEO4J_PASSWORD=your_password    # 可选，图谱功能需要")
    raise SystemExit(1)

# 环境变量状态一览
_ENV_STATUS = [
    ("ANTHROPIC_API_KEY",     bool(os.getenv("ANTHROPIC_API_KEY")),      "API 密钥"),
    ("ANTHROPIC_BASE_URL",    os.getenv("ANTHROPIC_BASE_URL", ""),       "API 端点"),
    ("NEO4J_URI",             os.getenv("NEO4J_URI", ""),                "Neo4j 地址"),
    ("NEO4J_PASSWORD",        bool(os.getenv("NEO4J_PASSWORD")),         "Neo4j 密码"),
]
_env_lines = []
for _key, _val, _label in _ENV_STATUS:
    if isinstance(_val, bool):
        if not _val:
            _env_lines.append(f"  [--] {_label}")
    elif not _val:
        _env_lines.append(f"  [--] {_label} 未设置")
if _env_lines:
    print("[env] 以下配置缺失：")
    for _line in _env_lines:
        print(_line)
    print()

if os.getenv("ANTHROPIC_BASE_URL"):
    os.environ.pop("ANTHROPIC_AUTH_TOKEN", None)

PERMISSIONS_CONFIG = load_permissions(WORKDIR, package_dir=PKG_DIR)

_READ_DENY_DEFAULT = "没有权限读取该文件"
_WRITE_DENY_DEFAULT = "没有权限写入该文件"
ACTIVE_GRAPH_PROJECT_ID = apply_active_novel_graph_project(
    WORKDIR,
    env=os.environ,
    fallback_project_id=os.getenv("NEO4J_PROJECT_ID", "my-novel-agent"),
)
client = Anthropic(base_url=os.getenv("ANTHROPIC_BASE_URL"))
try:
    MODEL_RUNTIME = ModelRuntime(
        WORKDIR,
        env_model_id=os.getenv("MODEL_ID"),
    )
except ModelConfigError as exc:
    raise SystemExit(f"Model configuration error: {exc}") from exc

if not MODEL_RUNTIME.has_model():
    print("[!] 未配置模型。请运行 /setup 从 API 获取可用模型并选择。")
    print()
MODEL = MODEL_RUNTIME.active_model_id()

# 显示 Neo4j 图谱配置
_neo4j_uri = os.getenv("NEO4J_URI", "")
_graph_pid = ACTIVE_GRAPH_PROJECT_ID if ACTIVE_GRAPH_PROJECT_ID else ""
if _neo4j_uri and _graph_pid:
    print(f"[graph] {_graph_pid}")
elif _neo4j_uri and not _graph_pid:
    print("[graph] Neo4j 已连接，未配置 project_id（运行 /novel new 初始化）")

TEAM_DIR = WORKDIR / ".team"
INBOX_DIR = TEAM_DIR / "inbox"
TASKS_DIR = WORKDIR / ".tasks"
SKILLS_DIR = WORKDIR / "skills"
TRANSCRIPT_DIR = WORKDIR / ".transcripts"
LEDGER_ROOT = WORKDIR / "ledgers"
TOKEN_THRESHOLD = 100000
_ctx_request_count = 0
_CTX_PRINT_INTERVAL = 5
POLL_INTERVAL = 5
IDLE_TIMEOUT = 60
_TOOL_TIMEOUT_SEC = 120


def run_with_timeout(fn, *, timeout=_TOOL_TIMEOUT_SEC, **kwargs):
    """在线程中执行工具函数，超时返回错误信息。"""
    result_box = [None]
    error_box = [None]

    def _target():
        try:
            result_box[0] = fn(**kwargs)
        except Exception as exc:
            error_box[0] = exc

    t = threading.Thread(target=_target, daemon=True)
    t.start()
    t.join(timeout=timeout)
    if t.is_alive():
        return f"Error: Tool timed out ({timeout}s)"
    if error_box[0] is not None:
        raise error_box[0]
    return result_box[0]


VALID_MSG_TYPES = {"message", "reply", "broadcast", "shutdown_request",
                   "shutdown_response", "plan_approval_response"}

PROMPTS = None
HOOKS = None
FINALIZATION = None
LOGGER = None
TRACE = None
MEMORY_RUNTIME = None
MCP_RUNTIME = None
PROGRESS = None
SESSION_STORE = None
USAGE_SCOPES = threading.local()


def current_model_id() -> str:
    runtime = globals().get("MODEL_RUNTIME")
    if runtime is not None and hasattr(runtime, "active_model_id"):
        try:
            return str(runtime.active_model_id())
        except Exception:
            pass
    return str(globals().get("MODEL", ""))


def current_model_config() -> dict:
    runtime = globals().get("MODEL_RUNTIME")
    if runtime is not None and hasattr(runtime, "active_model_config"):
        try:
            return dict(runtime.active_model_config())
        except Exception:
            pass
    return {"id": current_model_id(), "label": "", "context_window": None}


def _usage_scope_stack() -> list:
    stack = getattr(USAGE_SCOPES, "stack", None)
    if stack is None:
        stack = []
        USAGE_SCOPES.stack = stack
    return stack


def begin_usage_scope(agent: str) -> dict:
    scope = {"agent": str(agent), "tracker": ContextUsageTracker()}
    _usage_scope_stack().append(scope)
    return scope


def current_usage_scope() -> dict:
    stack = _usage_scope_stack()
    return stack[-1] if stack else None


def end_usage_scope(scope: dict):
    if not scope:
        return
    stack = _usage_scope_stack()
    if stack and stack[-1] is scope:
        stack.pop()
        return
    for idx in range(len(stack) - 1, -1, -1):
        if stack[idx] is scope:
            stack.pop(idx)
            return


def context_window_for_model(model_id: str):
    runtime = globals().get("MODEL_RUNTIME")
    if runtime is not None and hasattr(runtime, "model_config"):
        try:
            cfg = runtime.model_config(str(model_id))
            if isinstance(cfg, dict):
                return cfg.get("context_window")
        except Exception:
            pass
    cfg = current_model_config()
    return cfg.get("context_window")


_DEFAULT_MAX_OUTPUT_TOKENS = 16000


def max_output_tokens_for_model(model_id: str) -> int:
    runtime = globals().get("MODEL_RUNTIME")
    if runtime is not None and hasattr(runtime, "model_config"):
        try:
            cfg = runtime.model_config(str(model_id))
            if isinstance(cfg, dict):
                val = cfg.get("max_output_tokens")
                if isinstance(val, int) and val > 0:
                    return val
        except Exception:
            pass
    cfg = current_model_config()
    val = cfg.get("max_output_tokens")
    if isinstance(val, int) and val > 0:
        return val
    return _DEFAULT_MAX_OUTPUT_TOKENS


def subagent_token_budget_for_profile(agent_role: str):
    runtime = globals().get("MODEL_RUNTIME")
    if runtime is not None and hasattr(runtime, "subagent_token_budget"):
        try:
            budget = runtime.subagent_token_budget(str(agent_role))
        except Exception:
            budget = None
        if isinstance(budget, int) and budget > 0:
            return int(budget)
    return None


def plan_context_compaction(*, model_id: str, payload: dict, max_output_tokens: int, scope: dict = None):
    active_scope = scope or current_usage_scope()
    tracker = (active_scope or {}).get("tracker")
    window = context_window_for_model(model_id)
    if tracker is None or not hasattr(tracker, "estimate"):
        return (
            CompactionDecision(
                tier=0,
                projected_ratio=None,
                estimated_input_tokens=0,
                context_window=window if isinstance(window, int) and window > 0 else None,
            ),
            {},
        )
    try:
        estimate = tracker.estimate(
            payload,
            model_id=str(model_id),
            context_window=window if isinstance(window, int) and window > 0 else None,
            max_output_tokens=int(max_output_tokens),
        )
    except Exception:
        return (
            CompactionDecision(
                tier=0,
                projected_ratio=None,
                estimated_input_tokens=0,
                context_window=window if isinstance(window, int) and window > 0 else None,
            ),
            {},
        )
    return decide_compaction_from_estimate(estimate, context_window=window), estimate


def _ctx_bar(pct: float, width: int = 10) -> str:
    filled = round(pct / 100 * width)
    return "█" * filled + "░" * (width - filled)


def _compact_ctx_line(agent: str, pct: float, input_tokens: int, window: int) -> str:
    return f"[{agent}] ctx: {_ctx_bar(pct)} {pct:.0f}% ({input_tokens // 1000}k/{window // 1000}k)"


def observe_context_estimate(agent: str, model_id: str, payload: dict, max_output_tokens: int, scope: dict = None) -> dict:
    active_scope = scope or current_usage_scope()
    if not active_scope:
        return {}
    tracker = active_scope.get("tracker")
    if tracker is None or not hasattr(tracker, "estimate"):
        return {}
    window = context_window_for_model(model_id)
    estimate = tracker.estimate(
        payload,
        model_id=str(model_id),
        context_window=window if isinstance(window, int) else None,
        max_output_tokens=int(max_output_tokens),
    )
    # Pre-request estimate is unreliable; actual usage is printed post-response.
    return estimate


def observe_context_actual(agent: str, model_id: str, payload_units: int, usage: dict, scope: dict = None) -> dict:
    global _ctx_request_count
    active_scope = scope or current_usage_scope()
    if not active_scope:
        return {}
    tracker = active_scope.get("tracker")
    if tracker is None or not hasattr(tracker, "record_response"):
        return {}
    window = context_window_for_model(model_id)
    record = tracker.record_response(
        payload_units=max(1, int(payload_units or 1)),
        model_id=str(model_id),
        usage=usage or {},
        context_window=window if isinstance(window, int) else None,
    )
    # Print actual context usage after API response.
    _ctx_request_count += 1
    if _ctx_request_count % _CTX_PRINT_INTERVAL == 0:
        actual_input = (
            int(usage.get("input_tokens") or 0)
            + int(usage.get("cache_read_input_tokens") or 0)
            + int(usage.get("cache_creation_input_tokens") or 0)
        )
        if isinstance(window, int) and window > 0 and actual_input > 0:
            actual_pct = float(actual_input) / float(window) * 100.0
            safe_print_text(_compact_ctx_line(agent, actual_pct, actual_input, window))
    return record


def emit_token_summary(agent: str, model_id: str, scope: dict = None):
    active_scope = scope or current_usage_scope()
    if not active_scope:
        return
    tracker = active_scope.get("tracker")
    if tracker is None or not hasattr(tracker, "summary"):
        return
    summary = tracker.summary()
    requests = int(summary.get("request_count") or 0)
    if requests <= 0:
        return
    window = context_window_for_model(model_id)
    last_context = summary.get("last_context_input_tokens")
    if last_context is None:
        last_text = "unknown"
    elif isinstance(window, int) and window > 0:
        last_text = f"{int(last_context)}/{window}"
    else:
        last_text = f"{int(last_context)}/unknown"
    safe_print_text(
        f"[{agent}] token_summary: requests={requests} input={int(summary.get('input_tokens') or 0)} "
        f"output={int(summary.get('output_tokens') or 0)} "
        f"cache_create={int(summary.get('cache_creation_input_tokens') or 0)} "
        f"cache_read={int(summary.get('cache_read_input_tokens') or 0)} "
        f"last_context={last_text}"
    )


def safe_print_text(text: str):
    try:
        print(text)
    except UnicodeEncodeError:
        encoding = sys.stdout.encoding or "utf-8"
        data = str(text).encode(encoding, errors="replace")
        sys.stdout.buffer.write(data + b"\n")
        sys.stdout.flush()


def _stream_print(text: str):
    try:
        sys.stdout.write(text)
        sys.stdout.flush()
    except UnicodeEncodeError:
        encoding = sys.stdout.encoding or "utf-8"
        data = str(text).encode(encoding, errors="replace")
        sys.stdout.buffer.write(data)
        sys.stdout.buffer.flush()


_STREAM_FALSE_VALUES = {"0", "false", "off", "no"}


def _strip_env_quotes(val: str) -> str:
    """去掉环境变量值两端的单引号或双引号。"""
    v = val.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
        return v[1:-1].strip()
    return v


def _resolve_stream_enabled(agent: str) -> bool:
    """根据环境变量决定是否开启流式输出。优先级：per-agent > 全局 > 默认仅 lead 开启。"""
    per_agent = _strip_env_quotes(os.environ.get(f"NOVEL_AGENT_STREAM_{agent.upper().replace('-', '_')}", "")).lower()
    if per_agent:
        return per_agent not in _STREAM_FALSE_VALUES
    global_val = _strip_env_quotes(os.environ.get("NOVEL_AGENT_STREAM", "")).lower()
    if global_val:
        return global_val not in _STREAM_FALSE_VALUES
    return agent == "lead"


# --- stream_messages_create 重试配置 ---
_FORCE_TRUNCATE_TARGET = 10000   # 强制裁剪目标 input tokens
_RETRY_BACKOFF_BASE = 1          # 通用错误退避基数（秒）
_MAX_RETRIES = 3                 # 最大重试次数

_PROMPT_TOO_LONG_KEYWORDS = [
    "prompt is too long",
    "prompt too long",
    "too many tokens",
    "context length",
    "maximum context length",
]


def _is_prompt_too_long(error: BadRequestError) -> bool:
    """检测 BadRequestError 是否为 prompt-too-long 类型（兼容多种模型/代理措辞）。"""
    msg = str(error).lower()
    return any(kw in msg for kw in _PROMPT_TOO_LONG_KEYWORDS)


def _force_truncate_messages(messages: list, target_tokens: int) -> list:
    """强行裁剪 messages 到 target_tokens 左右。保留最后 4 条 + 裁剪占位符。"""
    PROTECTED_TAIL = 4
    if not messages or estimate_tokens(messages) <= target_tokens:
        return list(messages)
    if len(messages) <= PROTECTED_TAIL:
        return list(messages[-PROTECTED_TAIL:])
    tail = list(messages[-PROTECTED_TAIL:])
    head = list(messages[:-PROTECTED_TAIL])
    while head and estimate_tokens(head + tail) > target_tokens:
        head.pop(0)
    placeholder = {"role": "user", "content": "[上下文已裁剪：早期对话记录已移除]"}
    return [placeholder] + head + tail


def _apply_compaction(messages: list, attempt: int) -> Optional[list]:
    """根据 attempt 序号选择压缩策略，返回压缩后的 messages。全部失败返回 None。

    attempt 与策略的对应关系（无 fallthrough）：
    - 0: tier1 rule_compact_messages
    - 1: tier2 rule_compact_messages
    - 2: 强制裁剪到 _FORCE_TRUNCATE_TARGET tokens
    """
    before_tokens = estimate_tokens(messages)
    if attempt == 0:
        print(f"[stream] prompt too long (~{before_tokens} tokens), 尝试 tier1 压缩后重试...")
        result = rule_compact_messages(messages, tier=1)
        if result.changed:
            after_tokens = estimate_tokens(result.messages)
            pct = max(0, 100 - int(after_tokens / max(1, before_tokens) * 100))
            print(f"[stream] tier1 压缩完成: {before_tokens} → {after_tokens} tokens (节省 {pct}%)")
            return result.messages
        # tier1 无效果，直接尝试 tier2
        print(f"[stream] tier1 压缩无效果, 尝试 tier2 压缩...")
        result = rule_compact_messages(messages, tier=2)
        if result.changed:
            after_tokens = estimate_tokens(result.messages)
            pct = max(0, 100 - int(after_tokens / max(1, before_tokens) * 100))
            print(f"[stream] tier2 压缩完成: {before_tokens} → {after_tokens} tokens (节省 {pct}%)")
            return result.messages
        # tier2 也无效果，强制裁剪
        print(f"[stream] 规则压缩无效果, 强制裁剪到 ~{_FORCE_TRUNCATE_TARGET} tokens...")
        truncated = _force_truncate_messages(messages, _FORCE_TRUNCATE_TARGET)
        after_tokens = estimate_tokens(truncated)
        print(f"[stream] 裁剪完成: {before_tokens} → {after_tokens} tokens")
        return truncated
    if attempt == 1:
        print(f"[stream] 尝试 tier2 压缩后重试...")
        result = rule_compact_messages(messages, tier=2)
        if result.changed:
            after_tokens = estimate_tokens(result.messages)
            pct = max(0, 100 - int(after_tokens / max(1, before_tokens) * 100))
            print(f"[stream] tier2 压缩完成: {before_tokens} → {after_tokens} tokens (节省 {pct}%)")
            return result.messages
        print(f"[stream] tier2 压缩无效果, 强制裁剪到 ~{_FORCE_TRUNCATE_TARGET} tokens...")
        truncated = _force_truncate_messages(messages, _FORCE_TRUNCATE_TARGET)
        after_tokens = estimate_tokens(truncated)
        print(f"[stream] 裁剪完成: {before_tokens} → {after_tokens} tokens")
        return truncated
    if attempt == 2:
        print(f"[stream] 强制裁剪到 ~{_FORCE_TRUNCATE_TARGET} tokens...")
        truncated = _force_truncate_messages(messages, _FORCE_TRUNCATE_TARGET)
        after_tokens = estimate_tokens(truncated)
        print(f"[stream] 裁剪完成: {before_tokens} → {after_tokens} tokens")
        return truncated
    return None


def _handle_api_error(e, attempt: int, compacted: list, is_prompt_too_long: bool):
    """处理 API 错误，返回 (should_continue, new_compacted)。"""
    if is_prompt_too_long and attempt < _MAX_RETRIES:
        new_compacted = _apply_compaction(compacted, attempt) or compacted
        return True, new_compacted
    if attempt < _MAX_RETRIES:
        wait = _RETRY_BACKOFF_BASE * (attempt + 1)
        print(f"[stream] API 错误 ({type(e).__name__}), 退避 {wait}s 后重试 ({attempt + 1}/{_MAX_RETRIES})...")
        time.sleep(wait)
        return True, compacted
    return False, compacted


def stream_messages_create(*, model: str, system: str, messages: list, tools: list, max_tokens: int, print_stream: bool = True, agent: str = ""):
    """调用 Anthropic API，含分层重试：prompt-too-long → 压缩重试，其他错误 → 退避重试。"""
    # --- 非流式路径 ---
    if not print_stream:
        compacted = list(messages)
        for attempt in range(_MAX_RETRIES + 1):
            try:
                return client.messages.create(
                    model=model, system=system, messages=compacted,
                    tools=tools, max_tokens=max_tokens,
                )
            except KeyboardInterrupt:
                return None
            except BadRequestError as e:
                cont, compacted = _handle_api_error(e, attempt, compacted, _is_prompt_too_long(e))
                if cont:
                    continue
                print("[stream] 所有重试均失败，返回 None")
                return None
            except Exception as e:
                cont, compacted = _handle_api_error(e, attempt, compacted, False)
                if cont:
                    continue
                print("[stream] 所有重试均失败，返回 None")
                return None
        print("[stream] 所有重试均失败，返回 None")
        return None

    # --- 流式路径 ---
    compacted = list(messages)
    for attempt in range(_MAX_RETRIES + 1):
        try:
            with client.messages.stream(
                model=model, system=system, messages=compacted,
                tools=tools, max_tokens=max_tokens,
            ) as stream:
                _in_thinking = False
                _summary_emitted = False
                _thinking_header_printed = False
                for event in stream:
                    if event.type == "content_block_start":
                        if getattr(event.content_block, "type", None) == "thinking":
                            _in_thinking = True
                            _thinking_header_printed = False
                    elif event.type == "content_block_delta":
                        if getattr(event.delta, "type", None) == "thinking_delta":
                            if not _thinking_header_printed:
                                _stream_print("  [thinking] [think] ")
                                _thinking_header_printed = True
                            # 思考内容统一缩进 2 格
                            _indented = event.delta.thinking.replace("\n", "\n  ")
                            _stream_print(_indented)
                        elif getattr(event.delta, "type", None) == "text_delta":
                            if _in_thinking:
                                _in_thinking = False
                                if _thinking_header_printed:
                                    _stream_print("\n")
                                    _thinking_header_printed = False
                            if "[思考摘要]" in event.delta.text:
                                _summary_emitted = True
                            _stream_print(event.delta.text)
                    elif event.type == "content_block_stop":
                        if _in_thinking:
                            _in_thinking = False
                            if _thinking_header_printed:
                                _stream_print("\n")
                                _thinking_header_printed = False
            # stream context 正常结束，获取结果
            try:
                response = stream.get_final_message()
                if response.stop_reason != "tool_use":
                    _stream_print("\n")
                return response
            except Exception:
                return None
        except KeyboardInterrupt:
            # 流被打断，尝试获取已有内容
            try:
                response = stream.get_final_message()
                return response
            except Exception:
                return None
        except BadRequestError as e:
            cont, compacted = _handle_api_error(e, attempt, compacted, _is_prompt_too_long(e))
            if cont:
                continue
            print("[stream] 所有重试均失败，返回 None")
            return None
        except Exception as e:
            cont, compacted = _handle_api_error(e, attempt, compacted, False)
            if cont:
                continue
            print("[stream] 所有重试均失败，返回 None")
            return None
    print("[stream] 所有重试均失败，返回 None")
    return None


def log_event(event: str, component: str, data=None):
    if LOGGER:
        LOGGER.log(event, component, data)


_PROGRESS_SENSITIVE_RE = re.compile(
    r"(api[_-]?key|token|password|secret|authorization|auth)",
    re.IGNORECASE,
)


def _truncate_progress_text(text: str, max_chars: int) -> str:
    raw = str(text or "").strip()
    if max_chars <= 0:
        max_chars = 120
    if len(raw) <= max_chars:
        return raw
    overflow = len(raw) - max_chars
    return raw[:max_chars] + f"... [truncated {overflow} chars; total={len(raw)}]"


def _normalize_preserving_newlines(text: str) -> str:
    """归一化空白但保留换行结构。"""
    lines = text.splitlines()
    return "\n".join(" ".join(line.split()) for line in lines if line.strip())


def to_public_progress(summary: str, next_step: str, *, max_chars: int = 120, is_error: bool = False) -> dict:
    sensitive_re = globals().get("_PROGRESS_SENSITIVE_RE")
    if sensitive_re is None:
        sensitive_re = re.compile(
            r"(api[_-]?key|token|password|secret|authorization|auth)",
            re.IGNORECASE,
        )
    clean_summary = sensitive_re.sub("[REDACTED]", str(summary or ""))
    clean_next_step = sensitive_re.sub("[REDACTED]", str(next_step or ""))
    clean_summary = " ".join(clean_summary.split())
    # 多行内容（如 TodoWrite）保留换行结构
    has_newlines = "\n" in clean_next_step
    clean_next_step = _normalize_preserving_newlines(clean_next_step) if has_newlines else " ".join(clean_next_step.split())
    if not is_error:
        clean_summary = _truncate_progress_text(clean_summary, max_chars)
        if not has_newlines:
            clean_next_step = _truncate_progress_text(clean_next_step, max_chars)
    return {"summary": clean_summary, "next_step": clean_next_step}


_PROGRESS_TRUE_VALUES = {"1", "true", "on", "yes"}
_PROGRESS_KNOWN_AGENTS = {"plan_agent", "writer_agent", "graph_agent"}


def _env_key_for_agent(agent: str) -> str:
    return f"NOVEL_AGENT_PROGRESS_{agent.upper().replace('-', '_')}"


class ProgressReporter:
    def __init__(
        self,
        *,
        min_interval_sec: int = 0,
        max_chars: int = 120,
        now_fn=None,
        emit_fn=None,
    ):
        self.max_chars = max(32, int(max_chars))
        self._emit_fn = emit_fn or safe_print_text
        self._enabled_agents: set[str] = {"lead"}
        for agent_name in _PROGRESS_KNOWN_AGENTS:
            val = os.environ.get(_env_key_for_agent(agent_name), "")
            if val.strip().lower() in _PROGRESS_TRUE_VALUES:
                self._enabled_agents.add(agent_name)

    def is_agent_enabled(self, agent: str) -> bool:
        return agent in self._enabled_agents

    def emit_tool_start(self, agent: str, tool_name: str, tool_input: dict | None = None) -> None:
        if agent not in self._enabled_agents:
            return
        display = _format_tool_display(tool_name, tool_input)
        sys.stdout.write("\n")
        self._emit_fn(f"[{agent}] {display}")

    def emit(
        self,
        agent: str,
        phase: str,
        summary: str,
        next_step: str,
        *,
        force: bool = False,
        is_error: bool = False,
        error_text: str = "",
    ) -> bool:
        if agent not in self._enabled_agents:
            return False
        payload = to_public_progress(
            summary,
            next_step,
            max_chars=self.max_chars,
            is_error=is_error,
        )
        if payload['next_step']:
            line = f"[{agent}] {phase}: {payload['summary']} -> {payload['next_step']}"
        else:
            line = f"[{agent}] {phase}: {payload['summary']}"
        if is_error and error_text:
            line = line + "\n" + str(error_text)
        self._emit_fn(line)
        return True


def _render_todo_progress(output: str) -> str:
    """将 TodoWrite 的 render() 输出格式化为带状态标记的结构化展示。"""
    lines = [line.strip() for line in str(output or "").splitlines() if line.strip()]
    if not lines:
        return "（空列表）"
    formatted = []
    for line in lines:
        # 匹配 render() 产出的 [x] / [>] / [ ] 行
        if line.startswith("[>]"):
            formatted.append(f"  >> {line[4:]}")   # 进行中
        elif line.startswith("[x]"):
            formatted.append(f"  OK {line[4:]}")   # 已完成
        elif line.startswith("[ ]"):
            formatted.append(f"  -- {line[4:]}")   # 待办
        elif line.startswith("(") and "completed" in line:
            formatted.append(f"  {line}")           # 统计行
        else:
            formatted.append(f"  {line}")
    return "\n" + "\n".join(formatted)


def _tool_progress_snapshot(tool_name: str, output, status: str) -> tuple:
    if str(status) == "error":
        return (
            f"{tool_name} 执行失败",
            "检查错误并调整下一步",
            True,
            str(output or ""),
        )
    if str(status) == "blocked":
        return (
            f"{tool_name} 已阻止",
            "根据阻止原因调整工具输入",
            True,
            str(output or ""),
        )
    if str(tool_name) == "TodoWrite":
        return (
            "更新待办",
            _render_todo_progress(output),
            False,
            "",
        )
    if str(tool_name) == "task_list":
        text = str(output or "").strip()
        if not text or text == "No tasks.":
            return ("任务列表", "暂无任务", False, "")
        lines = text.splitlines()
        summary = f"共 {len(lines)} 项任务"
        formatted = []
        for line in lines:
            line = line.strip()
            if line.startswith("[x]"):
                formatted.append(f"  OK {line[4:]}")
            elif line.startswith("[>]"):
                formatted.append(f"  >> {line[4:]}")
            elif line.startswith("[ ]"):
                formatted.append(f"  -- {line[4:]}")
            else:
                formatted.append(f"  {line}")
        detail = "\n" + "\n".join(formatted)
        return (summary, detail, False, "")
    if str(tool_name) == "list_teammates":
        text = str(output or "").strip()
        if not text or text == "No teammates.":
            return ("队友列表", "暂无队友", False, "")
        lines = text.splitlines()
        formatted = []
        for line in lines:
            line = line.strip()
            if line.lower().startswith("team:"):
                formatted.append(f"  {line}")
            elif ":" in line:
                name_part, rest = line.split(":", 1)
                formatted.append(f"  - {name_part.strip()}: {rest.strip()}")
            else:
                formatted.append(f"  {line}")
        detail = "\n" + "\n".join(formatted)
        return ("队友列表", detail, False, "")
    if str(tool_name) == "read_inbox":
        text = str(output or "").strip()
        if '"messages": []' in text:
            return ("检查收件箱", "收件箱为空", False, "")
        try:
            data = json.loads(text)
            if isinstance(data, list):
                count = len(data)
                return ("检查收件箱", f"收到 {count} 条消息", False, "")
        except (json.JSONDecodeError, TypeError):
            pass
        return ("检查收件箱", text.splitlines()[0] if text else "完成", False, "")
    text = str(output or "").strip()
    if not text:
        return (
            f"{tool_name} 已完成",
            "继续执行后续步骤",
            False,
            "",
        )
    first_line = text.splitlines()[0].strip()
    extra_line_count = max(0, len(text.splitlines()) - 1)
    if extra_line_count:
        first_line = f"{first_line} (+{extra_line_count} lines)"
    return (
        f"{tool_name} 已完成",
        first_line,
        False,
        "",
    )


def emit_progress(
    agent: str,
    phase: str,
    summary: str,
    next_step: str,
    *,
    force: bool = False,
    is_error: bool = False,
    error_text: str = "",
) -> bool:
    reporter = globals().get("PROGRESS")
    if reporter is None or not hasattr(reporter, "emit"):
        return False
    return reporter.emit(
        agent=agent,
        phase=phase,
        summary=summary,
        next_step=next_step,
        is_error=is_error,
        error_text=error_text,
    )


class UserQuestionManager:
    def __init__(self, *, emit_fn=None, now_fn=None):
        self._emit_fn = emit_fn or safe_print_text
        self._now_fn = now_fn or time.time
        self._lock = threading.RLock()
        self._cond = threading.Condition(self._lock)
        self._pending = {}
        self._pending_order = []
        self._seq = 0

    def _next_id_locked(self) -> str:
        self._seq += 1
        return f"Q{self._seq:04d}"

    def _normalize_options(self, options) -> list:
        if not isinstance(options, list):
            return []
        normalized = []
        for item in options:
            text = str(item or "").strip()
            if text:
                normalized.append(text)
        return normalized

    def _build_entry_locked(self, agent: str, question: str, context: str = "", options: list = None) -> dict:
        now = float(self._now_fn())
        entry = {
            "id": self._next_id_locked(),
            "agent": str(agent or "").strip() or "unknown",
            "question": str(question or "").strip(),
            "context": str(context or "").strip(),
            "options": self._normalize_options(options),
            "created_at": now,
            "status": "pending",
            "answered_at": None,
            "answer": "",
            "source": "",
        }
        self._pending[entry["id"]] = entry
        self._pending_order.append(entry["id"])
        return entry

    def _emit_pending_question(self, entry: dict):
        lines = [
            f"[ask_user] {entry['id']} @{entry['agent']}: {entry['question']}",
        ]
        if entry.get("context"):
            lines.append(f"[ask_user] context: {entry['context']}")
        options = list(entry.get("options") or [])
        if options:
            lines.append(f"[ask_user] 选项：")
            for i, opt in enumerate(options, 1):
                lines.append(f"  {i}. {opt}")
        lines.append(
            f"[ask_user] 回答方式：直接输入可答复唯一待答问题，或使用 /answer {entry['id']} <内容>"
        )
        for line in lines:
            self._emit_fn(line)

    def ask_direct(
        self,
        agent: str,
        question: str,
        context: str = "",
        options: list = None,
        input_fn=input,
    ) -> dict:
        question_text = str(question or "").strip()
        if not question_text:
            return {"ok": False, "error": "question_required"}
        context_text = str(context or "").strip()
        option_list = self._normalize_options(options)
        prompt_lines = [f"[ask_user] @{str(agent or '').strip() or 'lead'}: {question_text}"]
        if context_text:
            prompt_lines.append(f"context: {context_text}")
        if option_list:
            prompt_lines.append("选项：")
            for i, opt in enumerate(options, 1):
                prompt_lines.append(f"  {i}. {opt}")
        prompt_lines.append("answer> ")
        answer = str(input_fn("\n".join(prompt_lines)))
        return {
            "ok": True,
            "question_id": None,
            "agent": str(agent or "").strip() or "lead",
            "question": question_text,
            "answer": answer,
            "source": "interactive_prompt",
        }

    def ask_and_wait(
        self,
        agent: str,
        question: str,
        context: str = "",
        options: list = None,
    ) -> dict:
        question_text = str(question or "").strip()
        if not question_text:
            return {"ok": False, "error": "question_required"}
        with self._cond:
            entry = self._build_entry_locked(agent, question_text, context=context, options=options)
        self._emit_pending_question(entry)
        with self._cond:
            while entry.get("status") == "pending":
                self._cond.wait()
            return {
                "ok": True,
                "question_id": entry.get("id"),
                "agent": entry.get("agent"),
                "question": entry.get("question"),
                "answer": entry.get("answer", ""),
                "source": entry.get("source", ""),
            }

    def submit_answer(self, answer: str, question_id: str = "", source: str = "manual") -> dict:
        answer_text = str(answer or "")
        if not answer_text.strip():
            return {"ok": False, "error": "answer_required"}
        qid = str(question_id or "").strip()
        src = str(source or "").strip() or "manual"
        with self._cond:
            if qid:
                entry = self._pending.get(qid)
                if not entry:
                    return {"ok": False, "error": "question_not_found", "question_id": qid}
            else:
                pending_ids = [item for item in self._pending_order if item in self._pending]
                if not pending_ids:
                    return {"ok": False, "error": "no_pending_questions"}
                if len(pending_ids) > 1:
                    return {
                        "ok": False,
                        "error": "multiple_pending_questions",
                        "pending_ids": pending_ids,
                    }
                qid = pending_ids[0]
                entry = self._pending[qid]
            entry["answer"] = answer_text
            entry["source"] = src
            entry["status"] = "answered"
            entry["answered_at"] = float(self._now_fn())
            self._pending.pop(qid, None)
            self._pending_order = [item for item in self._pending_order if item != qid]
            self._cond.notify_all()
            return {
                "ok": True,
                "question_id": qid,
                "agent": entry.get("agent"),
                "question": entry.get("question"),
                "answer": answer_text,
                "source": src,
            }

    def pending_snapshot(self) -> list:
        with self._lock:
            items = []
            for qid in self._pending_order:
                entry = self._pending.get(qid)
                if not entry:
                    continue
                items.append(
                    {
                        "id": entry.get("id"),
                        "agent": entry.get("agent"),
                        "question": entry.get("question"),
                        "context": entry.get("context"),
                        "options": list(entry.get("options") or []),
                        "created_at": entry.get("created_at"),
                    }
                )
            return items

    def render_pending(self) -> str:
        pending = self.pending_snapshot()
        if not pending:
            return "(no pending user questions)"
        lines = []
        for item in pending:
            line = f"{item['id']} @{item['agent']}: {item['question']}"
            if item.get("context"):
                line = line + f" | context={item['context']}"
            options = list(item.get("options") or [])
            if options:
                line = line + f" | options={' | '.join(options)}"
            lines.append(line)
        return "\n".join(lines)


def build_agent_log_context(
    agent_name: str,
    agent_kind: str,
    *,
    agent_role: str = None,
    agent_type: str = None,
    agent_run_id: str = None,
    round_index: int = None,
    prompt_name: str = None,
    fixed_teammate: bool = None,
    caller_name: str = None,
    caller_is_fixed: bool = None,
) -> dict:
    payload = {
        "agent_name": str(agent_name),
        "agent_kind": str(agent_kind),
    }
    if agent_role is not None:
        payload["agent_role"] = str(agent_role)
    if agent_type is not None:
        payload["agent_type"] = str(agent_type)
    if agent_run_id is not None:
        payload["agent_run_id"] = str(agent_run_id)
    if round_index is not None:
        payload["round_index"] = int(round_index)
    if prompt_name is not None:
        payload["prompt_name"] = str(prompt_name)
    if fixed_teammate is not None:
        payload["fixed_teammate"] = bool(fixed_teammate)
    if caller_name is not None:
        payload["caller_name"] = str(caller_name)
    if caller_is_fixed is not None:
        payload["caller_is_fixed"] = bool(caller_is_fixed)
    return payload


def snapshot_usage(response) -> dict:
    usage = getattr(response, "usage", None)
    if usage is None:
        return {}
    return {
        "input_tokens": getattr(usage, "input_tokens", None),
        "output_tokens": getattr(usage, "output_tokens", None),
        "cache_creation_input_tokens": getattr(usage, "cache_creation_input_tokens", None),
        "cache_read_input_tokens": getattr(usage, "cache_read_input_tokens", None),
    }


_FULL_TOOL_OUTPUT_LOG_NAMES = {"graph_read_cypher"}


def _stable_json_text(value) -> str:
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
    except Exception:
        return str(value)


def summarize_log_value(value, *, preview_chars: int = 320) -> dict:
    raw = _stable_json_text(value)
    preview = raw[:preview_chars]
    if len(raw) > preview_chars:
        preview = preview + f"... [truncated {len(raw) - preview_chars} chars; total={len(raw)}]"
    return {
        "sha256": hashlib.sha256(raw.encode("utf-8")).hexdigest(),
        "chars": len(raw),
        "preview": preview,
    }


def tool_output_log_fields(tool_name: str, output, status: str) -> dict:
    # Preserve full graph evidence output; compact everything else unless it's an error/blocked case.
    if str(tool_name or "") in _FULL_TOOL_OUTPUT_LOG_NAMES or str(status) != "ok":
        return {"output_mode": "full", "output": output}
    return {"output_mode": "meta", "output_meta": summarize_log_value(output)}


# === SECTION: base_tools ===
def safe_path(p: str) -> Path:
    path = (WORKDIR / p).resolve()
    if not path.is_relative_to(WORKDIR):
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
        r = subprocess.run(command, shell=True, cwd=WORKDIR,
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
    result = check_permission(PERMISSIONS_CONFIG, role, "read", target, WORKDIR)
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
        result = check_permission(PERMISSIONS_CONFIG, role, "write", target, WORKDIR)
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
    result = check_permission(PERMISSIONS_CONFIG, role, "write", target, WORKDIR)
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
    return read_finalization_chapter_id(WORKDIR)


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
    result = check_permission(PERMISSIONS_CONFIG, role, "write", target, WORKDIR)
    if not result.allowed:
        return f"Error: {result.reason or _WRITE_DENY_DEFAULT}"
    # 使用支持模糊匹配的 edit_file（参照 opencode 实现）
    edit_result = _edit_file_fuzzy(
        path=str(target),
        old_string=old_string,
        new_string=new_string,
        replace_all=replace_all,
        workdir=str(WORKDIR),
    )
    return edit_result + path_note


def run_get_ledger_brief(current_chapter: str, ledger_types: list = None,
                         include_locked: bool = True) -> str:
    return build_ledger_brief(
        LEDGER_ROOT,
        current_chapter=current_chapter,
        ledger_types=ledger_types,
        include_locked=include_locked,
    )


def run_update_ledgers(chapter_id: str, actions: list) -> str:
    result = apply_ledger_updates(LEDGER_ROOT, chapter_id=chapter_id, actions=actions)
    return json.dumps(result, ensure_ascii=False, indent=2)


def run_resolve_character_ids(names: list) -> str:
    result = build_character_id_resolution(WORKDIR, names=names)
    return json.dumps(result, ensure_ascii=False, indent=2)


def run_get_character_cards(character_ids: list) -> str:
    return build_character_cards(WORKDIR, character_ids=character_ids)


def run_validate_character_card_updates(chapter_id: str, actions: list) -> str:
    result = preview_character_card_updates(WORKDIR, chapter_id=chapter_id, actions=actions)
    return json.dumps(result, ensure_ascii=False, indent=2)


def run_update_character_cards(chapter_id: str, actions: list) -> str:
    result = apply_character_card_updates(WORKDIR, chapter_id=chapter_id, actions=actions)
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
        effective_actions, diagnostics = FINALIZATION.load_actions_with_diagnostics("graph")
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
        result = USER_QUESTIONS.ask_direct(
            agent_name,
            question,
            context=context or "",
            options=options,
        )
    else:
        result = USER_QUESTIONS.ask_and_wait(
            agent_name,
            question,
            context=context or "",
            options=options,
        )
    log_event(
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




# === SECTION: todos (s03) ===
class TodoManager:
    def __init__(self):
        self._items: dict[str, list] = {}  # agent_name -> items

    def update(self, items: list, agent_name: str = "unknown") -> str:
        validated, ip = [], 0
        for i, item in enumerate(items):
            content = str(item.get("content", "")).strip()
            status = str(item.get("status", "pending")).lower()
            af = str(item.get("activeForm", "")).strip()
            if not content: raise ValueError(f"Item {i}: content required")
            if status not in ("pending", "in_progress", "completed"):
                raise ValueError(f"Item {i}: invalid status '{status}'")
            if not af: raise ValueError(f"Item {i}: activeForm required")
            if status == "in_progress": ip += 1
            validated.append({"content": content, "status": status, "activeForm": af})
        if len(validated) > 20: raise ValueError("Max 20 todos")
        if ip > 1: raise ValueError("Only one in_progress allowed")
        self._items[agent_name] = validated
        return self.render(agent_name)

    def render(self, agent_name: str = "unknown") -> str:
        items = self._items.get(agent_name, [])
        if not items: return "No todos."
        lines = []
        for item in items:
            m = {"completed": "[x]", "in_progress": "[>]", "pending": "[ ]"}.get(item["status"], "[?]")
            suffix = f" <- {item['activeForm']}" if item["status"] == "in_progress" else ""
            lines.append(f"{m} {item['content']}{suffix}")
        done = sum(1 for t in items if t["status"] == "completed")
        lines.append(f"\n({done}/{len(items)} completed)")
        return "\n".join(lines)

    def has_open_items(self, agent_name: str = "unknown") -> bool:
        items = self._items.get(agent_name, [])
        return any(item.get("status") != "completed" for item in items)


# === SECTION: subagent (s04) ===
def _subagent_tool_schema(name: str) -> dict:
    if name == "bash":
        return {
            "name": "bash",
            "description": "Run command.",
            "input_schema": {
                "type": "object",
                "properties": {"command": {"type": "string"}},
                "required": ["command"],
            },
        }
    if name == "read_file":
        return {
            "name": "read_file",
            "description": "读取文件或目录内容。每行带行号前缀。默认读 2000 行，用 start_line + limit 分段读取。",
            "input_schema": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "start_line": {"type": "integer", "description": "起始行号（1-based，默认 1）。"},
                    "limit": {"type": "integer", "description": "从 start_line 起最多读取的行数（默认 2000）。"},
                },
                "required": ["path"],
            },
        }
    if name == "write_file":
        return {
            "name": "write_file",
            "description": "Write file.",
            "input_schema": {
                "type": "object",
                "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
                "required": ["path", "content"],
            },
        }
    if name == "edit_file":
        return EDIT_FILE_TOOL_DEF
    if name == "graph_read_cypher":
        return {
            "name": "graph_read_cypher",
            "description": "Execute guarded read-only Cypher for graph investigation. Project-scoped data reads are required.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "cypher": {"type": "string"},
                    "params": {"type": "object"},
                    "limit": {"type": "integer"},
                },
                "required": ["cypher"],
            },
        }
    if name == "ask_user":
        return {
            "name": "ask_user",
            "description": "Ask the user a clarifying question and wait for the answer.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "question": {"type": "string"},
                    "context": {"type": "string"},
                    "options": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["question"],
            },
        }
    raise ValueError(f"Unknown subagent tool schema: {name}")


def _subagent_profile(agent_type: str) -> dict:
    requested = str(agent_type or "Explore").strip()
    profiles = {
        "Explore": {
            "prompt_name": "subagent_explore",
            "agent_role": "Explore",
            "tool_names": ["read_file", "ask_user"],
        },
        "general-purpose": {
            "prompt_name": "subagent_general",
            "agent_role": "general-purpose",
            "tool_names": ["read_file", "write_file", "edit_file", "ask_user"],
        },
    }
    return profiles.get(requested, profiles["Explore"])


def _subagent_effective_tool_names(profile: dict, caller_name: str = "") -> list[str]:
    tool_names = [str(name) for name in profile.get("tool_names", [])]
    if str(profile.get("agent_role", "")) != "general-purpose":
        return tool_names

    caller = str(caller_name or "").strip()
    if not caller or not is_fixed_teammate(caller):
        return tool_names

    allowed = set(fixed_teammate_tool_names(caller))
    return [name for name in tool_names if name in allowed]


def _subagent_profile_for_prompt_agent(agent_name: str):
    name = str(agent_name or "").strip().lower()
    lookup = {
        "subagent-explore": "Explore",
        "subagent-general-purpose": "general-purpose",
    }
    key = lookup.get(name)
    if not key:
        return None
    return _subagent_profile(key)


def _normalize_model_response(response):
    """SDK Message → AgentLoop 契约：属性对象、dict 化 content 块与 usage。

    AgentLoop 以 getattr 访问 response（stop_reason/content/usage），且要求
    content 块为 dict（tool_use 需 id/name/input，thinking 需 signature）、
    usage 为 dict（_merge_usage 调 .get()）。SDK 对象必须 model_dump；
    测试 fake 可直接传属性对象。
    """
    if hasattr(response, "model_dump"):
        return types.SimpleNamespace(**response.model_dump())
    return response


def _final_response_text(response) -> str:
    """提取响应中的文本块（兼容 dict 块与 SDK 属性块）。"""
    parts = []
    for block in getattr(response, "content", None) or []:
        if isinstance(block, dict):
            if block.get("type") == "text":
                parts.append(str(block.get("text") or ""))
        elif hasattr(block, "text"):
            parts.append(str(block.text))
    return "".join(parts)


class _CallbackModelClient:
    """通用 model client 适配器：把 call 闭包适配为 AgentLoop 的 model_client.call 契约。"""

    def __init__(self, call_fn):
        self._call_fn = call_fn

    def call(self, *, model, system, messages, tools, max_tokens):
        return self._call_fn(
            model=model, system=system, messages=messages, tools=tools, max_tokens=max_tokens,
        )


class TeammateInfraError(Exception):
    """teammate work 段的基建异常（PROMPTS/observe/TRACE/log_event 等）。

    与模型调用失败区分路由：基建异常走 model_error shutdown 路径，
    模型失败（stream 返回 None → RuntimeError）穿透到外层 except 递归自重启——
    与 legacy 中 try 块内/外异常的不同落点一致。
    """


def run_subagent(prompt: str, agent_type: str = "Explore", caller_name: str = "") -> str:
    summarize_log_fn = globals().get("summarize_log_value")
    if not callable(summarize_log_fn):
        summarize_log_fn = lambda value: {"sha256": None, "chars": len(str(value)), "preview": str(value)[:320]}
    tool_output_log_fields_fn = globals().get("tool_output_log_fields")
    if not callable(tool_output_log_fields_fn):
        tool_output_log_fields_fn = lambda _tool_name, output, _status: {"output_mode": "full", "output": output}
    current_model_id_fn = globals().get("current_model_id")
    if not callable(current_model_id_fn):
        current_model_id_fn = lambda: str(globals().get("MODEL", ""))
    begin_usage_scope_fn = globals().get("begin_usage_scope")
    if not callable(begin_usage_scope_fn):
        begin_usage_scope_fn = lambda _agent: None
    end_usage_scope_fn = globals().get("end_usage_scope")
    if not callable(end_usage_scope_fn):
        end_usage_scope_fn = lambda _scope: None
    observe_context_estimate_fn = globals().get("observe_context_estimate")
    if not callable(observe_context_estimate_fn):
        observe_context_estimate_fn = lambda *_args, **_kwargs: {}
    observe_context_actual_fn = globals().get("observe_context_actual")
    if not callable(observe_context_actual_fn):
        observe_context_actual_fn = lambda *_args, **_kwargs: {}
    emit_token_summary_fn = globals().get("emit_token_summary")
    if not callable(emit_token_summary_fn):
        emit_token_summary_fn = lambda *_args, **_kwargs: None
    snapshot_usage_fn = globals().get("snapshot_usage")
    if not callable(snapshot_usage_fn):
        snapshot_usage_fn = lambda _resp: {}
    subagent_token_budget_fn = globals().get("subagent_token_budget_for_profile")
    if not callable(subagent_token_budget_fn):
        subagent_token_budget_fn = lambda _agent_role: None

    def _token_int(value, default: int = 0) -> int:
        try:
            parsed = int(value)
        except (TypeError, ValueError):
            return int(default)
        return max(0, parsed)

    profile = _subagent_profile(agent_type)
    agent_role = str(profile["agent_role"])
    prompt_name = str(profile["prompt_name"])
    agent_name = f"subagent-{agent_role.lower().replace('_', '-')}"
    caller = str(caller_name or "").strip()
    caller_is_fixed = bool(caller and is_fixed_teammate(caller))
    tool_names = _subagent_effective_tool_names(profile, caller)
    sub_tools = [_subagent_tool_schema(name) for name in tool_names]
    if globals().get("MCP_RUNTIME") is not None:
        sub_tools.extend(MCP_RUNTIME.tools_for_agent(agent_name))

    def _delegated_write(path: str, content: str) -> str:
        if caller_is_fixed:
            write_gate = getattr(globals().get("TEAM"), "_write_file_for_member", None)
            if callable(write_gate):
                return str(write_gate(caller, path, content))
        return run_write(path, content)

    def _delegated_edit(path: str, old_string: str, new_string: str,
                        replace_all: bool = False) -> str:
        if caller_is_fixed:
            edit_gate = getattr(globals().get("TEAM"), "_edit_file_for_member", None)
            if callable(edit_gate):
                return str(edit_gate(caller, path, old_string, new_string, replace_all))
        return run_edit(path, old_string, new_string, replace_all)

    def _delegated_read(path: str, limit=None, start_line=None) -> str:
        if caller_is_fixed:
            read_gate = getattr(globals().get("TEAM"), "_read_file_for_member", None)
            if callable(read_gate):
                return str(read_gate(caller, path, limit, start_line))
        return run_read(path, limit, start_line)

    sub_handlers = {
        "bash": lambda **kw: run_bash(kw["command"]),
        "read_file": lambda **kw: _delegated_read(kw["path"], kw.get("limit"), kw.get("start_line")),
        "write_file": lambda **kw: _delegated_write(kw["path"], kw["content"]),
        "edit_file": lambda **kw: _delegated_edit(kw["path"], kw["old_string"], kw["new_string"], kw.get("replace_all", False)),
        "graph_read_cypher": lambda **kw: run_graph_read_cypher(kw["cypher"], kw.get("params"), kw.get("limit")),
        "ask_user": lambda **kw: run_ask_user(
            kw["question"],
            kw.get("context"),
            kw.get("options"),
            caller_name=caller or agent_name,
        ),
    }
    budget_limit = subagent_token_budget_fn(agent_role)
    if not isinstance(budget_limit, int) or budget_limit <= 0:
        budget_limit = None
    budget_used = 0
    budget_block_message = ""
    default_max_tokens = max_output_tokens_for_model(current_model_id_fn())
    usage_scope = begin_usage_scope_fn(agent_name)
    agent_run_id = f"sub-{uuid.uuid4().hex[:10]}"
    base_log_ctx = build_agent_log_context(
        agent_name,
        "subagent",
        agent_type=agent_role,
        agent_run_id=agent_run_id,
        prompt_name=prompt_name,
        caller_name=caller,
        caller_is_fixed=caller_is_fixed,
    )
    sub_msgs = [{"role": "user", "content": prompt}]
    resp = None
    tool_error_count = 0
    max_tool_errors = 5
    round_ctx = {"round_index": 0, "log_ctx": base_log_ctx, "trace_request_id": "", "tool_details": []}
    log_event(
        "agent_loop_start",
        "subagent",
        {**base_log_ctx, "tool_count": len(sub_tools), "max_rounds": 30, "budget_limit": budget_limit},
    )

    def _model_call(*, model, system, messages, tools, max_tokens):
        """每轮 pre-round 组装 + 委托 stream 包装 + 响应归一化。"""
        nonlocal budget_used, budget_block_message, resp
        round_ctx["round_index"] += 1
        round_log_ctx = {**base_log_ctx, "round_index": round_ctx["round_index"]}
        round_ctx["log_ctx"] = round_log_ctx
        request_max_tokens = default_max_tokens
        if budget_limit is not None:
            remaining_budget = max(0, int(budget_limit) - int(budget_used))
            if remaining_budget <= 0:
                budget_block_message = (
                    f"Subagent budget exceeded for '{agent_role}': budget={budget_limit}, used={budget_used}. "
                    f"Stopped before another model request."
                )
                log_event(
                    "subagent_budget_exceeded",
                    "subagent",
                    {
                        **round_log_ctx,
                        "budget_limit": budget_limit,
                        "budget_used": budget_used,
                        "remaining_budget": remaining_budget,
                        "request_skipped": True,
                    },
                )
                raise LoopExit("budget_exhausted")
            request_max_tokens = min(default_max_tokens, remaining_budget)

        system_prompt = PROMPTS.build(
            prompt_name,
            agent_name=agent_name,
            agent_role=agent_role,
            team_name=TEAM.config.get("team_name", "default"),
            runtime_context={
                "subagent_caller_name": caller,
                "subagent_caller_is_fixed": caller_is_fixed,
                "subagent_requested_profile": agent_role,
            },
        )
        model_id = current_model_id_fn()
        log_event(
            "model_request",
            "subagent",
            {
                **round_log_ctx,
                "model": model_id,
                "message_count": len(messages),
                "recent_message_count": min(2, len(messages)),
                "recent_messages_meta": summarize_log_fn(messages[-2:]),
                "system_prompt_len": len(system_prompt),
                "tool_count": len(sub_tools),
                "max_tokens": request_max_tokens,
            },
        )
        request_payload = {
            "system": system_prompt,
            "messages": messages,
            "tools": sub_tools,
            "max_tokens": request_max_tokens,
        }
        estimate_meta = observe_context_estimate_fn(
            agent_name,
            model_id,
            request_payload,
            request_max_tokens,
            scope=usage_scope,
        )
        input_estimate = _token_int((estimate_meta or {}).get("input_estimate"))
        if budget_limit is not None:
            projected_budget = int(budget_used) + int(input_estimate) + int(request_max_tokens)
            if projected_budget > int(budget_limit):
                budget_block_message = (
                    f"Subagent budget exceeded for '{agent_role}': budget={budget_limit}, used={budget_used}, "
                    f"next_input_estimate={input_estimate}, reserved_output={request_max_tokens}. "
                    f"Request blocked before model call."
                )
                log_event(
                    "subagent_budget_exceeded",
                    "subagent",
                    {
                        **round_log_ctx,
                        "budget_limit": budget_limit,
                        "budget_used": budget_used,
                        "next_input_estimate": input_estimate,
                        "reserved_output": request_max_tokens,
                        "request_skipped": True,
                    },
                )
                raise LoopExit("budget_exceeded")

        # Trace: 记录 subagent 请求
        trace_request_id = f"req_{uuid.uuid4().hex[:8]}"
        round_ctx["trace_request_id"] = trace_request_id
        if TRACE and TRACE.enabled:
            TRACE.log_request(
                agent=agent_name,
                request_id=trace_request_id,
                payload={
                    "model": model_id,
                    "system_prompt": system_prompt,
                    "tools": sub_tools,
                    "messages": messages,
                    "metadata": {
                        "system_prompt_len": len(system_prompt),
                        "tool_count": len(sub_tools),
                        "message_count": len(messages),
                    },
                },
            )
        trace_start_time = time.time()

        raw = stream_messages_create(
            model=model_id,
            system=system_prompt,
            messages=messages,
            tools=sub_tools,
            max_tokens=request_max_tokens,
            print_stream=_resolve_stream_enabled(agent_name),
            agent=agent_name,
        )
        if raw is None:
            raise RuntimeError("模型调用失败：未获得有效响应（重试耗尽或被中断）")
        resp = raw

        # Trace: 记录 subagent 响应
        if TRACE and TRACE.enabled:
            elapsed_ms = int((time.time() - trace_start_time) * 1000)
            TRACE.log_response(
                agent=agent_name,
                request_id=trace_request_id,
                response={
                    "stop_reason": getattr(raw, "stop_reason", "unknown"),
                    "usage": {
                        "input_tokens": getattr(raw.usage, "input_tokens", 0),
                        "output_tokens": getattr(raw.usage, "output_tokens", 0),
                        "cache_creation_input_tokens": getattr(raw.usage, "cache_creation_input_tokens", 0),
                        "cache_read_input_tokens": getattr(raw.usage, "cache_read_input_tokens", 0),
                    },
                    "content_summary": {
                        "text_blocks": sum(1 for b in raw.content if b.type == "text"),
                        "thinking_blocks": sum(1 for b in raw.content if b.type == "thinking"),
                        "tool_use_blocks": sum(1 for b in raw.content if b.type == "tool_use"),
                    },
                    "content": raw.content,
                    "duration_ms": elapsed_ms,
                },
            )

        usage_snapshot = snapshot_usage_fn(raw)
        observe_context_actual_fn(
            agent_name,
            model_id,
            int((estimate_meta or {}).get("payload_units") or 1),
            usage_snapshot,
            scope=usage_scope,
        )
        log_event(
            "model_response",
            "subagent",
            {
                **round_log_ctx,
                "model": model_id,
                "stop_reason": getattr(raw, "stop_reason", None),
                "usage": usage_snapshot,
                "content": getattr(raw, "content", None),
            },
        )
        if budget_limit is not None:
            usage_input = _token_int((usage_snapshot or {}).get("input_tokens"))
            usage_output = _token_int((usage_snapshot or {}).get("output_tokens"))
            consumed_input = usage_input if usage_input > 0 else input_estimate
            consumed_output = usage_output if usage_output > 0 else int(request_max_tokens)
            budget_used += int(consumed_input) + int(consumed_output)
        return _normalize_model_response(raw)

    def _dispatch(tool_name, tool_input):
        nonlocal tool_error_count
        round_log_ctx = round_ctx["log_ctx"]
        tool_started_at = time.time()
        tool_input = dict(tool_input or {})
        log_event(
            "tool_start",
            "subagent",
            {**round_log_ctx, "tool_name": tool_name, "tool_input": tool_input},
        )
        status = "ok"
        output = None
        tool_exc = None
        try:
            if globals().get("MCP_RUNTIME") is not None and MCP_RUNTIME.is_mcp_tool(tool_name):
                output = str(MCP_RUNTIME.call_tool(tool_name, tool_input, agent_name=agent_name))
            else:
                h = sub_handlers.get(tool_name, lambda **kw: "Unknown tool")
                output = str(run_with_timeout(h, **tool_input))
        except Exception as exc:
            status = "error"
            tool_error_count += 1
            tool_exc = exc
            _err_lines = [f"工具 {tool_name} 调用失败: {type(exc).__name__}: {exc}"]
            _err_lines.append(f"你传入的参数: {json.dumps(tool_input, ensure_ascii=False, default=str)}")
            _tool_def = next((t for t in TOOLS if t["name"] == tool_name), None)
            if _tool_def:
                _props = _tool_def.get("input_schema", {}).get("properties", {})
                _req = _tool_def.get("input_schema", {}).get("required", [])
                _err_lines.append(f"期望的参数: {json.dumps(_props, ensure_ascii=False, default=str)}")
                _err_lines.append(f"必填参数: {_req}")
            _err_lines.append("请根据上述信息修正参数后重试。")
            output = "\n".join(_err_lines)
        duration_ms = int((time.time() - tool_started_at) * 1000)
        log_event(
            "tool_end",
            "subagent",
            {
                **round_log_ctx,
                "tool_name": tool_name,
                "status": status,
                "duration_ms": duration_ms,
                "tool_input": tool_input,
                **tool_output_log_fields_fn(tool_name, output, status),
            },
        )
        round_ctx["tool_details"].append({"name": tool_name, "duration_ms": duration_ms, "status": status})
        if tool_exc is not None and tool_error_count > max_tool_errors:
            raise RuntimeError(
                f"Subagent tool failures exceeded limit ({max_tool_errors}). "
                f"Last error from {tool_name}: {tool_exc}"
            ) from tool_exc
        return ToolResult(output=str(output)[:50000], is_error=True if status == "error" else None)

    def _on_round_end(_messages):
        """轮末 trace 汇总（替代旧实现中变量缺失的 NameError 死块）。"""
        details = round_ctx["tool_details"]
        round_ctx["tool_details"] = []
        if TRACE and TRACE.enabled and details:
            TRACE.log_tool_summary(
                agent=agent_name,
                request_id=round_ctx["trace_request_id"],
                total_duration_ms=sum(int(d.get("duration_ms") or 0) for d in details),
                tool_count=len(details),
                tools=details,
            )

    termination_reason = "no_response"
    try:
        result = AgentLoop.run(AgentLoopConfig(
            system_prompt="",  # _model_call 每轮重建 system prompt
            messages=sub_msgs,
            tools=sub_tools,
            tool_dispatch=_dispatch,
            model_client=_CallbackModelClient(_model_call),
            model_id=current_model_id_fn(),
            context_window=context_window_for_model(current_model_id_fn()) or 0,
            max_output_tokens=default_max_tokens,
            # 错误熔断由 _dispatch 闭包自管（跨工具累计、第 6 次 raise，
            # 保持 legacy 语义）；骨架限流禁用。
            loop_policy=LoopPolicy(max_rounds=30, error_limit=9999, on_model_error="raise"),
            on_messages_changed=_on_round_end,
        ))
        sub_msgs[:] = result.messages
        if result.reason == "end_turn":
            termination_reason = "completed"
        elif result.reason == "max_rounds":
            termination_reason = "max_rounds"
        elif result.reason in ("budget_exhausted", "budget_exceeded"):
            termination_reason = result.reason
        elif result.reason == "interrupted":
            termination_reason = "interrupted"
            raise KeyboardInterrupt()
        else:
            termination_reason = result.reason
    except Exception as exc:
        termination_reason = "error"
        log_event(
            "agent_loop_error",
            "subagent",
            {**base_log_ctx, "error": str(exc)},
        )
        raise
    finally:
        emit_token_summary_fn(agent_name, current_model_id_fn(), scope=usage_scope)
        end_usage_scope_fn(usage_scope)
        log_event(
            "agent_shutdown",
            "subagent",
            {
                **base_log_ctx,
                "reason": termination_reason,
                "had_response": resp is not None,
                "budget_limit": budget_limit,
                "budget_used": budget_used,
            },
        )
    if budget_block_message:
        return budget_block_message
    if resp:
        return _final_response_text(resp) or "(no summary)"
    return "(subagent failed)"


# === SECTION: skills (s05) ===
class SkillLoader:
    def __init__(self, skills_dir: Path):
        self.skills = {}
        if skills_dir.exists():
            for f in sorted(skills_dir.rglob("SKILL.md")):
                text = f.read_text(encoding="utf-8")
                match = re.match(r"^---\n(.*?)\n---\n(.*)", text, re.DOTALL)
                meta, body = {}, text
                if match:
                    for line in match.group(1).strip().splitlines():
                        if ":" in line:
                            k, v = line.split(":", 1)
                            meta[k.strip()] = v.strip()
                    body = match.group(2).strip()
                name = meta.get("name", f.parent.name)
                # agent_callable 默认 true
                if "agent_callable" not in meta:
                    meta["agent_callable"] = "true"
                self.skills[name] = {"meta": meta, "body": body}

    def descriptions(self) -> str:
        if not self.skills: return "(no skills)"
        return "\n".join(f"  - {n}: {s['meta'].get('description', '-')}" for n, s in self.skills.items())

    def metadata(self) -> list:
        """返回 agent_callable=true 的 skill列表，用于 load_skill 工具。"""
        return [
            {"name": name, "description": skill["meta"].get("description", "-")}
            for name, skill in self.skills.items()
            if skill["meta"].get("agent_callable", "true").lower() == "true"
        ]

    def get_agent_target(self, name: str) -> str:
        """获取 skill的目标 agent，未指定返回 None。"""
        s = self.skills.get(name)
        if not s: return None
        return s["meta"].get("agent") or None

    def load(self, name: str) -> str:
        s = self.skills.get(name)
        if not s: return f"Error: Unknown skill '{name}'. Available: {', '.join(self.skills.keys())}"
        return f"<skill name=\"{name}\">\n{s['body']}\n</skill>"


# === SECTION: compression (s06) ===
def estimate_tokens(messages: list) -> int:
    return len(json.dumps(messages, default=str)) // 4

def auto_compact(messages: list) -> list:
    current_model_id_fn = globals().get("current_model_id")
    if not callable(current_model_id_fn):
        current_model_id_fn = lambda: str(globals().get("MODEL", ""))
    current_usage_scope_fn = globals().get("current_usage_scope")
    if not callable(current_usage_scope_fn):
        current_usage_scope_fn = lambda: None
    begin_usage_scope_fn = globals().get("begin_usage_scope")
    if not callable(begin_usage_scope_fn):
        begin_usage_scope_fn = lambda _agent: None
    end_usage_scope_fn = globals().get("end_usage_scope")
    if not callable(end_usage_scope_fn):
        end_usage_scope_fn = lambda _scope: None
    observe_context_estimate_fn = globals().get("observe_context_estimate")
    if not callable(observe_context_estimate_fn):
        observe_context_estimate_fn = lambda *_args, **_kwargs: {}
    observe_context_actual_fn = globals().get("observe_context_actual")
    if not callable(observe_context_actual_fn):
        observe_context_actual_fn = lambda *_args, **_kwargs: {}
    emit_token_summary_fn = globals().get("emit_token_summary")
    if not callable(emit_token_summary_fn):
        emit_token_summary_fn = lambda *_args, **_kwargs: None
    snapshot_usage_fn = globals().get("snapshot_usage")
    if not callable(snapshot_usage_fn):
        snapshot_usage_fn = lambda _resp: {}
    rule_compact_messages_fn = globals().get("rule_compact_messages")
    if not callable(rule_compact_messages_fn):
        rule_compact_messages_fn = lambda msgs, **_kwargs: {"messages": list(msgs), "changed": False, "tier": 2, "stats": {}}
    split_messages_for_summary_fn = globals().get("split_messages_for_summary")
    if not callable(split_messages_for_summary_fn):
        split_messages_for_summary_fn = lambda msgs, **_kwargs: (
            list(msgs[:-8]),
            list(msgs[-8:]),
            max(0, len(msgs) - 8),
        )
    extract_summary_text_fn = globals().get("extract_summary_text")
    if not callable(extract_summary_text_fn):
        extract_summary_text_fn = lambda text: str(text or "").strip()
    shrink_summary_delta_fn = globals().get("shrink_summary_delta")
    if not callable(shrink_summary_delta_fn):
        shrink_summary_delta_fn = lambda msgs: list(msgs[max(0, len(msgs) // 2):])
    TRANSCRIPT_DIR.mkdir(exist_ok=True)
    path = TRANSCRIPT_DIR / f"transcript_{int(time.time())}.jsonl"
    with open(path, "w", encoding="utf-8") as f:
        for msg in messages:
            f.write(json.dumps(msg, ensure_ascii=False, default=str) + "\n")
    usage_scope = current_usage_scope_fn()
    standalone_scope = False
    if usage_scope is None:
        usage_scope = begin_usage_scope_fn("compact")
        standalone_scope = True
    scope_agent = str((usage_scope or {}).get("agent") or "compact")
    model_id = current_model_id_fn()
    rule_result = rule_compact_messages_fn(
        messages,
        tier=2,
        protected_tail_messages=8,
    )
    source_messages = list(getattr(rule_result, "messages", None) or rule_result.get("messages") or list(messages))
    summary_delta, protected_tail, _protected_start = split_messages_for_summary_fn(
        source_messages,
        protected_tail_messages=8,
    )
    if not summary_delta:
        if standalone_scope:
            emit_token_summary_fn(scope_agent, model_id, scope=usage_scope)
            end_usage_scope_fn(usage_scope)
        return source_messages

    # 增量更新：提取旧摘要
    prev_summary_text = None
    prev_summary_index = None
    for idx in range(len(summary_delta) - 1, -1, -1):
        msg = summary_delta[idx]
        if str(msg.get("role")) != "user":
            continue
        content = msg.get("content")
        if isinstance(content, list):
            continue
        text = str(content or "")
        _tag_start = "<compressed_context>"
        _tag_end = "</compressed_context>"
        _si = text.find(_tag_start)
        _ei = text.find(_tag_end, _si + len(_tag_start)) if _si >= 0 else -1
        if _si >= 0 and _ei >= 0:
            prev_summary_text = text[_si + len(_tag_start):_ei].strip()
            prev_summary_index = idx
            break

    if prev_summary_index is not None:
        summary_messages = [m for i, m in enumerate(summary_delta) if i != prev_summary_index]
        if not summary_messages:
            if standalone_scope:
                emit_token_summary_fn(scope_agent, model_id, scope=usage_scope)
                end_usage_scope_fn(usage_scope)
            return source_messages
    else:
        summary_messages = list(summary_delta)

    response = None
    last_exc = None
    max_attempts = 3
    # 预算控制：min(8192, 模型配置的 max_output_tokens)
    max_output_tokens_fn = globals().get("max_output_tokens_for_model")
    if callable(max_output_tokens_fn):
        max_compaction_tokens = min(8192, max_output_tokens_fn(model_id))
    else:
        max_compaction_tokens = 8192
    try:
        for attempt in range(max_attempts):
            old_history_text = json.dumps(summary_messages, ensure_ascii=False, default=str)
            rules_text = (
                "Rules:\n"
                "- Preserve all non-tool user instructions exactly unless they are extremely long.\n"
                "- Preserve graph evidence with labels: graph-confirmed, source-text-only, unknown.\n"
                "- Do not turn unknown graph evidence into facts.\n"
                "- Do not invent node IDs, ledger IDs, chapter IDs, scene IDs, or timeline facts.\n"
                "- For ledger facts, keep concrete IDs and fields when present: use, taboo, linked, warnings.\n"
                "- For outline and character-card facts, include only what affects the current work.\n"
                "- Prefer current authoritative story sources over old assistant narration.\n"
                "- Treat read_file, outline, ledger, and character card tool outputs as rereadable sources.\n"
                "- Treat send_message to graph_agent as expensive graph evidence that should be preserved.\n"
                "- Treat TodoWrite, task, inbox, and team coordination results as stateful handoff data; do not assume they can be reread.\n"
                "- The protected tail will be appended after this summary, so do not repeat it verbatim.\n\n"
                "## Output Format\n"
                "Write the <summary> content using this exact structure:\n\n"
                "## 目标\n- [单句任务概述]\n\n"
                "## 约束与偏好\n- [用户约束、偏好、规格说明，或填写\"（无）\"]\n\n"
                "## 进展\n"
                "### 已完成\n- [已完成的工作，或填写\"（无）\"]\n\n"
                "### 进行中\n- [当前正在进行的工作，或填写\"（无）\"]\n\n"
                "### 受阻\n- [阻碍项，或填写\"（无）\"]\n\n"
                "## 关键决策\n- [决策内容及原因，或填写\"（无）\"]\n\n"
                "## 后续步骤\n- [有序的下一步行动，或填写\"（无）\"]\n\n"
                "## 关键上下文\n- [重要的技术事实、错误信息、待解决问题，或填写\"（无）\"]\n\n"
                "## 相关文件\n- [文件或目录路径：为什么重要，或填写\"（无）\"]\n"
            )
            if prev_summary_text:
                summary_prompt = (
                    "You are compacting a novel-agent session.\n\n"
                    "Write private reasoning in <analysis>. It will be discarded.\n"
                    "Write only durable handoff state in <summary>. The summary will replace old context.\n\n"
                    f"{rules_text}\n"
                    "<previous-summary>\n"
                    f"{prev_summary_text}\n"
                    "</previous-summary>\n\n"
                    "<old_history>\n"
                    f"{old_history_text}\n"
                    "</old_history>\n\n"
                    "Merge the previous summary with the new history.\n"
                    "Preserve still-true facts, remove stale ones, merge new developments."
                )
            else:
                summary_prompt = (
                    "You are compacting a novel-agent session.\n\n"
                    "Write private reasoning in <analysis>. It will be discarded.\n"
                    "Write only durable handoff state in <summary>. The summary will replace old context.\n\n"
                    f"{rules_text}\n"
                    "<old_history>\n"
                    f"{old_history_text}\n"
                    "</old_history>\n\n"
                    "Create a new anchored summary from the conversation history."
                )
            request_message = {"role": "user", "content": summary_prompt}
            request_payload = {
                "messages": [request_message],
                "max_tokens": max_compaction_tokens,
            }
            estimate_meta = observe_context_estimate_fn(
                scope_agent,
                model_id,
                request_payload,
                max_compaction_tokens,
                scope=usage_scope,
            )
            try:
                response = client.messages.create(
                    model=model_id,
                    messages=[request_message],
                    max_tokens=max_compaction_tokens,
                )
            except Exception as exc:
                last_exc = exc
                if attempt >= max_attempts - 1 or len(summary_messages) <= 1:
                    raise
                summary_messages = shrink_summary_delta_fn(summary_messages)
                continue
            usage_snapshot = snapshot_usage_fn(response)
            observe_context_actual_fn(
                scope_agent,
                model_id,
                int(estimate_meta.get("payload_units") or 1),
                usage_snapshot,
                scope=usage_scope,
            )
            raw_text = "".join(block.text for block in getattr(response, "content", []) if hasattr(block, "text"))
            summary = extract_summary_text_fn(raw_text)

            # Trace: 记录上下文压缩事件
            if TRACE and TRACE.enabled:
                before_tokens = sum(len(json.dumps(m, default=str)) for m in summary_messages) // 4
                after_tokens = len(summary) // 4
                TRACE.log_context_compaction(
                    agent=scope_agent,
                    before_tokens=before_tokens,
                    after_tokens=after_tokens,
                    tier=3,
                    summary=summary[:200] if summary else "",
                )

            return [
                {"role": "user", "content": f"<compressed_context>{summary}</compressed_context>"},
                *protected_tail,
                {"role": "user", "content": "Continue if you have next steps, or stop and ask for clarification if you are unsure how to proceed."},
            ]
        if last_exc is not None:
            raise last_exc
        return source_messages
    finally:
        if standalone_scope:
            emit_token_summary_fn(scope_agent, model_id, scope=usage_scope)
            end_usage_scope_fn(usage_scope)


# === SECTION: file_tasks (s07) ===
class TaskManager:
    def __init__(self):
        TASKS_DIR.mkdir(exist_ok=True)

    def _task_read_locked(self, fn, *args, **kwargs):
        return get_file_lock_manager().run_read_locked(str(TASKS_DIR), fn, *args, **kwargs)

    def _task_write_locked(self, fn, *args, **kwargs):
        return get_file_lock_manager().run_write_locked(str(TASKS_DIR), fn, *args, **kwargs)

    def _load_task_data(self, path: Path):
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            return None
        if not text.strip():
            return None
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return None

    def _next_id(self) -> int:
        ids = [int(f.stem.split("_")[1]) for f in TASKS_DIR.glob("task_*.json")]
        return max(ids, default=0) + 1

    def _load(self, tid: int) -> dict:
        p = TASKS_DIR / f"task_{tid}.json"
        if not p.exists(): raise ValueError(f"Task {tid} not found")
        return json.loads(p.read_text(encoding="utf-8"))

    def _save(self, task: dict):
        (TASKS_DIR / f"task_{task['id']}.json").write_text(json.dumps(task, ensure_ascii=False, indent=2), encoding="utf-8")

    def load_task(self, tid: int) -> dict:
        return self._load(tid)

    def create(self, subject: str, context: str, owner: str = None, blocked_by: list = None) -> str:
        def _create():
            if not context or not context.strip():
                raise ValueError("context is required and must not be empty")
            owner_name = str(owner or "").strip() or None
            # 验证 blocked_by 中的任务 ID 都存在
            if blocked_by:
                for tid in blocked_by:
                    self._load(tid)  # 如果不存在会抛出异常
            task = {"id": self._next_id(), "subject": subject, "context": context,
                    "status": "pending", "owner": owner_name, "blockedBy": blocked_by or []}
            self._save(task)
            return json.dumps(task, ensure_ascii=False, indent=2)

        return self._task_write_locked(_create)

    def get(self, tid: int) -> str:
        return self._task_read_locked(lambda: json.dumps(self._load(tid), ensure_ascii=False, indent=2))

    def update(self, tid: int, status: str = None,
               add_blocked_by: list = None, remove_blocked_by: list = None) -> str:
        def _update():
            task = self._load(tid)
            if status:
                task["status"] = status
                if status == "completed":
                    # 解除依赖此任务的其他任务的阻塞
                    for f in TASKS_DIR.glob("task_*.json"):
                        t = self._load_task_data(f)
                        if not t:
                            continue
                        if tid in t.get("blockedBy", []):
                            t["blockedBy"].remove(tid)
                            self._save(t)
                    # 自动删除已完成的任务文件
                    (TASKS_DIR / f"task_{tid}.json").unlink(missing_ok=True)
                    return f"Task {tid} completed and cleaned up"
                if status == "deleted":
                    (TASKS_DIR / f"task_{tid}.json").unlink(missing_ok=True)
                    return f"Task {tid} deleted"
            if add_blocked_by:
                for dep_id in add_blocked_by:
                    self._load(dep_id)  # 不存在会抛 ValueError（含已完成被删除的）
                task["blockedBy"] = list(set(task["blockedBy"] + add_blocked_by))
            if remove_blocked_by:
                task["blockedBy"] = [x for x in task["blockedBy"] if x not in remove_blocked_by]
            self._save(task)
            return json.dumps(task, ensure_ascii=False, indent=2)

        return self._task_write_locked(_update)

    def find_in_progress_by_owner(self, owner: str) -> list:
        result = []
        def _scan():
            for f in TASKS_DIR.glob("task_*.json"):
                task = self._load_task_data(f)
                if not task:
                    continue
                if task.get("status") == "in_progress" and task.get("owner") == owner:
                    result.append(task)
        self._task_read_locked(_scan)
        return result

    def list_all(self) -> str:
        tasks = []
        def _scan():
            nonlocal tasks
            tasks = [task for f in sorted(TASKS_DIR.glob("task_*.json")) if (task := self._load_task_data(f))]
        self._task_read_locked(_scan)
        if not tasks: return "No tasks."
        lines = []
        for t in tasks:
            m = {"pending": "[ ]", "in_progress": "[>]", "completed": "[x]"}.get(t["status"], "[?]")
            owner = f" @{t['owner']}" if t.get("owner") else ""
            blocked = f" (blocked by: {t['blockedBy']})" if t.get("blockedBy") else ""
            lines.append(f"{m} #{t['id']}: {t['subject']}{owner}{blocked}")
        return "\n".join(lines)

    def claim(self, tid: int, owner: str) -> str:
        def _claim():
            task = self._load(tid)
            # 检查是否有未完成的依赖
            blocked_by = task.get("blockedBy", [])
            if blocked_by:
                pending_deps = []
                for dep_id in blocked_by:
                    try:
                        dep_task = self._load(dep_id)
                        if dep_task.get("status") != "completed":
                            pending_deps.append(dep_id)
                    except ValueError:
                        pass  # 依赖任务已删除，视为完成
                if pending_deps:
                    return f"Task #{tid} is blocked by: {pending_deps}"
            task["owner"] = owner
            task["status"] = "in_progress"
            self._save(task)
            return f"Claimed task #{tid} for {owner}"

        return self._task_write_locked(_claim)

    def has_pending_tasks(self) -> bool:
        """返回任务板上是否有未完成的任务（pending 或 in_progress）。"""
        found = [False]
        def _check():
            found[0] = any(TASKS_DIR.glob("task_*.json"))
        self._task_read_locked(_check)
        return found[0]

    def reset_stale_tasks(self) -> list:
        reset_ids = []
        def _reset():
            for path in sorted(TASKS_DIR.glob("task_*.json")):
                task = self._load_task_data(path)
                if not task:
                    continue
                if task.get("status") == "in_progress":
                    task["status"] = "pending"
                    self._save(task)
                    reset_ids.append(str(task["id"]))
        self._task_write_locked(_reset)
        return reset_ids


# === SECTION: background (s08) ===
class BackgroundManager:
    def __init__(self):
        self.tasks = {}
        self.notifications = Queue()

    def run(self, command: str, timeout: int = 120) -> str:
        tid = str(uuid.uuid4())[:8]
        self.tasks[tid] = {"status": "running", "command": command, "result": None}
        threading.Thread(target=self._exec, args=(tid, command, timeout), daemon=True).start()
        return f"Background task {tid} started: {command[:80]}"

    def _exec(self, tid: str, command: str, timeout: int):
        try:
            r = subprocess.run(command, shell=True, cwd=WORKDIR,
                               capture_output=True, timeout=timeout)
            out_bytes = r.stdout + r.stderr
            try:
                output = out_bytes.decode("utf-8")
            except UnicodeDecodeError:
                output = out_bytes.decode("mbcs", errors="replace")
            output = output.strip()[:50000]
            self.tasks[tid].update({"status": "completed", "result": output or "(no output)"})
        except Exception as e:
            self.tasks[tid].update({"status": "error", "result": str(e)})
        self.notifications.put({"task_id": tid, "status": self.tasks[tid]["status"],
                                "result": self.tasks[tid]["result"][:500]})

    def check(self, tid: str = None) -> str:
        if tid:
            t = self.tasks.get(tid)
            return f"[{t['status']}] {t.get('result') or '(running)'}" if t else f"Unknown: {tid}"
        return "\n".join(f"{k}: [{v['status']}] {v['command'][:60]}" for k, v in self.tasks.items()) or "No bg tasks."

    def drain(self) -> list:
        notifs = []
        while not self.notifications.empty():
            notifs.append(self.notifications.get_nowait())
        return notifs


# === SECTION: messaging (s09) ===

class MessageBus:
    def __init__(self):
        INBOX_DIR.mkdir(parents=True, exist_ok=True)
        self._inbox_wake = threading.Event()
        self._reply_lock = threading.Lock()
        self._pending_replies = {}   # msg_id -> threading.Event
        self._reply_results = {}     # msg_id -> reply_msg dict
        self._reply_targets = {}     # teammate_name -> [msg_id, ...] (queue)
        self._incoming_pending = {}  # teammate_name -> [(msg_id, sender), ...]

    def send(self, sender: str, to: str, content: str,
             msg_type: str = "message", extra: dict = None, msg_id: str = None) -> str:
        if msg_id is None:
            msg_id = uuid.uuid4().hex[:12]
        msg = {"_msg_id": msg_id, "type": msg_type, "from": sender,
               "content": content, "timestamp": time.time()}
        if extra: msg.update(extra)
        with open(INBOX_DIR / f"{to}.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(msg, ensure_ascii=False) + "\n")
        reply_to = msg.get("reply_to")
        if reply_to:
            with self._reply_lock:
                if reply_to in self._pending_replies:
                    self._reply_results[reply_to] = msg
                    self._pending_replies[reply_to].set()
        self._inbox_wake.set()
        return f"Sent {msg_type} to {to} [msg_id={msg_id}]"

    def send_blocking(self, sender: str, to: str, content: str,
                      timeout: float = 360) -> dict:
        msg_id = uuid.uuid4().hex[:12]
        event = threading.Event()
        with self._reply_lock:
            self._pending_replies[msg_id] = event
        try:
            self.send(sender, to, content, msg_id=msg_id)
            if event.wait(timeout=timeout):
                with self._reply_lock:
                    return self._reply_results.pop(msg_id)
            else:
                return {"error": f"Timeout waiting for reply from {to}", "msg_id": msg_id}
        finally:
            with self._reply_lock:
                self._pending_replies.pop(msg_id, None)
                self._reply_results.pop(msg_id, None)

    def set_reply_target(self, name: str, msg_id: str):
        """Add msg_id to reply queue for the teammate."""
        self._reply_targets.setdefault(name, []).append(msg_id)

    def get_reply_target(self, name: str) -> str:
        """Pop next reply target from queue (FIFO)."""
        targets = self._reply_targets.get(name, [])
        return targets.pop(0) if targets else None

    def clear_reply_target(self, name: str):
        self._reply_targets.pop(name, None)

    def add_pending_incoming(self, name: str, msg_id: str, sender: str, content: str = "", msg_type: str = "message"):
        """Record pending message. Only non-reply messages are tracked."""
        if msg_type != "reply":  # reply 类型不记录 pending
            self._incoming_pending.setdefault(name, []).append((msg_id, sender, content))

    def mark_replied_from_send(self, sender: str, to: str):
        pending = self._incoming_pending.get(sender)
        if not pending:
            return
        for i, (_, frm, *_) in enumerate(pending):
            if frm == to:
                pending.pop(i)
                return

    def get_unreplied(self, name: str) -> list:
        return list(self._incoming_pending.get(name, []))

    def clear_unreplied(self, name: str):
        self._incoming_pending.pop(name, None)

    def read_inbox(self, name: str) -> list:
        path = INBOX_DIR / f"{name}.jsonl"
        if not path.exists(): return []
        msgs = [json.loads(line) for line in path.read_text(encoding='utf-8', errors='replace').strip().splitlines() if line.strip()]
        path.write_text("", encoding='utf-8')
        return msgs

    def peek_inbox(self, name: str) -> list:
        """Non-destructive read: returns messages without clearing the file."""
        path = INBOX_DIR / f"{name}.jsonl"
        if not path.exists():
            return []
        text = path.read_text(encoding='utf-8', errors='replace').strip()
        if not text:
            return []
        return [json.loads(line) for line in text.splitlines() if line.strip()]

    def broadcast(self, sender: str, content: str, names: list) -> str:
        count = 0
        for n in names:
            if n != sender:
                self.send(sender, n, content, "broadcast")
                count += 1
        return f"Broadcast to {count} teammates"


_REPLY_GUARD_MAX_REMINDERS = 2


def build_reply_reminder(unreplied: list, is_final: bool = False) -> str:
    lines = []
    for item in unreplied:
        msg_id, sender = item[0], item[1]
        lines.append(f"  - 来自 {sender} 的消息 (msg_id={msg_id}) 未回复")
    detail = "\n".join(lines)
    if is_final:
        return (
            f"<reply_guard>你有 {len(unreplied)} 条消息仍未回复，系统将自动发送兜底回复：\n"
            f"{detail}\n请在后续工作中注意及时回复消息。</reply_guard>"
        )
    return (
        f"<reply_guard>你有 {len(unreplied)} 条消息未回复，请调用 send_message 回复后再结束：\n"
        f"{detail}</reply_guard>"
    )


def build_auto_reply_content(original_content: str) -> str:
    return json.dumps({
        "auto_reply": True,
        "original_content": original_content,
        "note": "Teammate did not reply",
    }, ensure_ascii=False)


_TASK_GUARD_MAX_REMINDERS = 2


def build_task_completion_reminder(tasks: list) -> str:
    lines = []
    for t in tasks:
        lines.append(f"  - 任务 #{t['id']}: {t['subject']}")
    detail = "\n".join(lines)
    return (
        f"<task_guard>你有 {len(tasks)} 个任务处于 in_progress 但未标记完成，"
        f"请调用 task_update(task_id, status='completed') 标记完成后结束：\n"
        f"{detail}</task_guard>"
    )


def build_task_auto_complete_content(task_id: int, subject: str) -> str:
    return f"Task #{task_id} ({subject}) auto-completed by system: teammate did not mark it completed within expected turns."


class LeadInboxPoller:
    """Background thread that notifies when lead inbox has pending messages."""

    def __init__(self, bus, print_fn, prompt_session=None):
        self._bus = bus
        self._print_fn = print_fn
        self._active = threading.Event()
        self._running = False
        self._thread = None
        self.inbox_event = threading.Event()
        self._last_count = 0
        self._prompt_session = prompt_session

    def start(self):
        self._running = True
        self._active.set()
        self._thread = threading.Thread(target=self._poll_loop, daemon=True)
        self._thread.start()

    def stop(self):
        self._running = False
        self._active.set()

    def pause(self):
        self._active.clear()

    def resume(self):
        self._active.set()

    def _poll_loop(self):
        while self._running:
            time.sleep(POLL_INTERVAL)
            if not self._active.is_set():
                continue
            try:
                msgs = self._bus.peek_inbox("lead_agent")
                if msgs and len(msgs) > self._last_count:
                    new_count = len(msgs) - self._last_count
                    types = {m.get("type", "message") for m in msgs[self._last_count:]}
                    self._print_fn(
                        f"[lead-inbox] 收到 {new_count} 条新消息 "
                        f"({', '.join(types)})"
                    )
                    self._last_count = len(msgs)
                    self.inbox_event.set()
                    self._try_interrupt_prompt()
                elif not msgs:
                    self._last_count = 0
            except Exception:
                pass

    def _try_interrupt_prompt(self):
        """Interrupt the running prompt so the main loop can process inbox."""
        if not self._prompt_session:
            return
        try:
            app = self._prompt_session.app
            if app is not None:
                app.exit(result=None)
        except Exception:
            pass


# === SECTION: shutdown + plan tracking (s10) ===
shutdown_requests = {}
plan_requests = {}


# === SECTION: team (s09/s11) ===
class TeammateManager:
    def __init__(self, bus: MessageBus, task_mgr: TaskManager):
        TEAM_DIR.mkdir(exist_ok=True)
        self.bus = bus
        self.task_mgr = task_mgr
        self.config_path = TEAM_DIR / "config.json"
        self.config = self._load()
        self.threads = {}
        self._restart_counts = {}  # teammate_name -> 重启次数计数

    def _load(self) -> dict:
        if self.config_path.exists():
            return json.loads(self.config_path.read_text(encoding='utf-8'))
        return {"team_name": "default", "members": []}

    def _save(self):
        self.config_path.write_text(json.dumps(self.config, ensure_ascii=False, indent=2), encoding='utf-8')

    def _find(self, name: str) -> dict:
        for m in self.config["members"]:
            if m["name"] == name: return m
        return None

    def _is_thread_running(self, name: str) -> bool:
        thread = self.threads.get(name)
        return bool(thread and thread.is_alive())

    def _default_tool_names(self) -> list:
        return [
            "bash",
            "read_file",
            "write_file",
            "edit_file",
            "task",
            "ask_user",
            "send_message",
            "idle",
            "claim_task",
            "TodoWrite",
        ]

    def _tool_schemas_by_name(self, tool_names: list, agent_name: str = "") -> list:
        schema_map = {tool["name"]: tool for tool in TOOLS}
        tools = [schema_map[name] for name in tool_names if name in schema_map]
        if agent_name and globals().get("MCP_RUNTIME") is not None:
            tools.extend(MCP_RUNTIME.tools_for_agent(agent_name))
        return tools

    def tools_for_agent(self, name: str) -> list:
        if is_fixed_teammate(name):
            return self._tool_schemas_by_name(fixed_teammate_tool_names(name), agent_name=name)
        member = self._find(name)
        if member:
            return self._tool_schemas_by_name(self._default_tool_names(), agent_name=name)
        return []

    def _prompt_name_for(self, name: str) -> str:
        if is_fixed_teammate(name):
            return fixed_teammate_prompt(name) or "teammate"
        return "teammate"

    def _start_loop(self, name: str, role: str, prompt: str, start_in_idle: bool = False, initial_messages: list = None) -> bool:
        if self._is_thread_running(name):
            return False
        thread = threading.Thread(target=self._loop, args=(name, role, prompt, start_in_idle, initial_messages), daemon=True)
        self.threads[name] = thread
        thread.start()
        return True

    def spawn(self, name: str, role: str, prompt: str) -> str:
        if self._is_thread_running(name):
            return f"Error: '{name}' is currently running"
        member = self._find(name)
        if member:
            member["status"] = "working"
            member["role"] = role
            member["prompt"] = prompt
        else:
            member = {"name": name, "role": role, "status": "working", "prompt": prompt}
            self.config["members"].append(member)
        self._save()
        self._start_loop(name, role, prompt)
        return f"Spawned '{name}' (role: {role})"

    def _set_status(self, name: str, status: str):
        member = self._find(name)
        if member:
            member["status"] = status
            self._save()

    def _teammate_history_path(self, name: str) -> Path:
        """teammate 历史直接存到主会话目录下。"""
        session_store = globals().get("SESSION_STORE")
        logger = globals().get("LOGGER")
        if session_store is None or logger is None:
            return TEAM_DIR / f"teammate-{name}.jsonl"
        session_dir = session_store._find_session_dir(logger.session_id)
        if session_dir is None:
            return TEAM_DIR / f"teammate-{name}.jsonl"
        return session_dir / f"teammate-{name}.jsonl"

    def _load_member_history(self, name: str) -> list:
        path = self._teammate_history_path(name)
        if not path.exists():
            return []
        try:
            return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        except Exception:
            return []

    @staticmethod
    def _normalize_content(content):
        """将 Anthropic SDK ContentBlock 对象转为 JSON-safe dict。"""
        if content is None:
            return []
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            normalized = []
            for item in content:
                if hasattr(item, "model_dump"):
                    normalized.append(item.model_dump())
                elif isinstance(item, dict):
                    normalized.append(item)
                elif hasattr(item, "type"):
                    btype = getattr(item, "type", "")
                    if btype == "text":
                        normalized.append({"type": "text", "text": getattr(item, "text", "")})
                    elif btype == "tool_use":
                        normalized.append({
                            "type": "tool_use",
                            "id": getattr(item, "id", ""),
                            "name": getattr(item, "name", ""),
                            "input": getattr(item, "input", {}),
                        })
                    elif btype == "tool_result":
                        entry = {
                            "type": "tool_result",
                            "tool_use_id": getattr(item, "tool_use_id", ""),
                            "content": getattr(item, "content", ""),
                        }
                        if getattr(item, "is_error", None) is not None:
                            entry["is_error"] = item.is_error
                        normalized.append(entry)
                    else:
                        normalized.append({"type": btype})
                else:
                    normalized.append(item)
            return normalized
        return content

    def _append_member_history(self, name: str, messages: list):
        if not messages or not self._find(name):
            return
        path = self._teammate_history_path(name)
        try:
            with path.open("a", encoding="utf-8") as f:
                for msg in messages:
                    normalized = {
                        "role": msg.get("role", ""),
                        "content": self._normalize_content(msg.get("content")),
                    }
                    f.write(json.dumps(normalized, ensure_ascii=False) + "\n")
        except Exception:
            pass

    def ensure_fixed_teammates(self) -> str:
        reset_members = []
        started = []
        for name in fixed_teammate_names():
            role = fixed_teammate_role(name) or "teammate"
            prompt = f"You are {name}. Work only on tasks owned by {name}."
            member = self._find(name)
            if member is None:
                self.config["members"].append({"name": name, "role": role, "status": "idle", "prompt": prompt})
            else:
                member["role"] = role
                member["prompt"] = prompt
                if member.get("status") not in ("idle", "shutdown"):
                    reset_members.append(name)
                member["status"] = "idle"
        self._save()

        for name in fixed_teammate_names():
            member = self._find(name)
            role = member.get("role", fixed_teammate_role(name)) if member else fixed_teammate_role(name)
            prompt = member.get("prompt", f"You are {name}. Work only on tasks owned by {name}.") if member else f"You are {name}. Work only on tasks owned by {name}."
            started_now = self._start_loop(
                name,
                role,
                prompt,
                start_in_idle=True,
                initial_messages=self._load_member_history(name),
            )
            if started_now:
                self._set_status(name, "idle")
                started.append(name)

        reset_txt = f" reset={','.join(reset_members)}" if reset_members else ""
        started_txt = f" started={','.join(started)}" if started else " started=none"
        return f"Fixed teammates ensured.{started_txt}{reset_txt}"

    def restart_fixed_teammates(self) -> str:
        """关闭所有正在运行的 fixed teammate 线程并重新启动，清空对话历史。"""
        shutdown_names = []
        still_alive = []

        # 1. 向所有在运行的 fixed teammate 发送 shutdown_request
        for name in fixed_teammate_names():
            if self._is_thread_running(name):
                self.bus.send("lead_agent", name, "Session restart — clearing history.", "shutdown_request")
                shutdown_names.append(name)

        # 2. 等待线程退出（最多 10 秒）
        for name in shutdown_names:
            thread = self.threads.get(name)
            if thread and thread.is_alive():
                thread.join(timeout=10)
                if thread.is_alive():
                    still_alive.append(name)

        # 3. 清理已退出的线程引用 + 删除旧历史文件
        for name in shutdown_names:
            if name not in still_alive:
                self.threads.pop(name, None)
            self._teammate_history_path(name).unlink(missing_ok=True)

        # 4. 重置重启计数器
        self._restart_counts.clear()

        # 5. 重新启动 fixed teammates（从空历史开始）
        restarted = self.ensure_fixed_teammates()

        shutdown_txt = f" shutdown={','.join(shutdown_names)}" if shutdown_names else " shutdown=none"
        alive_txt = f" still_alive={','.join(still_alive)}" if still_alive else ""
        return f"Teammate restart complete.{shutdown_txt}{alive_txt} | {restarted}"

    def restart_teammate(self, name: str, *, start_in_idle: bool = True) -> str:
        member = self._find(name)
        if member is None:
            return f"Error: teammate '{name}' not found"
        # 检查重启次数限制
        count = self._restart_counts.get(name, 0)
        if count >= 3:
            log_event("teammate_restart_limit_exceeded", "team", {"teammate": name, "restart_count": count})
            safe_print_text(f"[FATAL] teammate '{name}' 已重启 {count} 次，超过上限。终止进程以避免无限重启。")
            os._exit(1)
        role = member.get("role", fixed_teammate_role(name) or "teammate")
        prompt = member.get("prompt") or self._prompt_name_for(name) or f"You are {name}. Continue your assigned work."
        if self._is_thread_running(name):
            self.bus.send("lead_agent", name, "Lead requested a context-preserving restart.", "shutdown_request")
            thread = self.threads.get(name)
            if thread and thread.is_alive():
                thread.join(timeout=10)
                if thread.is_alive():
                    return f"Error: teammate '{name}' did not stop in time"
        self.threads.pop(name, None)
        history = self._load_member_history(name)
        # 追加重启通知，让 teammate 自动继续工作
        restart_msg = {"role": "user", "content": "<system>你已被 lead 重启。请根据上下文继续之前的工作。</system>"}
        history.append(restart_msg)
        self._append_member_history(name, [restart_msg])
        self._restart_counts[name] = count + 1
        self._set_status(name, "working")
        started = self._start_loop(name, role, prompt, start_in_idle=start_in_idle, initial_messages=history)
        if not started:
            return f"Error: teammate '{name}' is currently running"
        return f"Restarted teammate '{name}' with preserved context ({len(history)} messages, restart #{count + 1})"

    def _claim_task_for_member(self, name: str, task_id: int) -> str:
        task = self.task_mgr.load_task(task_id)
        if not can_claim_task(name, task):
            owner = str(task.get("owner") or "").strip()
            if owner and owner != name:
                return f"Error: Task #{task_id} is owned by {owner}"
            if is_fixed_teammate(name):
                return f"Error: {name} may only claim pending tasks owned by {name}"
            return f"Error: Task #{task_id} cannot be claimed"
        return self.task_mgr.claim(task_id, name)

    def _task_update_for_member(
        self,
        name: str,
        task_id: int,
        status: str = None,
        add_blocked_by: list = None,
        remove_blocked_by: list = None,
    ) -> str:
        task = self.task_mgr.load_task(task_id)
        if not can_update_task(name, task):
            return f"Error: {name} may only update tasks it owns"
        if status == "deleted":
            return f"Error: {name} may not delete tasks"
        result = self.task_mgr.update(task_id, status, add_blocked_by, remove_blocked_by)
        # 完成任务时自动通知 lead
        if status == "completed" and not result.startswith("Error"):
            try:
                subject = task.get("subject", "")
                self.bus.send(
                    name, "lead_agent",
                    f"[任务完成] #{task_id} {subject}",
                    msg_type="task_completed",
                )
            except Exception:
                pass
        return result

    def _write_file_for_member(self, name: str, path: str, content: str) -> str:
        base = run_write(path, content, role=name)
        if name == "writer_agent" and not base.startswith("Error:"):
            try:
                resolved = safe_path(path)
                norm = resolved.relative_to(WORKDIR).as_posix()
            except (ValueError, OSError):
                norm = path.replace("\\", "/")
                while norm.startswith("./"):
                    norm = norm[2:]
            domain = _TRIAL_TARGETS.get(norm)
            if domain is not None:
                try:
                    actions_data = json.loads(content)
                    actions = actions_data.get("actions", []) if isinstance(actions_data, dict) else []
                except (json.JSONDecodeError, TypeError):
                    return base
                chapter_id = _read_finalization_chapter_id()
                report = trial_apply(WORKDIR, LEDGER_ROOT, chapter_id, domain, actions)
                base = base + "\n" + format_trial_report(domain, chapter_id, report)
        return base

    def _read_file_for_member(self, name: str, path: str, limit: int = None,
                               start_line: int = None) -> str:
        return run_read(path, limit, start_line, role=name)

    def _edit_file_for_member(self, name: str, path: str, old_string: str,
                              new_string: str, replace_all: bool = False) -> str:
        base = run_edit(path, old_string, new_string, replace_all, role=name)
        if name == "writer_agent" and not base.startswith("Error:"):
            try:
                resolved = safe_path(path)
                norm = resolved.relative_to(WORKDIR).as_posix()
            except (ValueError, OSError):
                norm = path.replace("\\", "/")
                while norm.startswith("./"):
                    norm = norm[2:]
            domain = _TRIAL_TARGETS.get(norm)
            if domain is not None:
                try:
                    content = resolved.read_text(encoding="utf-8")
                    actions_data = json.loads(content)
                    actions = actions_data.get("actions", []) if isinstance(actions_data, dict) else []
                except (json.JSONDecodeError, TypeError, OSError):
                    return base
                chapter_id = _read_finalization_chapter_id()
                report = trial_apply(WORKDIR, LEDGER_ROOT, chapter_id, domain, actions)
                base = base + "\n" + format_trial_report(domain, chapter_id, report)
        return base

    def _dispatch_tool(self, name: str, tool_name: str, tool_input: dict) -> str:
        # 自动修正常见格式错误
        _tool_def = next((t for t in TOOLS if t["name"] == tool_name), None)
        if _tool_def:
            tool_input = _normalize_tool_input(tool_input, _tool_def.get("input_schema", {}))
        if tool_name == "TodoWrite":
            result = TODO.update(tool_input["todos"], agent_name=name)
            # 自动向 lead 播报队友 todo 进度
            try:
                progress = TODO.render(agent_name=name)
                self.bus.send(name, "lead_agent", f"[todo 进度]\n{progress}", msg_type="todo_progress")
            except Exception:
                pass  # 播报失败不影响正常流程
            return str(result)
        if tool_name == "send_message":
            recipient = tool_input.get("to", "")
            valid_recipients = set(self.member_names()) | {"lead_agent"}
            if recipient not in valid_recipients:
                return f"Error: 接收方 '{recipient}' 不存在。有效的接收方: {', '.join(sorted(valid_recipients))}"
            extra = {}
            reply_to = self.bus.get_reply_target(name)
            if reply_to:
                extra["reply_to"] = reply_to
            msg_type = tool_input.get("msg_type", "message")
            if tool_input.get("blocking"):
                result = self.bus.send_blocking(
                    name, tool_input["to"], tool_input["content"]
                )
                return json.dumps(result, ensure_ascii=False)
            else:
                return self.bus.send(name, tool_input["to"], tool_input["content"], msg_type=msg_type, extra=extra)
        if tool_name == "claim_task":
            return self._claim_task_for_member(name, int(tool_input["task_id"]))
        if tool_name == "task_update":
            return self._task_update_for_member(
                name,
                int(tool_input["task_id"]),
                tool_input.get("status"),
                tool_input.get("add_blocked_by"),
                tool_input.get("remove_blocked_by"),
            )
        if tool_name == "write_file":
            return self._write_file_for_member(name, tool_input["path"], tool_input["content"])
        if tool_name == "edit_file":
            return self._edit_file_for_member(
                name,
                tool_input["path"],
                tool_input["old_string"],
                tool_input["new_string"],
                tool_input.get("replace_all", False),
            )
        if tool_name == "read_file":
            return self._read_file_for_member(
                name,
                tool_input["path"],
                tool_input.get("limit"),
                tool_input.get("start_line"),
            )
        if tool_name == "task":
            return run_subagent(
                tool_input["prompt"],
                tool_input.get("agent_type", "Explore"),
                caller_name=name,
            )
        if tool_name == "ask_user":
            return run_ask_user(
                tool_input["question"],
                tool_input.get("context"),
                tool_input.get("options"),
                caller_name=name,
            )
        if globals().get("MCP_RUNTIME") is not None and MCP_RUNTIME.is_mcp_tool(tool_name):
            return MCP_RUNTIME.call_tool(tool_name, tool_input, agent_name=name)
        handler = TOOL_HANDLERS.get(tool_name)
        if not handler:
            return f"Unknown tool: {tool_name}"
        return str(handler(**tool_input))

    def _check_exit_guards(self, name, messages, round_index, base_log_ctx,
                           progress_emit_fn, log_event, rounds_without_todo=0) -> bool:
        """检查退出守卫（回复 + 任务 + 兜底）。返回 True 表示阻止进入 idle。"""
        # -- 回复守卫 --
        unreplied = self.bus.get_unreplied(name)
        if unreplied:
            reply_guard_count = getattr(self, '_reply_guard_count', {}).get(name, 0)
            if reply_guard_count >= _REPLY_GUARD_MAX_REMINDERS:
                for msg_id, sender, orig_content in unreplied:
                    self.bus.send(
                        name, sender,
                        build_auto_reply_content(orig_content),
                        msg_type="message",  # 自动回复使用 message 类型
                        extra={"reply_to": msg_id},
                    )
                self.bus.clear_unreplied(name)
                if hasattr(self, '_reply_guard_count'):
                    self._reply_guard_count.pop(name, None)
                log_event("reply_guard_auto_reply", "team", {
                    **base_log_ctx, "round_index": round_index,
                    "auto_replied_count": len(unreplied),
                    "recipients": [s for _, s in unreplied],
                })
                progress_emit_fn(name, "回复守卫", f"自动兜底回复 {len(unreplied)} 条消息", "继续进入 idle")
            else:
                if not hasattr(self, '_reply_guard_count'):
                    self._reply_guard_count = {}
                self._reply_guard_count[name] = reply_guard_count + 1
                messages.append({"role": "user", "content": build_reply_reminder(unreplied)})
                log_event("reply_guard_reminder", "team", {
                    **base_log_ctx, "round_index": round_index,
                    "reminder_count": reply_guard_count + 1,
                    "unreplied_count": len(unreplied),
                })
                progress_emit_fn(name, "回复守卫",
                    f"检测到 {len(unreplied)} 条未回复消息 ({reply_guard_count + 1}/{_REPLY_GUARD_MAX_REMINDERS})",
                    "注入提醒，继续处理")
                return True
        # -- 任务守卫 --
        owned_in_progress = self.task_mgr.find_in_progress_by_owner(name)
        if owned_in_progress:
            task_guard_count = getattr(self, '_task_guard_count', {}).get(name, 0)
            if task_guard_count >= _TASK_GUARD_MAX_REMINDERS:
                for t in owned_in_progress:
                    self.task_mgr.update(t["id"], "completed")
                if hasattr(self, '_task_guard_count'):
                    self._task_guard_count.pop(name, None)
                log_event("task_guard_auto_complete", "team", {
                    **base_log_ctx, "round_index": round_index,
                    "auto_completed": [t["id"] for t in owned_in_progress],
                })
                progress_emit_fn(name, "任务守卫", f"自动完成 {len(owned_in_progress)} 个任务", "继续进入 idle")
            else:
                if not hasattr(self, '_task_guard_count'):
                    self._task_guard_count = {}
                self._task_guard_count[name] = task_guard_count + 1
                messages.append({"role": "user", "content": build_task_completion_reminder(owned_in_progress)})
                log_event("task_guard_reminder", "team", {
                    **base_log_ctx, "round_index": round_index,
                    "reminder_count": task_guard_count + 1,
                    "task_count": len(owned_in_progress),
                })
                progress_emit_fn(name, "任务守卫",
                    f"检测到 {len(owned_in_progress)} 个未完成任务 ({task_guard_count + 1}/{_TASK_GUARD_MAX_REMINDERS})",
                    "注入提醒，继续处理")
                return True
        # -- 兜底检查：未读 inbox / 未认领 task / todo 过期 --
        fallback_count = getattr(self, '_exit_fallback_count', {}).get(name, 0)
        if fallback_count < _REPLY_GUARD_MAX_REMINDERS:
            pending_inbox = self.bus.peek_inbox(name)
            unclaimed_task = self._find_auto_claim_task(name)
            todo_stale = TODO.has_open_items(agent_name=name) and rounds_without_todo > 0
            if pending_inbox or unclaimed_task or todo_stale:
                if not hasattr(self, '_exit_fallback_count'):
                    self._exit_fallback_count = {}
                self._exit_fallback_count[name] = fallback_count + 1
                gaps = []
                if pending_inbox:
                    gaps.append(f"inbox 有 {len(pending_inbox)} 条未读消息")
                if unclaimed_task:
                    gaps.append(f"存在未认领任务 {unclaimed_task.get('id')}")
                if todo_stale:
                    gaps.append(f"待办已 {rounds_without_todo} 轮未更新且仍有开放项")
                messages.append({"role": "user", "content":
                    "<end_turn_fallback>检测到可能的遗漏，请勿直接结束本轮："
                    + "；".join(gaps)
                    + "。请调用相应工具处理后再次结束。</end_turn_fallback>"})
                log_event("end_turn_fallback", "team", {
                    **base_log_ctx, "round_index": round_index,
                    "fallback_count": fallback_count + 1,
                    "has_pending_inbox": bool(pending_inbox),
                    "has_unclaimed_task": bool(unclaimed_task),
                    "todo_stale": bool(todo_stale),
                    "gaps": gaps,
                })
                progress_emit_fn(name, "兜底检查",
                    f"检测到遗漏 ({fallback_count + 1}/{_REPLY_GUARD_MAX_REMINDERS})",
                    "注入提醒并继续处理")
                return True
        return False

    def _find_auto_claim_task(self, name: str) -> dict:
        candidate = None

        def _scan():
            nonlocal candidate
            for path in sorted(TASKS_DIR.glob("task_*.json")):
                try:
                    text = path.read_text(encoding="utf-8")
                except OSError:
                    continue
                if not text.strip():
                    continue
                try:
                    task = json.loads(text)
                except json.JSONDecodeError:
                    continue
                if can_auto_claim_task(name, task):
                    candidate = task
                    break

        get_file_lock_manager().run_read_locked(str(TASKS_DIR), _scan)
        if candidate:
            return candidate
        return None

    def _loop(self, name: str, role: str, prompt: str, start_in_idle: bool = False, initial_messages: list = None):
        summarize_log_fn = globals().get("summarize_log_value")
        if not callable(summarize_log_fn):
            summarize_log_fn = lambda value: {"sha256": None, "chars": len(str(value)), "preview": str(value)[:320]}
        tool_output_log_fields_fn = globals().get("tool_output_log_fields")
        if not callable(tool_output_log_fields_fn):
            tool_output_log_fields_fn = lambda _tool_name, output, _status: {"output_mode": "full", "output": output}
        current_model_id_fn = globals().get("current_model_id")
        if not callable(current_model_id_fn):
            current_model_id_fn = lambda: str(globals().get("MODEL", ""))
        begin_usage_scope_fn = globals().get("begin_usage_scope")
        if not callable(begin_usage_scope_fn):
            begin_usage_scope_fn = lambda _agent: None
        end_usage_scope_fn = globals().get("end_usage_scope")
        if not callable(end_usage_scope_fn):
            end_usage_scope_fn = lambda _scope: None
        observe_context_estimate_fn = globals().get("observe_context_estimate")
        if not callable(observe_context_estimate_fn):
            observe_context_estimate_fn = lambda *_args, **_kwargs: {}
        observe_context_actual_fn = globals().get("observe_context_actual")
        if not callable(observe_context_actual_fn):
            observe_context_actual_fn = lambda *_args, **_kwargs: {}
        emit_token_summary_fn = globals().get("emit_token_summary")
        if not callable(emit_token_summary_fn):
            emit_token_summary_fn = lambda *_args, **_kwargs: None
        progress_emit_fn = globals().get("emit_progress")
        if not callable(progress_emit_fn):
            progress_emit_fn = lambda *_args, **_kwargs: False
        plan_context_compaction_fn = globals().get("plan_context_compaction")
        if not callable(plan_context_compaction_fn):
            plan_context_compaction_fn = lambda **_kwargs: (
                {"tier": 0, "projected_ratio": None, "estimated_input_tokens": 0, "context_window": None},
                {},
            )
        rule_compact_messages_fn = globals().get("rule_compact_messages")
        tool_progress_snapshot_fn = globals().get("_tool_progress_snapshot")
        if not callable(tool_progress_snapshot_fn):
            tool_progress_snapshot_fn = lambda tool_name, output, status: (
                f"{tool_name} 完成",
                str(output or "")[:120],
                str(status) != "ok",
                str(output or ""),
            )

        def decision_value(decision, key: str, default=None):
            if isinstance(decision, dict):
                return decision.get(key, default)
            return getattr(decision, key, default)

        def result_value(result, key: str, default=None):
            if isinstance(result, dict):
                return result.get(key, default)
            return getattr(result, key, default)

        team_name = self.config["team_name"]
        prompt_name = self._prompt_name_for(name)
        fixed_teammate = is_fixed_teammate(name)
        agent_run_id = f"team-{uuid.uuid4().hex[:10]}"
        base_log_ctx = build_agent_log_context(
            name,
            "teammate",
            agent_role=role,
            agent_run_id=agent_run_id,
            prompt_name=prompt_name,
            fixed_teammate=fixed_teammate,
        )
        if initial_messages:
            messages = list(initial_messages)
        else:
            messages = [{"role": "user", "content": prompt or f"You are {name}. Continue your assigned work."}]
            self._append_member_history(name, messages)
        tools = self.tools_for_agent(name)
        skip_work_once = start_in_idle
        round_index = 0
        tool_error_count = 0
        rounds_without_todo = 0
        max_tool_errors = 5
        auto_tier3_failures = 0
        auto_tier3_disabled = False
        started_emitted = False
        idle_requested = False
        usage_scope = begin_usage_scope_fn(name)
        usage_scope_closed = False

        def append_message(message: dict):
            messages.append(message)
            self._append_member_history(name, [message])

        def close_usage_scope():
            nonlocal usage_scope_closed
            if usage_scope_closed:
                return
            emit_token_summary_fn(name, current_model_id_fn(), scope=usage_scope)
            end_usage_scope_fn(usage_scope)
            usage_scope_closed = True

        def reset_usage_scope():
            nonlocal usage_scope
            nonlocal usage_scope_closed
            close_usage_scope()
            usage_scope = begin_usage_scope_fn(name)
            usage_scope_closed = False

        # -- AgentLoop 闭包共享状态（teammate work 段） --
        seg_state = {
            "idle_requested": False,
            "used_todo": False,
            "round_tool_details": [],
            "round_tool_total_ms": 0,
            "round_log_ctx": base_log_ctx,
            "trace_request_id": "",
            "shutdown_request_id": None,
            "phase": "model",  # "model" | "dispatch" | "round_end"
        }
        persisted_cursor = len(messages)

        def _persist_new_messages(current_messages):
            """游标式增量落盘 current_messages 中的新增消息。

            压缩导致列表缩短时视既存部分为已落盘（legacy 日志本就不记压缩）。
            """
            nonlocal persisted_cursor
            if len(current_messages) < persisted_cursor:
                persisted_cursor = len(current_messages)
            new_msgs = current_messages[persisted_cursor:]
            if new_msgs:
                self._append_member_history(name, new_msgs)
            persisted_cursor = len(current_messages)

        def _model_call(*, model, system, messages, tools, max_tokens):
            """每轮：inbox 注入 / prompt 重建 / 压缩 / 观测 / trace + stream 调用 + 归一化。"""
            nonlocal round_index, auto_tier3_failures, auto_tier3_disabled
            seg_state["phase"] = "model"
            inbox = self.bus.read_inbox(name)
            if inbox:
                log_event(
                    "agent_inbox_messages",
                    "team",
                    {**base_log_ctx, "phase": "work", "count": len(inbox), "messages": inbox},
                )
            for msg in inbox:
                incoming_msg_id = msg.get("_msg_id")
                if incoming_msg_id:
                    self.bus.set_reply_target(name, incoming_msg_id)
                    if msg.get("type") != "shutdown_request":
                        self.bus.add_pending_incoming(name, incoming_msg_id, msg.get("from", ""), msg.get("content", ""), msg.get("type", "message"))
                if msg.get("type") == "shutdown_request":
                    seg_state["shutdown_request_id"] = msg.get("request_id")
                    raise LoopExit("shutdown_request")
                messages.append({"role": "user", "content": json.dumps(msg, ensure_ascii=False)})
            if inbox:
                progress_emit_fn(
                    name,
                    "消息",
                    f"收到 {len(inbox)} 条消息",
                    "",
                )
            try:
                sys_prompt = PROMPTS.build(
                    prompt_name,
                    agent_name=name,
                    agent_role=role,
                    team_name=team_name,
                    runtime_context={
                        "novel_context": _get_novel_context(),
                        "graph_project_id": ACTIVE_GRAPH_PROJECT_ID or "未配置",
                    },
                )
                round_index += 1
                round_log_ctx = {**base_log_ctx, "round_index": round_index}
                seg_state["round_log_ctx"] = round_log_ctx
                log_event(
                    "model_request",
                    "team",
                    {
                        **round_log_ctx,
                        "model": current_model_id_fn(),
                        "message_count": len(messages),
                        "recent_message_count": min(2, len(messages)),
                        "recent_messages_meta": summarize_log_fn(messages[-2:]),
                        "system_prompt_len": len(sys_prompt),
                        "tool_count": len(tools),
                    },
                )
                model_id = current_model_id_fn()
                _mot = max_output_tokens_for_model(model_id)
                request_payload = {
                    "system": sys_prompt,
                    "messages": messages,
                    "tools": tools,
                    "max_tokens": _mot,
                }
                if fixed_teammate:
                    compaction_decision, before_compaction_estimate = plan_context_compaction_fn(
                        model_id=model_id,
                        payload=request_payload,
                        max_output_tokens=_mot,
                        scope=usage_scope,
                    )
                    requested_tier = int(decision_value(compaction_decision, "tier", 0) or 0)
                    if requested_tier >= 3 and not auto_tier3_disabled:
                        try:
                            compacted_messages = auto_compact(messages)
                        except Exception as exc:
                            auto_tier3_failures += 1
                            if auto_tier3_failures >= 3:
                                auto_tier3_disabled = True
                            log_event(
                                "context_compaction",
                                "team",
                                {
                                    **round_log_ctx,
                                    "agent": name,
                                    "tier": 3,
                                    "requested_tier": requested_tier,
                                    "before_estimate": int((before_compaction_estimate or {}).get("input_estimate") or 0),
                                    "error": str(exc),
                                    "summary_called": True,
                                    "changed": False,
                                    "circuit_open": auto_tier3_disabled,
                                    "consecutive_failures": auto_tier3_failures,
                                },
                            )
                            progress_emit_fn(
                                name,
                                "上下文压缩",
                                f"Tier3 失败 ({auto_tier3_failures}次)",
                                "保留原上下文继续",
                                is_error=True,
                                error_text=str(exc),
                            )
                        else:
                            auto_tier3_failures = 0
                            if compacted_messages != messages:
                                messages[:] = list(compacted_messages)
                                request_payload = {
                                    "system": sys_prompt,
                                    "messages": messages,
                                    "tools": tools,
                                    "max_tokens": _mot,
                                }
                                _, after_compaction_estimate = plan_context_compaction_fn(
                                    model_id=model_id,
                                    payload=request_payload,
                                    max_output_tokens=_mot,
                                    scope=usage_scope,
                                )
                                log_event(
                                    "context_compaction",
                                    "team",
                                    {
                                        **round_log_ctx,
                                        "agent": name,
                                        "tier": 3,
                                        "requested_tier": requested_tier,
                                        "projected_ratio": decision_value(compaction_decision, "projected_ratio"),
                                        "before_estimate": int((before_compaction_estimate or {}).get("input_estimate") or 0),
                                        "after_estimate": int((after_compaction_estimate or {}).get("input_estimate") or 0),
                                        "summary_called": True,
                                        "circuit_open": False,
                                    },
                                )
                                before_k = int((before_compaction_estimate or {}).get("input_estimate") or 0) // 1000
                                after_k = int((after_compaction_estimate or {}).get("input_estimate") or 0) // 1000
                                progress_emit_fn(
                                    name,
                                    "上下文压缩",
                                    f"Tier3: {before_k}k→{after_k}k",
                                    "继续请求模型",
                                )
                    applied_tier = min(requested_tier, 2)
                    if requested_tier < 3 and applied_tier > 0 and callable(rule_compact_messages_fn):
                        try:
                            compaction_result = rule_compact_messages_fn(
                                messages,
                                tier=applied_tier,
                                protected_tail_messages=8,
                            )
                        except Exception as exc:
                            log_event(
                                "context_compaction",
                                "team",
                                {
                                    **round_log_ctx,
                                    "agent": name,
                                    "tier": applied_tier,
                                    "requested_tier": requested_tier,
                                    "before_estimate": int((before_compaction_estimate or {}).get("input_estimate") or 0),
                                    "error": str(exc),
                                    "summary_called": False,
                                    "changed": False,
                                },
                            )
                        else:
                            if bool(result_value(compaction_result, "changed", False)):
                                messages[:] = list(result_value(compaction_result, "messages", messages))
                                stats = dict(result_value(compaction_result, "stats", {}) or {})
                                request_payload = {
                                    "system": sys_prompt,
                                    "messages": messages,
                                    "tools": tools,
                                    "max_tokens": _mot,
                                }
                                _, after_compaction_estimate = plan_context_compaction_fn(
                                    model_id=model_id,
                                    payload=request_payload,
                                    max_output_tokens=_mot,
                                    scope=usage_scope,
                                )
                                graph_hits = int(stats.get("graph_evidence_preserved") or 0)
                                log_event(
                                    "context_compaction",
                                    "team",
                                    {
                                        **round_log_ctx,
                                        "agent": name,
                                        "tier": applied_tier,
                                        "requested_tier": requested_tier,
                                        "projected_ratio": decision_value(compaction_decision, "projected_ratio"),
                                        "before_estimate": int((before_compaction_estimate or {}).get("input_estimate") or 0),
                                        "after_estimate": int((after_compaction_estimate or {}).get("input_estimate") or 0),
                                        "summary_called": False,
                                        **stats,
                                    },
                                )
                                progress_emit_fn(
                                    name,
                                    "上下文整理",
                                    f"Tier {applied_tier} 已压缩旧读取与过程消息，保留图谱证据 {graph_hits} 条",
                                    "继续请求模型",
                                )
                            else:
                                log_event(
                                    "context_compaction",
                                    "team",
                                    {
                                        **round_log_ctx,
                                        "agent": name,
                                        "tier": applied_tier,
                                        "requested_tier": requested_tier,
                                        "projected_ratio": decision_value(compaction_decision, "projected_ratio"),
                                        "before_estimate": int((before_compaction_estimate or {}).get("input_estimate") or 0),
                                        "summary_called": False,
                                        "changed": False,
                                        "reason": "no_compactable_messages",
                                    },
                                )
                estimate_meta = observe_context_estimate_fn(
                    name,
                    model_id,
                    request_payload,
                    _mot,
                    scope=usage_scope,
                )
                # Trace: 记录 teammate 请求
                trace_request_id = f"req_{uuid.uuid4().hex[:8]}"
                seg_state["trace_request_id"] = trace_request_id
                if TRACE and TRACE.enabled:
                    TRACE.log_request(
                        agent=name,
                        request_id=trace_request_id,
                        payload={
                            "model": model_id,
                            "system_prompt": sys_prompt,
                            "tools": tools,
                            "messages": messages,
                            "metadata": {
                                "system_prompt_len": len(sys_prompt),
                                "tool_count": len(tools),
                                "message_count": len(messages),
                            },
                        },
                    )
                trace_start_time = time.time()

                raw = stream_messages_create(
                    model=model_id, system=sys_prompt, messages=messages,
                    tools=tools, max_tokens=_mot, print_stream=_resolve_stream_enabled(name),
                    agent=name)
                if raw is None:
                    # legacy：None 在 try 外炸（AttributeError）→ 外层 except 递归重启；
                    # 此处抛普通 RuntimeError 穿透骨架（on_model_error="raise"），
                    # 绕过 _loop 的 TeammateInfraError 窄捕获 → 走同样的重启路径
                    raise RuntimeError("模型调用失败：未获得有效响应（重试耗尽或被中断）")

                # Trace: 记录 teammate 响应
                if TRACE and TRACE.enabled:
                    elapsed_ms = int((time.time() - trace_start_time) * 1000)
                    TRACE.log_response(
                        agent=name,
                        request_id=trace_request_id,
                        response={
                            "stop_reason": getattr(raw, "stop_reason", "unknown"),
                            "usage": {
                                "input_tokens": getattr(raw.usage, "input_tokens", 0),
                                "output_tokens": getattr(raw.usage, "output_tokens", 0),
                                "cache_creation_input_tokens": getattr(raw.usage, "cache_creation_input_tokens", 0),
                                "cache_read_input_tokens": getattr(raw.usage, "cache_read_input_tokens", 0),
                            },
                            "content_summary": {
                                "text_blocks": sum(1 for b in raw.content if b.type == "text"),
                                "thinking_blocks": sum(1 for b in raw.content if b.type == "thinking"),
                                "tool_use_blocks": sum(1 for b in raw.content if b.type == "tool_use"),
                            },
                            "content": raw.content,
                            "duration_ms": elapsed_ms,
                        },
                    )

                usage_snapshot = snapshot_usage(raw)
                observe_context_actual_fn(
                    name,
                    model_id,
                    int(estimate_meta.get("payload_units") or 1),
                    usage_snapshot,
                    scope=usage_scope,
                )
                log_event(
                    "model_response",
                    "team",
                    {
                        **round_log_ctx,
                        "model": model_id,
                        "stop_reason": getattr(raw, "stop_reason", None),
                        "usage": usage_snapshot,
                        "content": getattr(raw, "content", None),
                    },
                )
            except (KeyboardInterrupt, LoopExit):
                raise
            except RuntimeError:
                raise  # 模型失败 → 外层 except 递归重启路径
            except Exception as exc:
                raise TeammateInfraError(str(exc)) from exc
            return _normalize_model_response(raw)

        def _team_dispatch(tool_name, tool_input):
            seg_state["phase"] = "dispatch"
            tool_started_at = time.time()
            tool_input = dict(tool_input or {})
            tool_log_ctx = {**seg_state["round_log_ctx"], "tool_name": tool_name, "tool_input": tool_input}
            progress_reporter = globals().get("PROGRESS")
            if progress_reporter and hasattr(progress_reporter, "emit_tool_start") and tool_name != "ask_user":
                progress_reporter.emit_tool_start(name, tool_name, tool_input)
            log_event("tool_start", "team", tool_log_ctx)
            status = "ok"
            if tool_name == "idle":
                seg_state["idle_requested"] = True
                output = "Entering idle phase."
            else:
                try:
                    output = run_with_timeout(self._dispatch_tool, name=name, tool_name=tool_name, tool_input=tool_input)
                    if tool_name == "send_message":
                        self.bus.mark_replied_from_send(name, tool_input.get("to", ""))
                except Exception as exc:
                    status = "error"
                    _err_lines = [f"工具 {tool_name} 调用失败: {type(exc).__name__}: {exc}"]
                    _err_lines.append(f"你传入的参数: {json.dumps(tool_input, ensure_ascii=False, default=str)}")
                    _tool_def = next((t for t in TOOLS if t["name"] == tool_name), None)
                    if _tool_def:
                        _props = _tool_def.get("input_schema", {}).get("properties", {})
                        _req = _tool_def.get("input_schema", {}).get("required", [])
                        _err_lines.append(f"期望的参数: {json.dumps(_props, ensure_ascii=False, default=str)}")
                        _err_lines.append(f"必填参数: {_req}")
                    _err_lines.append("请根据上述信息修正参数后重试。")
                    output = "\n".join(_err_lines)
            log_event(
                "tool_end",
                "team",
                {
                    **tool_log_ctx,
                    "status": status,
                    "duration_ms": int((time.time() - tool_started_at) * 1000),
                    **tool_output_log_fields_fn(tool_name, output, status),
                },
            )
            _tool_dur_ms = int((time.time() - tool_started_at) * 1000)
            seg_state["round_tool_total_ms"] += _tool_dur_ms
            seg_state["round_tool_details"].append({"name": tool_name, "duration_ms": _tool_dur_ms, "status": status})
            if status != "ok":
                summary, next_step, snap_is_error, detail = tool_progress_snapshot_fn(
                    tool_name,
                    output,
                    status,
                )
                progress_emit_fn(
                    name,
                    "阻塞",
                    summary,
                    next_step,
                    is_error=snap_is_error,
                    error_text=detail,
                )
            if tool_name == "TodoWrite":
                seg_state["used_todo"] = True
            return ToolResult(output=str(output), is_error=True if status == "error" else None)

        def _on_round_end(round_messages):
            """轮末：trace 汇总 / todo 提醒 / 增量落盘 / idle 出口。"""
            nonlocal rounds_without_todo
            seg_state["phase"] = "round_end"
            _details = seg_state["round_tool_details"]
            if TRACE and TRACE.enabled and _details:
                TRACE.log_tool_summary(
                    agent=name,
                    request_id=seg_state["trace_request_id"],
                    total_duration_ms=seg_state["round_tool_total_ms"],
                    tool_count=len(_details),
                    tools=_details,
                )
            rounds_without_todo = 0 if seg_state["used_todo"] else rounds_without_todo + 1
            if TODO.has_open_items(agent_name=name) and rounds_without_todo >= 5:
                round_messages[-1]["content"].append({"type": "text", "text": "<reminder>Update your todos.</reminder>"})
                log_event("todo_reminder", "team", {**seg_state["round_log_ctx"], "rounds_without_todo": rounds_without_todo})
            _persist_new_messages(round_messages)
            seg_state["round_tool_details"] = []
            seg_state["round_tool_total_ms"] = 0
            seg_state["used_todo"] = False
            # idle 请求：整轮结果落盘后才退出（同构 legacy 轮末 idle 检查）
            if seg_state["idle_requested"]:
                raise LoopExit("idle")

        log_event(
            "agent_loop_start",
            "team",
            {
                **base_log_ctx,
                "start_in_idle": bool(start_in_idle),
                "tool_count": len(tools),
                "max_tool_errors": max_tool_errors,
            },
        )
        try:
            while True:
                if not started_emitted:
                    if not start_in_idle:
                        progress_emit_fn(
                            name,
                            "启动",
                            "收到任务，开始处理",
                            "",
                            force=True,
                        )
                    started_emitted = True
                # -- WORK PHASE（单个 work 段 = 一次 AgentLoop.run；守卫拦截后重跑） --
                if not skip_work_once:
                    while True:
                        # 每次 run() 前重置闭包状态（守卫拦截重跑时勿误触发 idle）
                        seg_state["idle_requested"] = False
                        seg_state["phase"] = "model"
                        try:
                            result = AgentLoop.run(AgentLoopConfig(
                                system_prompt="",  # _model_call 每轮重建
                                messages=messages,
                                tools=tools,
                                tool_dispatch=_team_dispatch,
                                model_client=_CallbackModelClient(_model_call),
                                model_id=current_model_id_fn(),
                                context_window=context_window_for_model(current_model_id_fn()) or 0,
                                max_output_tokens=max_output_tokens_for_model(current_model_id_fn()),
                                # per_round 与 legacy 精确匹配（每轮至多 1 次、跨轮累计、
                                # 不重置）；骨架 >=6 ⇔ legacy >5（第 6 个错误轮触发）
                                loop_policy=LoopPolicy(
                                    max_rounds=100,
                                    error_count_mode="per_round",
                                    error_limit=6,
                                    on_error_limit="return",
                                    on_model_error="raise",
                                ),
                                on_messages_changed=_on_round_end,
                            ))
                        except TeammateInfraError as exc:
                            self._set_status(name, "shutdown")
                            progress_emit_fn(
                                name,
                                "阻塞",
                                "模型请求失败",
                                "停止当前 teammate 循环",
                                is_error=True,
                                error_text=str(exc),
                                force=True,
                            )
                            log_event(
                                "agent_loop_error",
                                "team",
                                {**base_log_ctx, "phase": "work", "error": str(exc), "error_type": type(exc).__name__, "traceback": traceback.format_exc()},
                            )
                            log_event(
                                "agent_shutdown",
                                "team",
                                {**base_log_ctx, "reason": "model_error"},
                            )
                            self.bus.send(
                                name,
                                "lead_agent",
                                json.dumps(
                                    {
                                        "type": "teammate_exit",
                                        "teammate": name,
                                        "phase": "work",
                                        "reason": "model_error",
                                        "error": str(exc),
                                    },
                                    ensure_ascii=False,
                                ),
                                msg_type="message",
                            )
                            close_usage_scope()
                            return
                        messages[:] = result.messages
                        _persist_new_messages(result.messages)
                        if result.reason in ("end_turn", "idle"):
                            # -- 退出守卫：end_turn / idle 检查 --
                            guard_blocked = self._check_exit_guards(
                                name, messages, round_index, base_log_ctx,
                                progress_emit_fn, log_event,
                                rounds_without_todo=rounds_without_todo,
                            )
                            if guard_blocked:
                                # 守卫提醒不落盘（legacy 裸 append）；推进游标避免下轮增量落盘重复写入
                                persisted_cursor = len(messages)
                                continue
                            break  # → IDLE PHASE
                        if result.reason == "max_rounds":
                            break  # legacy for range(100) 耗尽跌穿 → IDLE PHASE（无守卫检查）
                        if result.reason == "shutdown_request":
                            self._set_status(name, "shutdown")
                            progress_emit_fn(
                                name,
                                "阻塞",
                                "收到关闭请求",
                                "停止当前 teammate 循环",
                                force=True,
                            )
                            log_event(
                                "agent_shutdown",
                                "team",
                                {
                                    **base_log_ctx,
                                    "reason": "shutdown_request",
                                    "phase": "work",
                                    "request_id": seg_state["shutdown_request_id"],
                                },
                            )
                            close_usage_scope()
                            return
                        if result.reason == "error_limit":
                            self._set_status(name, "shutdown")
                            progress_emit_fn(
                                name,
                                "阻塞",
                                "工具连续失败超过阈值",
                                "停止当前 teammate 循环",
                                is_error=True,
                                force=True,
                            )
                            log_event(
                                "agent_loop_error",
                                "team",
                                {
                                    **base_log_ctx,
                                    "phase": "work",
                                    "error": f"per-round tool errors reached error_limit (error_limit=6, max_tool_errors={max_tool_errors})",
                                    "max_tool_errors": max_tool_errors,
                                },
                            )
                            log_event(
                                "agent_shutdown",
                                "team",
                                {
                                    **base_log_ctx,
                                    "reason": "tool_error_limit_exceeded",
                                    "max_tool_errors": max_tool_errors,
                                },
                            )
                            self.bus.send(
                                name,
                                "lead_agent",
                                json.dumps(
                                    {
                                        "type": "teammate_exit",
                                        "teammate": name,
                                        "phase": "work",
                                        "reason": "tool_error_limit_exceeded",
                                        "max_tool_errors": max_tool_errors,
                                    },
                                    ensure_ascii=False,
                                ),
                                msg_type="message",
                            )
                            close_usage_scope()
                            return
                        # 其余 reason（interrupted 等）在 teammate 场景不应出现；容错进 idle
                        break
                else:
                    skip_work_once = False
                # -- IDLE PHASE: poll for messages and unclaimed tasks --
                reset_usage_scope()
                self._set_status(name, "idle")
                # 正常进入 idle，重置重启计数
                self._restart_counts.pop(name, None)
                log_event("agent_idle_enter", "team", base_log_ctx)
                progress_emit_fn(
                    name,
                    "空闲",
                    "等待新消息或任务",
                    "",
                )
                resume = False
                resume_source = None
                idle_waited = 0
                while True:
                    time.sleep(POLL_INTERVAL)
                    inbox = self.bus.read_inbox(name)
                    if inbox:
                        log_event(
                            "agent_inbox_messages",
                            "team",
                            {**base_log_ctx, "phase": "idle", "count": len(inbox), "messages": inbox},
                        )
                        for msg in inbox:
                            incoming_msg_id = msg.get("_msg_id")
                            if incoming_msg_id:
                                self.bus.set_reply_target(name, incoming_msg_id)
                                if msg.get("type") != "shutdown_request":
                                    self.bus.add_pending_incoming(name, incoming_msg_id, msg.get("from", ""), msg.get("content", ""), msg.get("type", "message"))
                            if msg.get("type") == "shutdown_request":
                                self._set_status(name, "shutdown")
                                progress_emit_fn(
                                    name,
                                    "阻塞",
                                    "idle 阶段收到关闭请求",
                                    "停止当前 teammate 循环",
                                    force=True,
                                )
                                log_event(
                                    "agent_shutdown",
                                    "team",
                                    {
                                        **base_log_ctx,
                                        "reason": "shutdown_request",
                                        "phase": "idle",
                                        "request_id": msg.get("request_id"),
                                    },
                                )
                                close_usage_scope()
                                return
                            append_message({"role": "user", "content": json.dumps(msg, ensure_ascii=False)})
                        resume = True
                        resume_source = "inbox"
                        break
                    task = self._find_auto_claim_task(name)
                    if task:
                        claim_result = self.task_mgr.claim(task["id"], name)
                        log_event(
                            "agent_auto_claim",
                            "team",
                            {
                                **base_log_ctx,
                                "task_id": task.get("id"),
                                "task_owner": task.get("owner"),
                                "result": claim_result,
                            },
                        )
                        # Identity re-injection for compressed contexts:
                        # Prepend identity to initial prompt to avoid consecutive user messages.
                        if len(messages) <= 3 and messages and messages[0].get("role") == "user":
                            messages[0]["content"] = (
                                f"<identity>You are '{name}', role: {role}, team: {team_name}.</identity>\n\n"
                                f"{messages[0]['content']}"
                            )
                        append_message({"role": "user", "content":
                            f"<auto-claimed>Task #{task['id']}: {task['subject']}\n\nContext:\n{task.get('context', '')}</auto-claimed>"})
                        resume = True
                        resume_source = "auto_claim"
                        break
                    idle_waited += POLL_INTERVAL
                    if not fixed_teammate and idle_waited >= IDLE_TIMEOUT:
                        break
                if not resume:
                    if fixed_teammate:
                        continue
                    self._set_status(name, "shutdown")
                    progress_emit_fn(
                        name,
                        "阻塞",
                        "idle 超时且无新任务",
                        "结束当前 teammate 会话",
                        force=True,
                    )
                    log_event(
                        "agent_shutdown",
                        "team",
                        {**base_log_ctx, "reason": "idle_timeout", "idle_waited_seconds": idle_waited},
                    )
                    close_usage_scope()
                    return
                self._set_status(name, "working")
                log_event(
                    "agent_idle_resume",
                    "team",
                    {**base_log_ctx, "resume_source": resume_source, "idle_waited_seconds": idle_waited},
                )
                progress_emit_fn(
                    name,
                    "恢复",
                    f"来源={resume_source}，继续处理",
                    "",
                    force=True,
                )
        except Exception as exc:
            error_text = f"{type(exc).__name__}: {exc}"
            progress_emit_fn(
                name,
                "阻塞",
                "teammate 循环异常",
                "已记录异常并继续下一轮",
                is_error=True,
                error_text=error_text,
                force=True,
            )
            log_event("agent_loop_error", "team", {**base_log_ctx, "phase": "loop", "error": str(exc), "error_type": type(exc).__name__, "traceback": traceback.format_exc()})
            self.bus.send(
                name,
                "lead_agent",
                json.dumps(
                    {
                        "type": "teammate_exit",
                        "teammate": name,
                        "phase": "loop",
                        "reason": "loop_exception",
                        "error_type": type(exc).__name__,
                        "error": str(exc),
                    },
                    ensure_ascii=False,
                ),
                msg_type="message",
            )
            append_message({"role": "user", "content": json.dumps({"type": "loop_error", "phase": "loop", "error_type": type(exc).__name__, "error": str(exc)}, ensure_ascii=False)})
            close_usage_scope()
            return self._loop(name, role, prompt, start_in_idle, initial_messages=messages)

    def list_all(self) -> str:
        if not self.config["members"]: return "No teammates."
        lines = [f"Team: {self.config['team_name']}"]
        for m in self.config["members"]:
            lines.append(f"  {m['name']} ({m['role']}): {m['status']}")
        return "\n".join(lines)

    def member_names(self) -> list:
        return [m["name"] for m in self.config["members"]]

    def _has_active_teammates(self) -> bool:
        """返回是否有仍在工作中的 teammate（非 idle/shutdown）。"""
        return any(
            m.get("status") not in ("idle", "shutdown")
            for m in self.config["members"]
        )


# === SECTION: global_instances ===
TODO = TodoManager()
SKILLS = SkillLoader(SKILLS_DIR)
TASK_MGR = TaskManager()
BG = BackgroundManager()
BUS = MessageBus()
TEAM = TeammateManager(BUS, TASK_MGR)
USER_QUESTIONS = UserQuestionManager()

# 动态注册 skill为斜杠命令
for _skill_name, _skill_info in SKILLS.skills.items():
    _desc = _skill_info['meta'].get('description', '-')
    REPL_COMMANDS.append(ReplCommand(
        usage=f"/{_skill_name}",
        description=f"加载 skill: {_desc}",
        insert_text=f"/{_skill_name}"
    ))


def _render_pending_questions() -> str:
    return USER_QUESTIONS.render_pending()


def _answer_result_text(result: dict) -> str:
    if not isinstance(result, dict):
        return "Error: invalid answer result"
    if not bool(result.get("ok")):
        error = str(result.get("error") or "answer_failed")
        if error == "multiple_pending_questions":
            pending = list(result.get("pending_ids") or [])
            if pending:
                return f"Error: multiple pending questions. Use /answer <id> <answer>. Pending: {', '.join(pending)}"
            return "Error: multiple pending questions. Use /answer <id> <answer>."
        if error == "no_pending_questions":
            return "Error: no pending user questions."
        if error == "question_not_found":
            return f"Error: unknown question id '{result.get('question_id', '')}'."
        if error == "answer_required":
            return "Error: answer cannot be empty."
        return f"Error: {error}"
    return (
        f"Answered {result.get('question_id') or '(direct)'} for @{result.get('agent', 'unknown')}: "
        f"{result.get('answer', '')}"
    )


def _submit_pending_answer(answer: str, *, question_id: str = "", source: str = "manual") -> dict:
    result = USER_QUESTIONS.submit_answer(answer, question_id=question_id, source=source)
    if bool(result.get("ok")):
        log_event(
            "ask_user_answer_submitted",
            "ask_user",
            {
                "question_id": result.get("question_id"),
                "agent": result.get("agent"),
                "source": source,
            },
        )
    return result


# === SECTION: shutdown_protocol (s10) ===
def handle_shutdown_request(teammate: str) -> str:
    req_id = str(uuid.uuid4())[:8]
    shutdown_requests[req_id] = {"target": teammate, "status": "pending"}
    BUS.send("lead_agent", teammate, "Please shut down.", "shutdown_request", {"request_id": req_id})
    return f"Shutdown request {req_id} sent to '{teammate}'"

# === SECTION: plan_approval (s10) ===
def handle_plan_review(request_id: str, approve: bool, feedback: str = "") -> str:
    req = plan_requests.get(request_id)
    if not req: return f"Error: Unknown plan request_id '{request_id}'"
    req["status"] = "approved" if approve else "rejected"
    BUS.send("lead_agent", req["from"], feedback, "plan_approval_response",
             {"request_id": request_id, "approve": approve, "feedback": feedback})
    return f"Plan {req['status']} for '{req['from']}'"


# === SECTION: tool_dispatch (s02) ===

def _normalize_tool_input(tool_input: dict, tool_schema: dict) -> dict:
    """修正模型常见的参数格式错误。"""
    schema_props = tool_schema.get("properties", {})
    normalized = {}
    for key, value in tool_input.items():
        # 修正 1: 可选字段传 null → 跳过
        if value is None:
            continue
        prop_schema = schema_props.get(key)
        if prop_schema and prop_schema.get("type") == "array":
            # 修正 2: JSON 字符串 → 解析为 list
            if isinstance(value, str):
                try:
                    parsed = json.loads(value)
                    if isinstance(parsed, list):
                        value = parsed
                except (json.JSONDecodeError, ValueError):
                    pass
            # 修正 3: 裸字符串 → 包装为单元素 list
            if isinstance(value, str):
                value = [value]
            # 修正 4: 空对象 → 空 list
            if isinstance(value, dict) and not value:
                value = []
        normalized[key] = value
    return normalized


def _handle_read_inbox() -> str:
    """read_inbox handler: return messages immediately, no blocking."""
    msgs = BUS.read_inbox("lead_agent")
    if msgs:
        return json.dumps(msgs, indent=2, ensure_ascii=False)
    return json.dumps({"messages": []}, indent=2, ensure_ascii=False)


def _lead_send_message(kw: dict) -> str:
    """lead send_message with recipient validation."""
    recipient = kw.get("to", "")
    valid_recipients = set(TEAM.member_names()) | {"lead_agent"}
    if recipient not in valid_recipients:
        return f"Error: 接收方 '{recipient}' 不存在。有效的接收方: {', '.join(sorted(valid_recipients))}"
    extra = {}
    reply_to = BUS.get_reply_target("lead_agent")
    if reply_to:
        extra["reply_to"] = reply_to
    msg_type = kw.get("msg_type", "message")
    if kw.get("blocking"):
        return json.dumps(BUS.send_blocking("lead_agent", kw["to"], kw["content"], 360), ensure_ascii=False)
    else:
        return BUS.send("lead_agent", kw["to"], kw["content"], msg_type=msg_type, extra=extra)


def _task_create_with_guard(**kw):
    """task_create with chapter_id finalization guard. 统一用 tasks 数组。"""
    chapter_id = kw.get("chapter_id", "")
    plan = FINALIZATION.load_plan()
    has_pending = FINALIZATION.has_pending_actions()
    if has_pending and plan and plan.get("chapter_id") != chapter_id:
        if os.getenv("NOVEL_AGENT_AUTO_FINALIZE"):
            return json.dumps(
                {"error": f"当前 {plan['chapter_id']} 的 finalization 未完成，请先调用 finalize_apply_all 工具落盘，再开始创作新章节"},
                ensure_ascii=False,
            )
        return json.dumps(
            {"error": f"当前 {plan['chapter_id']} 的 finalization 未完成，请先提醒用户审核再开始创作新章节"},
            ensure_ascii=False,
        )
    # 原子性：先验证 chapter_id，任务全部创建成功后才更新
    _chapter_id_validated = False
    if not has_pending:
        # 检测未完成任务：如果存在 pending/in_progress 的任务，说明当前章节还没完成
        if TASK_MGR.has_pending_tasks():
            return json.dumps(
                {"error": f"当前章节 {plan.get('chapter_id', '未知') if plan else '未知'} 仍有未完成的任务，请先等待完成再创建新章节"},
                ensure_ascii=False,
            )
        # 检测跳章：存在已完成 finalization 的上一章时，新章节必须是顺序+1
        prev_id = plan.get("chapter_id") if plan else None
        if prev_id:
            try:
                prev_num = parse_chapter_id(prev_id)
                new_num = parse_chapter_id(chapter_id)
            except ValueError as exc:
                return json.dumps({"error": f"chapter_id 格式无效: {exc}"}, ensure_ascii=False)
            if new_num != prev_num + 1:
                return json.dumps(
                    {"error": f"不允许跳章：上一章 {prev_id} 的 finalization 已完成，新章节 {chapter_id} 不是顺序下一章（期望 {prev_num + 1:03d}）"},
                    ensure_ascii=False,
                )
        _chapter_id_validated = True
    tasks_list = kw.get("tasks")
    if not isinstance(tasks_list, list) or len(tasks_list) == 0:
        return json.dumps({"error": "tasks 必须是非空数组"}, ensure_ascii=False)
    if len(tasks_list) > 3:
        return json.dumps({"error": f"最多 3 个任务，收到 {len(tasks_list)} 个"}, ensure_ascii=False)
    # 先做格式校验（不创建任何文件）
    parsed_items = []
    for idx, item in enumerate(tasks_list):
        if not isinstance(item, dict):
            return json.dumps({"error": f"tasks[{idx}] 必须是对象"}, ensure_ascii=False)
        subject = str(item.get("subject", "")).strip()
        context = str(item.get("context", "")).strip()
        if not subject:
            return json.dumps({"error": f"tasks[{idx}].subject 必填"}, ensure_ascii=False)
        if not context:
            return json.dumps({"error": f"tasks[{idx}].context 必填且不得为空"}, ensure_ascii=False)
        owner = item.get("owner")
        external_deps = list(item.get("blocked_by") or [])
        ref_deps = list(item.get("blocked_by_ref") or [])
        for ref_idx in ref_deps:
            if not isinstance(ref_idx, int) or ref_idx < 0 or ref_idx >= idx:
                return json.dumps(
                    {"error": f"tasks[{idx}].blocked_by_ref 包含无效索引 {ref_idx}（必须是 0-{idx - 1} 的整数）"},
                    ensure_ascii=False,
                )
        parsed_items.append({
            "subject": subject,
            "context": context,
            "owner": owner,
            "external_deps": external_deps,
            "ref_deps": ref_deps,
        })
    # 全部创建，失败则回滚已创建的任务文件
    created = []
    index_to_real_id = {}
    try:
        for idx, pi in enumerate(parsed_items):
            resolved_blocked_by = list(pi["external_deps"])
            for ref_idx in pi["ref_deps"]:
                resolved_blocked_by.append(index_to_real_id[ref_idx])
            result_json = TASK_MGR.create(pi["subject"], pi["context"], pi["owner"], resolved_blocked_by)
            task_obj = json.loads(result_json)
            index_to_real_id[idx] = task_obj["id"]
            created.append(task_obj)
    except ValueError as exc:
        # 回滚：删除已成功创建的任务文件
        def _rollback():
            for t in created:
                try:
                    (TASKS_DIR / f"task_{t['id']}.json").unlink(missing_ok=True)
                except OSError:
                    pass
        get_file_lock_manager().run_write_locked(str(TASKS_DIR), _rollback)
        return json.dumps({"error": f"tasks[{len(created)}] 创建失败: {exc}"}, ensure_ascii=False)
    # 原子性：所有任务创建成功后才更新 chapter_id
    if _chapter_id_validated:
        FINALIZATION.update_chapter_id(chapter_id)
    return json.dumps({"ok": True, "created": created, "count": len(created)}, ensure_ascii=False, indent=2)


TOOL_HANDLERS = {
    "bash":             lambda **kw: run_bash(kw["command"]),
    "read_file":        lambda **kw: run_read(kw["path"], kw.get("limit"), kw.get("start_line"), role="lead"),
    "write_file":       lambda **kw: run_write(kw["path"], kw["content"], role="lead"),
    "edit_file":        lambda **kw: run_edit(kw["path"], kw["old_string"], kw["new_string"], kw.get("replace_all", False), role="lead"),
    "get_ledger_brief": lambda **kw: run_get_ledger_brief(kw["current_chapter"], kw.get("ledger_types"), kw.get("include_locked", True)),
    "update_ledgers":   lambda **kw: run_update_ledgers(kw["chapter_id"], kw["actions"]),
    "resolve_character_ids": lambda **kw: run_resolve_character_ids(kw["names"]),
    "get_character_cards": lambda **kw: run_get_character_cards(kw["character_ids"]),
    "validate_character_card_updates": lambda **kw: run_validate_character_card_updates(kw["chapter_id"], kw["actions"]),
    "update_character_cards": lambda **kw: run_update_character_cards(kw["chapter_id"], kw["actions"]),
    "init_graph_schema": lambda **kw: run_init_graph_schema(kw.get("reset_project", False)),
    "update_graph":     lambda **kw: run_update_graph(kw["actions"]),
    "dryrun_graph_actions": lambda **kw: run_dryrun_graph_actions(kw.get("actions")),
    "graph_read_cypher": lambda **kw: run_graph_read_cypher(kw["cypher"], kw.get("params"), kw.get("limit")),
    "shift_story_date": lambda **kw: run_shift_story_date(kw["base_date"], kw["offset_days"], kw.get("day_part")),
    "compare_story_time": lambda **kw: run_compare_story_time(kw["a"], kw["b"]),
    "calculate":        lambda **kw: run_calculate(kw["expression"]),
    "validate_timeline_order": lambda **kw: run_validate_timeline_order(
        kw.get("timepoints"),
        kw.get("chapter_id"),
        kw.get("timeline_id", "TL-MAIN"),
    ),
    "TodoWrite":        lambda **kw: TODO.update(kw["todos"]),
    "task":             lambda **kw: run_subagent(kw["prompt"], kw.get("agent_type", "Explore"), caller_name=kw.get("caller_name", "")),
    "ask_user": lambda **kw: run_ask_user(
        kw["question"],
        kw.get("context"),
        kw.get("options"),
        kw.get("caller_name", "lead"),
    ),
    "load_skill":       lambda **kw: SKILLS.load(kw["name"]),
    "compress":         lambda **kw: "Compressing...",
    "background_run":   lambda **kw: BG.run(kw["command"], kw.get("timeout", 120)),
    "check_background": lambda **kw: BG.check(kw.get("task_id")),
    "task_create":      _task_create_with_guard,
    "task_get":         lambda **kw: TASK_MGR.get(kw["task_id"]),
    "task_update":      lambda **kw: TASK_MGR.update(kw["task_id"], kw.get("status"), kw.get("add_blocked_by"), kw.get("remove_blocked_by")),
    "task_list":        lambda **kw: TASK_MGR.list_all(),
    "spawn_teammate":   lambda **kw: TEAM.spawn(kw["name"], kw["role"], kw["prompt"]),
    "list_teammates":   lambda **kw: TEAM.list_all(),
    "send_message":     lambda **kw: _lead_send_message(kw),
    "read_inbox":       lambda **kw: _handle_read_inbox(),
    "broadcast":        lambda **kw: BUS.broadcast("lead_agent", kw["content"], TEAM.member_names()),
    "shutdown_request": lambda **kw: handle_shutdown_request(kw["teammate"]),
    "restart_teammate": lambda **kw: TEAM.restart_teammate(kw["teammate"], start_in_idle=kw.get("start_in_idle", True)),
    "plan_approval":    lambda **kw: handle_plan_review(kw["request_id"], kw["approve"], kw.get("feedback", "")),
    "idle":             lambda **kw: "Lead entered idle. Turn ended.",
    "claim_task":       lambda **kw: TASK_MGR.claim(kw["task_id"], "lead"),
}

if os.getenv("NOVEL_AGENT_AUTO_FINALIZE"):
    TOOL_HANDLERS["finalize_apply_all"] = lambda **kw: run_finalize_apply_all()

_PLATFORM_HINT = "当前操作系统: Windows。请使用 Windows 命令（dir、echo、type、findstr 等），不要使用 Unix 命令（ls、cat、grep、head 等）。" if sys.platform == "win32" else f"当前操作系统: {sys.platform}。"

TOOLS = [
    {"name": "bash", "description": f"执行 shell 命令。{_PLATFORM_HINT}",
     "input_schema": {"type": "object", "properties": {"command": {"type": "string"}}, "required": ["command"]}},
    {"name": "read_file", "description": (
         "读取文件或目录内容。"
         "每行带行号前缀（如 `42: content`）方便引用。"
         "目录返回条目列表（子目录带 / 后缀）。"
         "输出上限 50KB，超长行截断至 2000 字符。"
         "默认从头读 2000 行；用 start_line 跳到指定行，用 limit 控制读取行数。"
         "大文件用 start_line 分段读取，避免浪费上下文。"
         "不确定路径时先用 bash 的 dir 或 ls 查找。"
     ),
     "input_schema": {"type": "object", "properties": {
         "path": {"type": "string", "description": "工作区相对或绝对文件路径。"},
         "start_line": {"type": "integer", "description": "起始行号（1-based，默认 1）。用于跳转到文件指定位置。", "minimum": 1},
         "limit": {"type": "integer", "description": "从 start_line 起最多读取的行数（默认 2000）。", "minimum": 1},
     }, "required": ["path"]}},
    {"name": "write_file", "description": "写入文件内容（覆盖）。",
     "input_schema": {"type": "object", "properties": {
         "path": {"type": "string", "description": "工作区相对或绝对文件路径。"},
         "content": {"type": "string", "description": "写入文件的完整文本内容。"}
     }, "required": ["path", "content"]}},
    EDIT_FILE_TOOL_DEF,
    {"name": "get_ledger_brief", "description": "获取当前活跃和锁定的小说账本摘要，用于规划参考。",
     "input_schema": {"type": "object", "properties": {
         "current_chapter": {"type": "string", "description": "当前章节 ID，CH-### 格式，如 CH-002。"},
         "ledger_types": {"type": "array", "description": "账本类型过滤，省略则返回所有类型。可选值: desire / cost / info_gap。", "items": {"type": "string", "enum": ["desire", "cost", "info_gap"]}},
         "include_locked": {"type": "boolean", "description": "是否同时返回锁定账本，默认 true。", "default": True}
     }, "required": ["current_chapter"]}},
    {"name": "update_ledgers", "description": "章节完成后批量更新小说账本。",
     "input_schema": {"type": "object", "properties": {"chapter_id": {"type": "string", "description": "章节 ID，CH-### 格式。"}, "actions": {"type": "array", "description": "账本操作列表，每个元素含 action/ledger_id/chapter_id 等字段。", "items": {"type": "object"}}}, "required": ["chapter_id", "actions"]}},
    {"name": "resolve_character_ids", "description": "将角色中文名或别名解析为 characters/base 下的角色 ID。",
     "input_schema": {"type": "object", "properties": {"names": {"type": "array", "description": "角色中文名或别名列表，如 [\"林沐辰\", \"老林\"]。", "items": {"type": "string"}}}, "required": ["names"]}},
    {"name": "get_character_cards", "description": "按角色 ID 读取 characters/base 下的 Markdown 角色卡。",
     "input_schema": {"type": "object", "properties": {"character_ids": {"type": "array", "description": "角色 ID 列表，如 [\"lin_muchen\"]。", "items": {"type": "string"}}}, "required": ["character_ids"]}},
    {"name": "validate_character_card_updates", "description": "校验角色卡更新操作（不写文件）。",
     "input_schema": {"type": "object", "properties": {"chapter_id": {"type": "string"}, "actions": {"type": "array", "items": {"type": "object"}}}, "required": ["chapter_id", "actions"]}},
    {"name": "update_character_cards", "description": "将审核通过的角色卡操作写入 base 卡。",
     "input_schema": {"type": "object", "properties": {"chapter_id": {"type": "string"}, "actions": {"type": "array", "items": {"type": "object"}}}, "required": ["chapter_id", "actions"]}},
    {"name": "init_graph_schema", "description": "创建 Neo4j 图谱约束和索引，可选仅重置当前项目命名空间。",
     "input_schema": {"type": "object", "properties": {"reset_project": {"type": "boolean"}}}},
    {"name": "update_graph", "description": "执行受控图谱更新。支持的操作: upsert_node / upsert_relationship / replace_current_state / record_belief / record_info_gap / link_ledger_ref。",
     "input_schema": {"type": "object", "properties": {"actions": {"type": "array", "description": "操作列表，每个元素为一个操作对象，含 op 字段指定操作类型。", "items": {"type": "object"}}}, "required": ["actions"]}},
    {"name": "dryrun_graph_actions", "description": "试执行图谱操作（不落盘）。全部通过返回 {ok: true}；有失败时只返回失败的操作及原因。不传 actions 参数即可全量验证 finalization 草案中的所有 graph_actions；传入 actions 时只验证传入的部分。",
     "input_schema": {"type": "object", "properties": {"actions": {"type": "array", "description": "操作列表，格式同 update_graph。省略不传时自动加载 finalization 草案中的全部 graph_actions 进行全量验证。", "items": {"type": "object"}}}}},
    {"name": "graph_read_cypher", "description": "执行受控只读 Cypher 查询图谱数据，项目作用域隔离。",
     "input_schema": {"type": "object", "properties": {
         "cypher": {"type": "string", "description": "只读 Cypher 查询语句。"},
         "params": {"type": "object", "description": "查询参数字典。"},
         "limit": {"type": "integer", "description": "可选最大返回行数。"}
     }, "required": ["cypher"]}},
    {"name": "shift_story_date", "description": "按天数偏移计算小说内日期。",
     "input_schema": {"type": "object", "properties": {
         "base_date": {"type": "string", "description": "基准日期，YYYY-MM-DD 格式，如 2003-04-01。"},
         "offset_days": {"type": "integer", "description": "偏移天数，负值表示更早的日期。"},
         "day_part": {"type": "string", "description": "可选时段，保留在结果中。", "enum": ["early_morning", "morning", "noon", "afternoon", "evening", "night", "late_night"]}
     }, "required": ["base_date", "offset_days"]}},
    {"name": "compare_story_time", "description": "比较两个小说时间点，返回先后顺序和天数差。",
     "input_schema": {"type": "object", "properties": {
         "a": {"description": "小说时间点，可以是含 calendar_date/day_part/clock_time 的对象，或如 '2003-04-01 morning' 的字符串。"},
         "b": {"description": "小说时间点，可以是含 calendar_date/day_part/clock_time 的对象，或如 '2003-04-05 evening' 的字符串。"}
     }, "required": ["a", "b"]}},
    {"name": "calculate", "description": "安全计算算术表达式，不执行代码。",
     "input_schema": {"type": "object", "properties": {
         "expression": {"type": "string", "description": "算术表达式，支持 +, -, *, /, //, %, ** 和括号。"}
     }, "required": ["expression"]}},
    {"name": "validate_timeline_order", "description": "校验草案时间点的主线顺序问题和软警告。",
     "input_schema": {"type": "object", "properties": {
         "timepoints": {"type": "array", "description": "待校验的 TimePoint 属性对象列表。", "items": {"type": "object"}},
         "chapter_id": {"type": "string", "description": "可选章节 ID 过滤，CH-### 格式。"},
         "timeline_id": {"type": "string", "description": "时间线 ID，默认 TL-MAIN。", "default": "TL-MAIN"}
     }}},
    {"name": "TodoWrite", "description": "更新任务跟踪列表。传入 todo 条目列表，恰好一条状态为 in_progress。示例: {\"todos\": [{\"content\": \"写大纲\", \"status\": \"in_progress\", \"activeForm\": \"正在写大纲\"}]}",
     "input_schema": {"type": "object", "properties": {"todos": {"type": "array", "description": "todo 条目列表，每个条目含 content、status、activeForm 三个字段。", "items": {"type": "object", "properties": {"content": {"type": "string", "description": "任务描述。"}, "status": {"type": "string", "description": "状态：pending（未开始）、in_progress（进行中）、completed（已完成）。", "enum": ["pending", "in_progress", "completed"]}, "activeForm": {"type": "string", "description": "status 为 in_progress 时的进行时动词短语，如「正在写大纲」。"}}, "required": ["content", "status", "activeForm"]}}}, "required": ["todos"]}},
    {"name": "task", "description": "派生子代理执行独立探索或任务。",
     "input_schema": {"type": "object", "properties": {"prompt": {"type": "string", "description": "子代理任务描述。"}, "agent_type": {"type": "string", "description": "代理类型。", "enum": ["Explore", "general-purpose"]}}, "required": ["prompt"]}},
    {"name": "ask_user", "description": "向用户提出澄清问题并等待回答。",
     "input_schema": {"type": "object", "properties": {
         "question": {"type": "string", "description": "必须在继续前回答的问题。"},
         "context": {"type": "string", "description": "可选的简短上下文，说明为何需要此问题。"},
         "options": {"type": "array", "description": "候选答案文本列表，作为选项展示给用户。", "items": {"type": "string"}}
     }, "required": ["question"]}},
    {"name": "load_skill", "description": "按名称加载专项知识。",
     "input_schema": {"type": "object", "properties": {"name": {"type": "string", "description": "当前上下文中可用的技能名称。"}}, "required": ["name"]}},
    {"name": "compress", "description": "手动压缩对话上下文。",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "background_run", "description": "在后台线程中执行命令。",
     "input_schema": {"type": "object", "properties": {"command": {"type": "string", "description": "要执行的命令。"}, "timeout": {"type": "integer", "description": "超时秒数。"}}, "required": ["command"]}},
    {"name": "check_background", "description": "查询后台任务状态。",
     "input_schema": {"type": "object", "properties": {"task_id": {"type": "string", "description": "后台任务 ID。"}}}},
    {"name": "task_create", "description": "创建持久文件任务（1-3 个）。支持批量：一次调用创建带依赖链的多个任务，用 blocked_by_ref 引用批内前序任务（0-based 索引），handler 自动解析为真实 ID。blocked_by 只要求依赖 ID 存在，不要求已完成。指定 owner 后队友会自动认领，无需 send_message。创建完整条链后即可结束本轮，不要轮询等待。",
     "input_schema": {"type": "object", "properties": {
         "chapter_id": {"type": "string", "description": "任务关联的章节 ID（如 CH-003）。整批共享，必填。"},
         "tasks": {"type": "array", "description": "任务列表（1-3 个）。每个 item 必填 subject/context，可选 owner/blocked_by/blocked_by_ref。",
          "maxItems": 3, "minItems": 1, "items": {"type": "object", "properties": {
             "subject": {"type": "string", "description": "简短任务标题。"},
             "context": {"type": "string", "description": "任务执行所需的完整上下文：背景事实、相关约束、验收标准。必填，不得为空。"},
             "owner": {"type": "string", "description": "可选归属队友名称，如 plan_agent/writer_agent/graph_agent。"},
             "blocked_by": {"type": "array", "description": "外部已存在的真实任务 ID 列表。blocked_by 只要求依赖 ID 存在，不要求已完成。", "items": {"type": "integer"}},
             "blocked_by_ref": {"type": "array", "description": "批内 0-based 索引引用（如 [0] 依赖本批第 0 个任务）。只能引用已创建的前序任务（ref_idx < 当前索引）。", "items": {"type": "integer"}},
          }, "required": ["subject", "context"]}},
     }, "required": ["chapter_id", "tasks"]}},
    {"name": "task_get", "description": "按 ID 获取任务详情。",
     "input_schema": {"type": "object", "properties": {"task_id": {"type": "integer", "description": "task_create 返回的任务 ID。", "minimum": 1}}, "required": ["task_id"]}},
    {"name": "task_update", "description": "更新任务状态或依赖。",
     "input_schema": {"type": "object", "properties": {
         "task_id": {"type": "integer", "description": "要更新的任务 ID。", "minimum": 1},
         "status": {"type": "string", "description": "可选状态转换。", "enum": ["pending", "in_progress", "completed", "deleted"]},
         "add_blocked_by": {"type": "array", "description": "追加到 blockedBy 的任务 ID 列表。", "items": {"type": "integer"}},
         "remove_blocked_by": {"type": "array", "description": "从 blockedBy 移除的任务 ID 列表。", "items": {"type": "integer"}}
     }, "required": ["task_id"]}},
    {"name": "task_list", "description": "列出所有任务。",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "spawn_teammate", "description": "创建持久自主队友。",
     "input_schema": {"type": "object", "properties": {"name": {"type": "string", "description": "队友名称。"}, "role": {"type": "string", "description": "队友角色。"}, "prompt": {"type": "string", "description": "初始指令。"}}, "required": ["name", "role", "prompt"]}},
    {"name": "list_teammates", "description": "列出所有队友。",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "send_message", "description": "向队友发送消息。blocking=true 仅在查询 graph_agent 图谱事实时使用（需要同步拿到结果），其他场景无需阻塞等待。",
     "input_schema": {"type": "object", "properties": {
         "to": {"type": "string", "description": "接收方队友名称。"},
         "content": {"type": "string", "description": "消息正文。"},
         "msg_type": {"type": "string", "description": "消息类型。reply 表示回复，message 表示普通消息。", "enum": list(VALID_MSG_TYPES), "default": "message"},
         "blocking": {"type": "boolean", "description": "是否等待对方回复。默认 false。超时 360 秒。", "default": False}
     }, "required": ["to", "content"]}},
    {"name": "read_inbox", "description": "读取并清空 lead_agent 的收件箱。",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "broadcast", "description": "向所有队友广播消息。",
     "input_schema": {"type": "object", "properties": {"content": {"type": "string", "description": "广播内容。"}}, "required": ["content"]}},
    {"name": "shutdown_request", "description": "请求队友关闭。",
     "input_schema": {"type": "object", "properties": {"teammate": {"type": "string", "description": "目标队友名称。"}}, "required": ["teammate"]}},
    {"name": "restart_teammate", "description": "重启指定队友并保留其对话上下文。",
     "input_schema": {"type": "object", "properties": {"teammate": {"type": "string", "description": "目标队友名称。"}, "start_in_idle": {"type": "boolean", "description": "是否以空闲模式重启。默认 true（等待新任务）。设为 false 则立即继续之前的工作。"}}, "required": ["teammate"]}},
    {"name": "plan_approval", "description": "审批计划请求。",
     "input_schema": {"type": "object", "properties": {"request_id": {"type": "string", "description": "计划请求 ID。"}, "approve": {"type": "boolean", "description": "是否批准。"}, "feedback": {"type": "string", "description": "可选反馈意见。"}}, "required": ["request_id", "approve"]}},
    {"name": "idle", "description": "结束当前 lead turn（等价 end_turn）。当你已经派发任务/发出消息且当前没有可推进工作时调用此工具，避免空转浪费请求次数。teammate 调用时会进入空闲阶段等待新消息/任务。",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "claim_task", "description": "认领任务。",
     "input_schema": {"type": "object", "properties": {"task_id": {"type": "integer"}}, "required": ["task_id"]}},
]

if os.getenv("NOVEL_AGENT_AUTO_FINALIZE"):
    TOOLS.append({
        "name": "finalize_apply_all",
        "description": "整体落盘当前章节的所有 finalization actions（ledger → cards → graph）。落盘完成后自动清理 action 文件，允许开始新章节创作。",
        "input_schema": {"type": "object", "properties": {}},
    })

TOOL_META = {
    "read_file": {
        "formatter": lambda kwargs: (
            f"读取 {kwargs.get('path', '')}"
            + (
                f" (lines {s}-{s + l - 1})"
                if (s := kwargs.get("start_line")) and (l := kwargs.get("limit"))
                else f" (lines {s}+)"
                if (s := kwargs.get("start_line"))
                else f" (first {kwargs['limit']} lines)"
                if kwargs.get("limit")
                else ""
            )
        ),
        "display": lambda result: (
            (m.group(1) if (m := re.search(r"<type>(.*?)</type>", result)) else "")
            + " "
            + (m.group(1) if (m := re.search(r"<path>(.*?)</path>", result)) else "")
        ).strip() if "<path>" in (result or "") else None,
    },
    "write_file": {
        "formatter": lambda kwargs: f"写入 {os.path.basename(kwargs.get('path', ''))}",
    },
    "edit_file": {
        "formatter": lambda kwargs: f"编辑 {os.path.basename(kwargs.get('path', ''))}",
    },
    "bash": {
        "formatter": lambda kwargs: f"执行命令: {str(kwargs.get('command', ''))[:40]}",
    },
    "background_run": {
        "formatter": lambda kwargs: f"后台执行: {str(kwargs.get('command', ''))[:40]}",
    },
    "check_background": {
        "formatter": lambda kwargs: "检查后台任务",
    },
    "get_ledger_brief": {
        "formatter": lambda kwargs: "获取账本摘要",
    },
    "update_ledgers": {
        "formatter": lambda kwargs: f"更新账本: {kwargs.get('chapter_id', '')}",
    },
    "resolve_character_ids": {
        "formatter": lambda kwargs: f"解析角色: {', '.join((kwargs.get('names') or [])[:3])}",
    },
    "get_character_cards": {
        "formatter": lambda kwargs: f"读取角色卡: {', '.join((kwargs.get('character_ids') or [])[:3])}",
    },
    "validate_character_card_updates": {
        "formatter": lambda kwargs: f"校验角色卡: {kwargs.get('chapter_id', '')}",
    },
    "update_character_cards": {
        "formatter": lambda kwargs: f"更新角色卡: {kwargs.get('chapter_id', '')}",
    },
    "update_graph": {
        "formatter": lambda kwargs: "更新图谱",
    },
    "init_graph_schema": {
        "formatter": lambda kwargs: "初始化图谱 schema",
    },
    "shift_story_date": {
        "formatter": lambda kwargs: f"日期偏移: {kwargs.get('base_date', '')} {kwargs.get('offset_days', '')}天",
    },
    "compare_story_time": {
        "formatter": lambda kwargs: "比较时间",
    },
    "calculate": {
        "formatter": lambda kwargs: f"计算: {str(kwargs.get('expression', ''))[:30]}",
    },
    "validate_timeline_order": {
        "formatter": lambda kwargs: "校验时间线",
    },
    "TodoWrite": {
        "formatter": lambda kwargs: "更新待办",
    },
    "task_create": {
        "formatter": lambda kwargs: f"创建任务 x{len(kwargs.get('tasks', []))}: {', '.join(str(t.get('subject', ''))[:20] for t in kwargs.get('tasks', [])[:3])}"
    },
    "task_get": {
        "formatter": lambda kwargs: f"查看任务 #{kwargs.get('task_id', '')}",
    },
    "task_update": {
        "formatter": lambda kwargs: f"更新任务 #{kwargs.get('task_id', '')}",
    },
    "task_list": {
        "formatter": lambda kwargs: "查看任务列表",
    },
    "claim_task": {
        "formatter": lambda kwargs: f"认领任务 #{kwargs.get('task_id', '')}",
    },
    "task": {
        "formatter": lambda kwargs: "委派子代理",
    },
    "ask_user": {
        "formatter": lambda kwargs: f"提问: {str(kwargs.get('question', ''))[:40]}",
    },
    "send_message": {
        "formatter": lambda kwargs: f"发送消息给 {kwargs.get('to', '')}" + (" [blocking]" if kwargs.get("blocking") else ""),
    },
    "read_inbox": {
        "formatter": lambda kwargs: "检查收件箱",
    },
    "broadcast": {
        "formatter": lambda kwargs: "广播消息",
    },
    "spawn_teammate": {
        "formatter": lambda kwargs: f"创建队友: {kwargs.get('name', '')}",
    },
    "list_teammates": {
        "formatter": lambda kwargs: "查看队友列表",
    },
    "shutdown_request": {
        "formatter": lambda kwargs: f"关闭队友: {kwargs.get('teammate', '')}",
    },
    "restart_teammate": {
        "formatter": lambda kwargs: f"重启队友: {kwargs.get('teammate', '')}",
    },
    "plan_approval": {
        "formatter": lambda kwargs: f"审批计划: {kwargs.get('request_id', '')}",
    },
    "load_skill": {
        "formatter": lambda kwargs: f"加载技能: {kwargs.get('name', '')}",
    },
    "compress": {
        "formatter": lambda kwargs: "压缩上下文",
    },
    "idle": {
        "formatter": lambda kwargs: "进入空闲",
    },
}


def _format_tool_display(tool_name: str, tool_input: dict | None) -> str:
    """Format tool name for display using TOOL_META, fallback to raw name."""
    meta = TOOL_META.get(tool_name)
    if meta and "formatter" in meta:
        try:
            return meta["formatter"](tool_input or {})
        except Exception:
            pass
    return tool_name


def tool_schemas_by_name(tool_names: list, agent_name: str = "") -> list:
    schema_map = {tool["name"]: tool for tool in TOOLS}
    tools = [schema_map[name] for name in tool_names if name in schema_map]
    if agent_name and globals().get("MCP_RUNTIME") is not None:
        tools.extend(MCP_RUNTIME.tools_for_agent(agent_name))
    return tools


def lead_tools() -> list:
    names = lead_tool_names()
    if os.getenv("NOVEL_AGENT_AUTO_FINALIZE"):
        names.append("finalize_apply_all")
    tools = tool_schemas_by_name(names)
    if globals().get("MCP_RUNTIME") is not None:
        tools.extend(MCP_RUNTIME.tools_for_agent("lead"))
    return tools


def tools_for_prompt(context: dict = None) -> list:
    ctx = context or {}
    agent_name = str(ctx.get("agent_name", "")).strip()
    if agent_name == "lead":
        return lead_tools()
    subagent_profile = _subagent_profile_for_prompt_agent(agent_name)
    if subagent_profile:
        caller_name = str(ctx.get("subagent_caller_name", "")).strip()
        tool_names = _subagent_effective_tool_names(subagent_profile, caller_name)
        tools = [_subagent_tool_schema(name) for name in tool_names]
        if globals().get("MCP_RUNTIME") is not None:
            tools.extend(MCP_RUNTIME.tools_for_agent(agent_name))
        return tools
    if is_fixed_teammate(agent_name):
        return TEAM.tools_for_agent(agent_name)
    return TOOLS


def _load_novel_context() -> str:
    """动态加载核心世界观和当前卷纲，用于注入系统提示词。"""
    parts = []

    # 加载核心世界观
    global_outline = WORKDIR / "planning" / "outlines" / "global.md"
    if global_outline.exists():
        parts.append(global_outline.read_text(encoding="utf-8").strip())

    # 加载当前卷纲（第一卷，后续可根据进度动态切换）
    vol_path = WORKDIR / "planning" / "outlines" / "volumes" / "VOL-001.md"
    if vol_path.exists():
        parts.append(vol_path.read_text(encoding="utf-8").strip())

    if not parts:
        return ""

    return (
        "# 当前小说写作上下文\n\n"
        "以下是当前正在写作的小说《云阁会期》的核心世界观和当前卷纲。"
        "请在写作过程中严格遵循这些设定。\n\n"
        "---\n\n"
        + "\n\n---\n\n".join(parts)
    )


# 缓存大纲上下文，避免每次 build 都读取文件
_novel_context_cache: str | None = None
_novel_context_mtime: float = 0


def _get_novel_context() -> str:
    """获取大纲上下文，带缓存。"""
    global _novel_context_cache, _novel_context_mtime

    global_outline = WORKDIR / "planning" / "outlines" / "global.md"
    vol_path = WORKDIR / "planning" / "outlines" / "volumes" / "VOL-001.md"

    # 检查文件修改时间
    current_mtime = 0
    if global_outline.exists():
        current_mtime += global_outline.stat().st_mtime
    if vol_path.exists():
        current_mtime += vol_path.stat().st_mtime

    if _novel_context_cache is None or current_mtime != _novel_context_mtime:
        _novel_context_cache = _load_novel_context()
        _novel_context_mtime = current_mtime

    return _novel_context_cache


PROMPTS = PromptRuntime(
    workdir=WORKDIR,
    tools_provider=tools_for_prompt,
    skills_provider=SKILLS.metadata,
    model_provider=current_model_id,
    permissions_config=PERMISSIONS_CONFIG,
    package_dir=PKG_DIR,
)
HOOKS = HookManager(workdir=WORKDIR)



FINALIZATION = ChapterFinalizationManager(WORKDIR, LEDGER_ROOT)
MEMORY_RUNTIME = OpenVikingMemoryRuntime.from_env()
if MEMORY_RUNTIME.is_configured():
    print(f"[memory] {'enabled' if MEMORY_RUNTIME.enabled else 'disabled'}")
else:
    print("[memory] 未配置 OPENVIKING_PATH")
MCP_RUNTIME = MCPRuntime(WORKDIR)
MCP_RUNTIME.initialize()
NOVEL_WORKSPACE = NovelWorkspaceManager(WORKDIR, env_graph_project_id=ACTIVE_GRAPH_PROJECT_ID)
PROGRESS = ProgressReporter(
    min_interval_sec=20,
    max_chars=120,
    now_fn=time.time,
    emit_fn=safe_print_text,
)

from my_novel_agent.finalization_http_proxy import start_proxy_server
start_proxy_server(
    NovelGraphStore.from_env,
    workdir=WORKDIR,
    ledger_root=LEDGER_ROOT,
    port=int(os.getenv("FINALIZATION_PORT", "18765")),
)


def _relative_workdir_path(path: Path) -> str:
    target = Path(path)
    try:
        return str(target.relative_to(WORKDIR))
    except Exception:
        return str(target)


def _log_openviking_error(phase: str, error: str, **extra):
    payload = {"phase": str(phase), "error": str(error)}
    payload.update(extra)
    log_event("openviking_error", "memory", payload)


def _start_repl_session(*, session_id: str = "") -> dict:
    global LOGGER, TRACE
    LOGGER = RuntimeLogger.from_env(WORKDIR, session_id=session_id or None)
    TRACE = TraceLogger()  # 从 NOVEL_AGENT_TRACE 环境变量读取配置
    if TRACE.enabled:
        TRACE.start_session(session_id=LOGGER.session_id, model=current_model_id())
    session_hook_result = HOOKS.run_hooks("SessionStart", {"agent_name": "lead", "agent_kind": "lead"})
    log_event(
        "session_start",
        "repl",
        {
            "workdir": str(WORKDIR),
            "model": current_model_id(),
            "log_path": _relative_workdir_path(LOGGER.log_path) if LOGGER and LOGGER.log_path else None,
            "hook_result": session_hook_result,
        },
    )
    memory_result = {"ok": False, "skipped": "uninitialized"}
    if MEMORY_RUNTIME is not None:
        memory_result = MEMORY_RUNTIME.start_session(LOGGER.session_id)
        if memory_result.get("ok"):
            log_event(
                "openviking_session_ready",
                "memory",
                {
                    "session_id": LOGGER.session_id,
                    "path": getattr(MEMORY_RUNTIME, "path", ""),
                },
            )
        elif memory_result.get("error"):
            _log_openviking_error(
                "session_ready",
                memory_result.get("error"),
                session_id=LOGGER.session_id,
                path=getattr(MEMORY_RUNTIME, "path", ""),
            )
    return {"session_hook_result": session_hook_result, "memory_result": memory_result}


def _sync_openviking_message(role: str, content) -> dict:
    if MEMORY_RUNTIME is None:
        return {"ok": False, "skipped": "uninitialized"}
    result = MEMORY_RUNTIME.sync_message(role, content)
    if result.get("ok"):
        log_event(
            "openviking_message_synced",
            "memory",
            {
                "session_id": getattr(MEMORY_RUNTIME, "session_id", ""),
                "role": str(role),
                "chars": int(result.get("chars") or 0),
            },
        )
    elif result.get("error"):
        _log_openviking_error(
            "sync_message",
            result.get("error"),
            session_id=getattr(MEMORY_RUNTIME, "session_id", ""),
            role=str(role),
        )
    return result


def _request_openviking_commit(reason: str, *, allow_disabled: bool) -> dict:
    if MEMORY_RUNTIME is None:
        return {"ok": False, "skipped": "uninitialized"}
    log_event(
        "openviking_commit_requested",
        "memory",
        {
            "session_id": getattr(MEMORY_RUNTIME, "session_id", ""),
            "reason": str(reason),
        },
    )
    result = MEMORY_RUNTIME.commit(allow_disabled=allow_disabled)
    if result.get("ok"):
        commit_result = dict(result.get("result") or {})
        log_event(
            "openviking_commit_status",
            "memory",
            {
                "session_id": getattr(MEMORY_RUNTIME, "session_id", ""),
                "reason": str(reason),
                **commit_result,
            },
        )
    elif result.get("error"):
        _log_openviking_error(
            "commit",
            result.get("error"),
            session_id=getattr(MEMORY_RUNTIME, "session_id", ""),
            reason=str(reason),
        )
    return result


def _render_session_current() -> str:
    if LOGGER is None:
        return "session: (not started)"
    lines = [
        f"session_id: {LOGGER.session_id}",
        f"log_file: {_relative_workdir_path(LOGGER.log_path) if LOGGER.log_path else '(none)'}",
        f"openviking_session_id: {getattr(MEMORY_RUNTIME, 'session_id', '') or LOGGER.session_id}",
    ]
    if MEMORY_RUNTIME is not None:
        lines.append(f"memory_enabled: {'on' if MEMORY_RUNTIME.enabled else 'off'}")
        lines.append(f"memory_ready: {'yes' if MEMORY_RUNTIME.ready else 'no'}")
    return "\n".join(lines)


def _render_session_list() -> str:
    items = list_session_logs(WORKDIR)
    if not items:
        return "(no sessions)"
    # 从 SessionStore 获取名称
    name_map = {}
    if SESSION_STORE is not None:
        for s in SESSION_STORE.list_sessions():
            name_map[s["session_id"]] = s.get("name", "")
    lines = []
    for item in items:
        marker = "*" if item.get("is_current") else " "
        sid = item["session_id"]
        name = name_map.get(sid, "")
        name_suffix = f" — {name}" if name else ""
        lines.append(f"{marker} {sid}{name_suffix}")
    return "\n".join(lines)


def _render_memory_status() -> str:
    if MEMORY_RUNTIME is None:
        return "OpenViking memory runtime unavailable."
    if getattr(MEMORY_RUNTIME, "last_commit", {}).get("task_id"):
        task_result = MEMORY_RUNTIME.refresh_commit_status()
        if task_result.get("ok"):
            log_event(
                "openviking_commit_status",
                "memory",
                {
                    "session_id": getattr(MEMORY_RUNTIME, "session_id", ""),
                    "reason": "status_poll",
                    **dict(task_result.get("result") or {}),
                },
            )
        elif task_result.get("error"):
            _log_openviking_error(
                "task_status",
                task_result.get("error"),
                session_id=getattr(MEMORY_RUNTIME, "session_id", ""),
            )
    return MEMORY_RUNTIME.render_status()


def _current_session_id() -> str:
    return LOGGER.session_id if LOGGER is not None else ""


def _current_log_path():
    return LOGGER.log_path if LOGGER is not None else None


def _callable_or_default(candidate, default):
    return candidate if callable(candidate) else default


def _resolve_turn_query_text(messages: list, turn_query: str) -> str:
    text = str(turn_query or "").strip()
    if text:
        return text
    for message in reversed(messages):
        if str(message.get("role", "")) != "user":
            continue
        content = message.get("content")
        if isinstance(content, str) and content.strip():
            return content.strip()
    return ""


def _prepare_turn_memory_block(memory_runtime, turn_query_text: str) -> str:
    if memory_runtime is None or not turn_query_text:
        return ""
    try:
        memory_result = memory_runtime.prepare_turn(turn_query_text)
    except Exception as exc:
        memory_result = {"ok": False, "error": str(exc)}
    if memory_result.get("ok"):
        search_result = dict(memory_result.get("result") or {})
        log_event(
            "openviking_search",
            "memory",
            {
                "session_id": getattr(memory_runtime, "session_id", ""),
                "query": turn_query_text,
                "memory_count": len(list(search_result.get("memories") or [])),
            },
        )
        memory_block = str(memory_result.get("memory_block") or "")
        injected_contexts = list(memory_result.get("used_contexts") or [])
        if memory_block.strip():
            log_event(
                "openviking_memory_injected",
                "memory",
                {
                    "session_id": getattr(memory_runtime, "session_id", ""),
                    "count": len(injected_contexts),
                    "contexts": injected_contexts,
                    "chars": len(memory_block),
                },
            )
        if injected_contexts and hasattr(memory_runtime, "record_used"):
            try:
                used_result = memory_runtime.record_used(injected_contexts)
            except Exception as exc:
                used_result = {"ok": False, "error": str(exc)}
            if used_result.get("ok"):
                log_event(
                    "openviking_session_used",
                    "memory",
                    {
                        "session_id": getattr(memory_runtime, "session_id", ""),
                        "contexts": injected_contexts,
                    },
                )
            elif used_result.get("error"):
                log_event(
                    "openviking_error",
                    "memory",
                    {
                        "phase": "session_used",
                        "session_id": getattr(memory_runtime, "session_id", ""),
                        "contexts": injected_contexts,
                        "error": used_result.get("error"),
                    },
                )
        return memory_block
    if memory_result.get("error"):
        log_event(
            "openviking_error",
            "memory",
            {
                "phase": "search",
                "session_id": getattr(memory_runtime, "session_id", ""),
                "query": turn_query_text,
                "error": memory_result.get("error"),
            },
        )
    return ""


# === SECTION: agent_loop ===

# Polling guard constants (module-level for testability)
POLLING_QUERY_TOOLS = frozenset({"task_get", "read_inbox", "task_list", "list_teammates", "check_background",
                                 "get_ledger_brief", "get_character_cards", "resolve_character_ids", "TodoWrite"})
POLLING_PROGRESSIVE_TOOLS = frozenset({"task_create", "task_update", "send_message", "broadcast",
                                       "plan_approval", "write_file", "edit_file",
                                       "update_ledgers", "update_character_cards", "update_graph",
                                       "init_graph_schema", "shutdown_request", "spawn_teammate"})


def should_inject_polling_guard(window: list, threshold: int = 3) -> bool:
    """纯函数：判断工具调用窗口是否应触发轮询护栏。"""
    if len(window) < threshold:
        return False
    return all(t in POLLING_QUERY_TOOLS for t in window[-threshold:])
def agent_loop(messages: list, turn_query: str = ""):
    summarize_log_fn = _callable_or_default(
        globals().get("summarize_log_value"),
        lambda value: {"sha256": None, "chars": len(str(value)), "preview": str(value)[:320]},
    )
    tool_output_log_fields_fn = _callable_or_default(
        globals().get("tool_output_log_fields"),
        lambda _tool_name, output, _status: {"output_mode": "full", "output": output},
    )
    current_model_id_fn = _callable_or_default(
        globals().get("current_model_id"),
        lambda: str(globals().get("MODEL", "")),
    )
    begin_usage_scope_fn = _callable_or_default(globals().get("begin_usage_scope"), lambda _agent: None)
    end_usage_scope_fn = _callable_or_default(globals().get("end_usage_scope"), lambda _scope: None)
    observe_context_estimate_fn = _callable_or_default(
        globals().get("observe_context_estimate"),
        lambda *_args, **_kwargs: {},
    )
    observe_context_actual_fn = _callable_or_default(
        globals().get("observe_context_actual"),
        lambda *_args, **_kwargs: {},
    )
    emit_token_summary_fn = _callable_or_default(
        globals().get("emit_token_summary"),
        lambda *_args, **_kwargs: None,
    )
    progress_emit_fn = _callable_or_default(
        globals().get("emit_progress"),
        lambda *_args, **_kwargs: False,
    )
    plan_context_compaction_fn = _callable_or_default(
        globals().get("plan_context_compaction"),
        lambda **_kwargs: (
            {"tier": 0, "projected_ratio": None, "estimated_input_tokens": 0, "context_window": None},
            {},
        ),
    )
    rule_compact_messages_fn = globals().get("rule_compact_messages")
    tool_progress_snapshot_fn = _callable_or_default(
        globals().get("_tool_progress_snapshot"),
        lambda name, output, status: (
            f"{name} 完成",
            str(output or "")[:120],
            str(status) != "ok",
            str(output or ""),
        ),
    )

    def decision_value(decision, key: str, default=None):
        if isinstance(decision, dict):
            return decision.get(key, default)
        return getattr(decision, key, default)

    def result_value(result, key: str, default=None):
        if isinstance(result, dict):
            return result.get(key, default)
        return getattr(result, key, default)

    usage_scope = begin_usage_scope_fn("lead")
    usage_scope_closed = False

    def close_usage_scope():
        nonlocal usage_scope_closed
        if usage_scope_closed:
            return
        emit_token_summary_fn("lead", current_model_id_fn(), scope=usage_scope)
        end_usage_scope_fn(usage_scope)
        usage_scope_closed = True

    rounds_without_todo = 0
    tool_error_count = 0
    max_tool_errors = 5
    _polling_guard_window = []
    _polling_guard_injected = False
    auto_tier3_failures = 0
    auto_tier3_disabled = False
    started_emitted = False
    memory_runtime = globals().get("MEMORY_RUNTIME")
    turn_query_text = _resolve_turn_query_text(messages, turn_query)
    memory_block = _prepare_turn_memory_block(memory_runtime, turn_query_text)
    # 跨闭包共享的轮次状态
    loop_state = {
        "tool_error_limit_exceeded": False,
        "idle_requested": False,
        "manual_compress": False,
        "last_stop_reason": None,
        "phase": "model",  # "model" | "dispatch" | "round_end"
        "current_tool_id": None,
        "partial_results": [],
        "round_tool_details": [],
        "round_tool_total_ms": 0,
        "used_todo": False,
        "trace_request_id": "",
    }

    def _model_call(*, model, system, messages, tools, max_tokens):
        """lead 轮次 pre-stage：注入/重建/压缩/观测/trace + 流式调用 + 响应归一化。"""
        nonlocal started_emitted, auto_tier3_failures, auto_tier3_disabled
        loop_state["phase"] = "model"
        loop_state["partial_results"] = []
        loop_state["round_tool_details"] = []
        loop_state["round_tool_total_ms"] = 0
        loop_state["used_todo"] = False
        if not started_emitted:
            progress_emit_fn(
                "lead",
                "启动",
                "收到请求，开始处理",
                "",
                force=True,
            )
            started_emitted = True
        # s08: drain background notifications
        notifs = BG.drain()
        if notifs:
            txt = "\n".join(f"[bg:{n['task_id']}] {n['status']}: {n['result']}" for n in notifs)
            messages.append({"role": "user", "content": f"<background-results>\n{txt}\n</background-results>"})
            log_event("background_notifications", "lead_loop", {"count": len(notifs), "notifications": notifs})
            progress_emit_fn(
                "lead",
                "通知",
                f"收到 {len(notifs)} 条后台通知",
                "",
            )
        # s10: check lead inbox
        inbox = BUS.read_inbox("lead_agent")
        if inbox:
            for msg in inbox:
                incoming_msg_id = msg.get("_msg_id")
                if incoming_msg_id:
                    BUS.set_reply_target("lead_agent", incoming_msg_id)
            messages.append({"role": "user", "content": f"<inbox>{json.dumps(inbox, indent=2, ensure_ascii=False)}</inbox>"})
            log_event("agent_inbox_messages", "lead_loop", {"agent_name": "lead", "count": len(inbox), "messages": inbox})
            progress_emit_fn(
                "lead",
                "消息",
                f"收到 {len(inbox)} 条队友消息",
                "",
            )
        # LLM call
        system_prompt = PROMPTS.build(
            "lead",
            agent_name="lead",
            agent_role="lead",
            team_name=TEAM.config.get("team_name", "default"),
            runtime_context={
                "novel_context": _get_novel_context(),
                "graph_project_id": ACTIVE_GRAPH_PROJECT_ID or "未配置",
            },
        )
        if memory_block:
            system_prompt = system_prompt + "\n\n" + memory_block
        lead_tool_schemas = lead_tools()
        log_event(
            "model_request",
            "lead_loop",
            {
                "model": current_model_id_fn(),
                "message_count": len(messages),
                "recent_message_count": min(2, len(messages)),
                "recent_messages_meta": summarize_log_fn(messages[-2:]),
                "system_prompt_len": len(system_prompt),
                "tool_count": len(lead_tool_schemas),
            },
        )
        model_id = current_model_id_fn()
        _mot = max_output_tokens_for_model(model_id)
        request_payload = {
            "system": system_prompt,
            "messages": messages,
            "tools": lead_tool_schemas,
            "max_tokens": _mot,
        }
        compaction_decision, before_compaction_estimate = plan_context_compaction_fn(
            model_id=model_id,
            payload=request_payload,
            max_output_tokens=_mot,
            scope=usage_scope,
        )
        requested_tier = int(decision_value(compaction_decision, "tier", 0) or 0)
        if requested_tier >= 3 and not auto_tier3_disabled:
            try:
                compacted_messages = auto_compact(messages)
            except Exception as exc:
                auto_tier3_failures += 1
                if auto_tier3_failures >= 3:
                    auto_tier3_disabled = True
                log_event(
                    "context_compaction",
                    "lead_loop",
                    {
                        "agent": "lead",
                        "tier": 3,
                        "requested_tier": requested_tier,
                        "before_estimate": int((before_compaction_estimate or {}).get("input_estimate") or 0),
                        "error": str(exc),
                        "summary_called": True,
                        "changed": False,
                        "circuit_open": auto_tier3_disabled,
                        "consecutive_failures": auto_tier3_failures,
                    },
                )
                progress_emit_fn(
                    "lead",
                    "上下文压缩",
                    f"Tier3 失败 ({auto_tier3_failures}次)",
                    "保留原上下文继续",
                    is_error=True,
                    error_text=str(exc),
                )
            else:
                auto_tier3_failures = 0
                if compacted_messages != messages:
                    messages[:] = list(compacted_messages)
                    request_payload = {
                        "system": system_prompt,
                        "messages": messages,
                        "tools": lead_tool_schemas,
                        "max_tokens": _mot,
                    }
                    _, after_compaction_estimate = plan_context_compaction_fn(
                        model_id=model_id,
                        payload=request_payload,
                        max_output_tokens=_mot,
                        scope=usage_scope,
                    )
                    log_event(
                        "context_compaction",
                        "lead_loop",
                        {
                            "agent": "lead",
                            "tier": 3,
                            "requested_tier": requested_tier,
                            "projected_ratio": decision_value(compaction_decision, "projected_ratio"),
                            "before_estimate": int((before_compaction_estimate or {}).get("input_estimate") or 0),
                            "after_estimate": int((after_compaction_estimate or {}).get("input_estimate") or 0),
                            "summary_called": True,
                            "circuit_open": False,
                        },
                    )
                    before_k = int((before_compaction_estimate or {}).get("input_estimate") or 0) // 1000
                    after_k = int((after_compaction_estimate or {}).get("input_estimate") or 0) // 1000
                    progress_emit_fn(
                        "lead",
                        "上下文压缩",
                        f"Tier3: {before_k}k→{after_k}k",
                        "继续请求模型",
                    )
        applied_tier = min(requested_tier, 2)
        if requested_tier < 3 and applied_tier > 0 and callable(rule_compact_messages_fn):
            try:
                compaction_result = rule_compact_messages_fn(
                    messages,
                    tier=applied_tier,
                    protected_tail_messages=8,
                )
            except Exception as exc:
                log_event(
                    "context_compaction",
                    "lead_loop",
                    {
                        "agent": "lead",
                        "tier": applied_tier,
                        "requested_tier": requested_tier,
                        "before_estimate": int((before_compaction_estimate or {}).get("input_estimate") or 0),
                        "error": str(exc),
                        "summary_called": False,
                        "changed": False,
                    },
                )
            else:
                if bool(result_value(compaction_result, "changed", False)):
                    messages[:] = list(result_value(compaction_result, "messages", messages))
                    stats = dict(result_value(compaction_result, "stats", {}) or {})
                    request_payload = {
                        "system": system_prompt,
                        "messages": messages,
                        "tools": lead_tool_schemas,
                        "max_tokens": _mot,
                    }
                    _, after_compaction_estimate = plan_context_compaction_fn(
                        model_id=model_id,
                        payload=request_payload,
                        max_output_tokens=_mot,
                        scope=usage_scope,
                    )
                    graph_hits = int(stats.get("graph_evidence_preserved") or 0)
                    log_event(
                        "context_compaction",
                        "lead_loop",
                        {
                            "agent": "lead",
                            "tier": applied_tier,
                            "requested_tier": requested_tier,
                            "projected_ratio": decision_value(compaction_decision, "projected_ratio"),
                            "before_estimate": int((before_compaction_estimate or {}).get("input_estimate") or 0),
                            "after_estimate": int((after_compaction_estimate or {}).get("input_estimate") or 0),
                            "summary_called": False,
                            **stats,
                        },
                    )
                    progress_emit_fn(
                        "lead",
                        "上下文整理",
                        f"Tier {applied_tier} 已压缩旧读取与过程消息，保留图谱证据 {graph_hits} 条",
                        "继续请求模型",
                    )
                else:
                    log_event(
                        "context_compaction",
                        "lead_loop",
                        {
                            "agent": "lead",
                            "tier": applied_tier,
                            "requested_tier": requested_tier,
                            "projected_ratio": decision_value(compaction_decision, "projected_ratio"),
                            "before_estimate": int((before_compaction_estimate or {}).get("input_estimate") or 0),
                            "summary_called": False,
                            "changed": False,
                            "reason": "no_compactable_messages",
                        },
                    )
        estimate_meta = observe_context_estimate_fn(
            "lead",
            model_id,
            request_payload,
            _mot,
            scope=usage_scope,
        )
        # Trace: 记录请求
        trace_request_id = f"req_{uuid.uuid4().hex[:8]}"
        loop_state["trace_request_id"] = trace_request_id
        if TRACE and TRACE.enabled:
            TRACE.log_request(
                agent="lead",
                request_id=trace_request_id,
                payload={
                    "model": model_id,
                    "system_prompt": system_prompt,
                    "tools": lead_tool_schemas,
                    "messages": messages,
                    "metadata": {
                        "system_prompt_len": len(system_prompt),
                        "tool_count": len(lead_tool_schemas),
                        "message_count": len(messages),
                    },
                },
            )
        trace_start_time = time.time()

        raw = stream_messages_create(
            model=model_id, system=system_prompt, messages=messages,
            tools=lead_tool_schemas, max_tokens=_mot, print_stream=_resolve_stream_enabled("lead"),
            agent="lead",
        )

        if raw is None:
            raise KeyboardInterrupt

        loop_state["last_stop_reason"] = getattr(raw, "stop_reason", None)
        # Trace: 记录响应
        if TRACE and TRACE.enabled:
            elapsed_ms = int((time.time() - trace_start_time) * 1000)
            TRACE.log_response(
                agent="lead",
                request_id=trace_request_id,
                response={
                    "stop_reason": getattr(raw, "stop_reason", "unknown"),
                    "usage": {
                        "input_tokens": getattr(raw.usage, "input_tokens", 0),
                        "output_tokens": getattr(raw.usage, "output_tokens", 0),
                        "cache_creation_input_tokens": getattr(raw.usage, "cache_creation_input_tokens", 0),
                        "cache_read_input_tokens": getattr(raw.usage, "cache_read_input_tokens", 0),
                    },
                    "content_summary": {
                        "text_blocks": sum(1 for b in raw.content if b.type == "text"),
                        "thinking_blocks": sum(1 for b in raw.content if b.type == "thinking"),
                        "tool_use_blocks": sum(1 for b in raw.content if b.type == "tool_use"),
                    },
                    "content": raw.content,
                    "duration_ms": elapsed_ms,
                },
            )

        usage_snapshot = snapshot_usage(raw)
        observe_context_actual_fn(
            "lead",
            model_id,
            int(estimate_meta.get("payload_units") or 1),
            usage_snapshot,
            scope=usage_scope,
        )
        log_event(
            "model_response",
            "lead_loop",
            {
                "model": model_id,
                "stop_reason": getattr(raw, "stop_reason", None),
                "usage": usage_snapshot,
                "content": getattr(raw, "content", None),
            },
        )
        return _normalize_model_response(raw)

    def _on_event(event_type, payload):
        # tool_start 携带 tool_use_id，供中断时重建部分结果；
        # token_summary 统一由 close_usage_scope 发，此处忽略避免双发。
        if event_type == "tool_start":
            loop_state["current_tool_id"] = (payload or {}).get("tool_use_id")

    def _dispatch(tool_name, tool_input):
        nonlocal tool_error_count, _polling_guard_injected
        loop_state["phase"] = "dispatch"
        tool_started_at = time.time()
        tool_input = dict(tool_input or {})
        progress_reporter = globals().get("PROGRESS")
        if progress_reporter and hasattr(progress_reporter, "emit_tool_start") and tool_name not in ("ask_user", "TodoWrite"):
            progress_reporter.emit_tool_start("lead", tool_name, tool_input)
        log_event("tool_start", "tool", {"tool_name": tool_name, "tool_input": tool_input})
        hook_context = {
            "agent_name": "lead",
            "agent_kind": "lead",
            "tool_name": tool_name,
            "tool_input": tool_input,
        }
        pre_result = HOOKS.run_hooks("PreToolUse", hook_context)
        hook_notes = [f"[Hook message]: {msg}" for msg in pre_result.get("messages", [])]
        log_event(
            "pre_tool_hook",
            "hook",
            {"tool_name": tool_name, "hook_result": pre_result, "tool_input": hook_context["tool_input"]},
        )
        if pre_result.get("blocked"):
            reason = pre_result.get("block_reason", "Blocked by hook")
            blocked_output = f"Tool blocked by PreToolUse hook: {reason}"
            if hook_notes:
                blocked_output = blocked_output + "\n" + "\n".join(hook_notes)
            _blocked_dur_ms = int((time.time() - tool_started_at) * 1000)
            log_event(
                "tool_end",
                "tool",
                {
                    "tool_name": tool_name,
                    "status": "blocked",
                    "duration_ms": _blocked_dur_ms,
                    **tool_output_log_fields_fn(tool_name, blocked_output, "blocked"),
                    "hook_notes": hook_notes,
                },
            )
            loop_state["round_tool_total_ms"] += _blocked_dur_ms
            loop_state["round_tool_details"].append({"name": tool_name, "duration_ms": _blocked_dur_ms, "status": "blocked"})
            blocked_summary, blocked_next, blocked_is_error, blocked_detail = tool_progress_snapshot_fn(
                tool_name,
                blocked_output,
                "blocked",
            )
            progress_emit_fn(
                "lead",
                "阻塞",
                blocked_summary,
                blocked_next,
                is_error=blocked_is_error,
                error_text=blocked_detail,
            )
            blocked_partial = {"type": "tool_result", "tool_use_id": loop_state["current_tool_id"], "content": blocked_output}
            loop_state["partial_results"].append(blocked_partial)
            # legacy: blocked 走 continue，不计错误、不更新轮询窗口
            return ToolResult(output=blocked_output)
        if tool_name == "compress":
            loop_state["manual_compress"] = True
        if tool_name == "idle":
            # lead 调用 idle 视为主动结束 turn（避免派发任务后空转、浪费请求次数）
            loop_state["idle_requested"] = True
            idle_output = "Lead entered idle. Turn ended."
            idle_dur_ms = int((time.time() - tool_started_at) * 1000)
            loop_state["round_tool_total_ms"] += idle_dur_ms
            loop_state["round_tool_details"].append({"name": tool_name, "duration_ms": idle_dur_ms, "status": "ok"})
            loop_state["partial_results"].append(
                {"type": "tool_result", "tool_use_id": loop_state["current_tool_id"], "content": idle_output}
            )
            log_event("tool_end", "tool", {
                "tool_name": tool_name,
                "status": "ok",
                "duration_ms": idle_dur_ms,
                "tool_input": tool_input,
            })
            progress_emit_fn("lead", "空闲", "lead 主动 idle，结束本轮", "")
            # legacy 在此 break 工具循环：control="stop" 同构（后续块不再派发）
            return ToolResult(output=idle_output, control="stop")
        # TodoWrite 特殊处理：注入 agent_name 区分 lead 的 todo
        if tool_name == "TodoWrite":
            tool_status = "ok"
            tool_exc = None
            try:
                output = TODO.update(tool_input["todos"], agent_name="lead")
            except Exception as e:
                tool_status = "error"
                output = f"Error: {e}"
        else:
            handler = TOOL_HANDLERS.get(tool_name)
            tool_status = "ok"
            tool_exc = None
            try:
                if globals().get("MCP_RUNTIME") is not None and MCP_RUNTIME.is_mcp_tool(tool_name):
                    output = MCP_RUNTIME.call_tool(tool_name, hook_context["tool_input"], agent_name="lead")
                else:
                    output = run_with_timeout(handler, **hook_context["tool_input"]) if handler else f"Unknown tool: {tool_name}"
            except Exception as e:
                tool_status = "error"
                tool_error_count += 1
                tool_exc = e
                output = f"Error: {e}"
        hook_context["tool_output"] = output
        post_result = HOOKS.run_hooks("PostToolUse", hook_context)
        hook_notes.extend(f"[Hook note]: {msg}" for msg in post_result.get("messages", []))
        log_event(
            "post_tool_hook",
            "hook",
            {"tool_name": tool_name, "hook_result": post_result},
        )
        if hook_notes:
            output = str(output) + "\n" + "\n".join(hook_notes)
        if tool_status != "ok":
            snapshot_summary, snapshot_next, snapshot_is_error, snapshot_detail = tool_progress_snapshot_fn(
                tool_name,
                output,
                tool_status,
            )
            progress_emit_fn(
                "lead",
                "阻塞",
                snapshot_summary,
                snapshot_next,
                is_error=snapshot_is_error,
                error_text=snapshot_detail,
            )
        output_content = str(output)
        # 成功的 TodoWrite 打印格式化任务列表
        if tool_name == "TodoWrite" and tool_status == "ok":
            safe_print_text(f"[lead] 更新待办\n{_render_todo_progress(output)}")
        _tool_dur_ms = int((time.time() - tool_started_at) * 1000)
        log_event(
            "tool_end",
            "tool",
            {
                "tool_name": tool_name,
                "status": tool_status,
                "duration_ms": _tool_dur_ms,
                "tool_input": hook_context["tool_input"],
                **tool_output_log_fields_fn(tool_name, output, tool_status),
                "hook_notes": hook_notes,
            },
        )
        loop_state["round_tool_total_ms"] += _tool_dur_ms
        loop_state["round_tool_details"].append({"name": tool_name, "duration_ms": _tool_dur_ms, "status": tool_status})
        is_err = True if tool_status == "error" else None
        partial = {"type": "tool_result", "tool_use_id": loop_state["current_tool_id"], "content": output_content}
        if is_err:
            partial["is_error"] = True
        loop_state["partial_results"].append(partial)
        if tool_exc is not None and tool_error_count > max_tool_errors:
            loop_state["tool_error_limit_exceeded"] = True
            progress_emit_fn(
                "lead",
                "阻塞",
                f"{tool_name} 连续失败超过阈值",
                "停止当前轮次并等待人工处理",
                is_error=True,
                error_text=str(tool_exc),
                force=True,
            )
            log_event(
                "agent_loop_error",
                "lead_loop",
                {
                    "phase": "tool_use",
                    "tool_name": tool_name,
                    "error": str(tool_exc),
                    "error_type": type(tool_exc).__name__,
                    "traceback": traceback.format_exc(),
                    "tool_error_count": tool_error_count,
                    "max_tool_errors": max_tool_errors,
                },
            )
            # legacy 在此 break 工具循环：control="stop" 同构（本轮已累积结果照常落盘）
            return ToolResult(output=output_content, is_error=True, control="stop")
        if tool_name == "TodoWrite":
            loop_state["used_todo"] = True
        # Polling guard: track tool calls
        if tool_name in POLLING_PROGRESSIVE_TOOLS:
            _polling_guard_window.clear()
            _polling_guard_injected = False
        else:
            _polling_guard_window.append(tool_name)
        return ToolResult(output=output_content, is_error=is_err)

    def _on_round_end(round_messages):
        """轮末：trace 汇总 / todo 提醒 / 轮询护栏 / 同步调用方 / 手动压缩。"""
        nonlocal rounds_without_todo, _polling_guard_injected
        loop_state["phase"] = "round_end"
        # Trace: 记录本轮工具调用总耗时
        _details = loop_state["round_tool_details"]
        if TRACE and TRACE.enabled and _details:
            TRACE.log_tool_summary(
                agent="lead",
                request_id=loop_state["trace_request_id"],
                total_duration_ms=loop_state["round_tool_total_ms"],
                tool_count=len(_details),
                tools=_details,
            )
        # s03: nag reminder (only when todo workflow is active)
        rounds_without_todo = 0 if loop_state["used_todo"] else rounds_without_todo + 1
        _last_msg = round_messages[-1]
        if TODO.has_open_items(agent_name="lead") and rounds_without_todo >= 5:
            _last_msg["content"].append({"type": "text", "text": "<reminder>Update your todos.</reminder>"})
            log_event("todo_reminder", "lead_loop", {"rounds_without_todo": rounds_without_todo})
        # s03b: polling guard — detect consecutive query-only rounds
        if (not _polling_guard_injected
                and should_inject_polling_guard(_polling_guard_window)):
            _last_msg["content"].append({"type": "text", "text": (
                "<polling_guard>检测到连续轮次只在查询任务状态而无推进动作。"
                "任务进度会通过队友 TodoWrite 自动推送到你的 inbox，不需要主动轮询，若暂时没有可推进任务,end_turn即可。"
                "</polling_guard>"
            )})
            _polling_guard_injected = True
            _polling_guard_window.clear()
            log_event("polling_guard", "lead_loop", {"injected": True})
            progress_emit_fn(
                "lead",
                "轮询护栏",
                "检测到轮询空转，已注入提醒",
                "",
            )
        # 同步回调用方列表（legacy 为原地实时追加；此处保持 REPL 可见性与异常路径下的进度保留）
        messages[:] = round_messages
        log_event("tool_results_appended", "lead_loop", {"result_count": len(_last_msg["content"])})
        # s06: manual compress（legacy 时序：轮末、idle/错误熔断检查之后；
        # idle/熔断出口由 control_stop 先返回，此处不会触发）
        if loop_state["manual_compress"]:
            print("[manual compact]")
            try:
                round_messages[:] = auto_compact(round_messages)
            except Exception as exc:
                log_event("manual_compact_error", "lead_loop", {"error": str(exc), "message_count": len(round_messages)})
                progress_emit_fn(
                    "lead",
                    "阻塞",
                    "手动压缩失败",
                    "保留原上下文并结束本轮",
                    is_error=True,
                    error_text=str(exc),
                    force=True,
                )
            else:
                log_event("manual_compact", "lead_loop", {"message_count": len(round_messages)})
                progress_emit_fn(
                    "lead",
                    "上下文整理",
                    "手动触发 Tier 3 压缩",
                    "压缩完成后结束本轮",
                    force=True,
                )
            messages[:] = round_messages
            raise LoopExit("manual_compress")

    try:
        result = AgentLoop.run(AgentLoopConfig(
            system_prompt="",  # _model_call 每轮重建（novel_context/memory 可变）
            messages=messages,
            tools=[],  # _model_call 每轮重取 lead_tools()（MCP 动态工具）
            tool_dispatch=_dispatch,
            model_client=_CallbackModelClient(_model_call),
            model_id=current_model_id_fn(),
            context_window=context_window_for_model(current_model_id_fn()) or 0,
            max_output_tokens=max_output_tokens_for_model(current_model_id_fn()),
            # 错误熔断由 _dispatch 闭包自管（累计第 6 次 → control stop，
            # 保持 legacy 语义）；骨架限流禁用。on_model_error="raise"：
            # 基建异常照 legacy 冒泡给 REPL（不被 model_error 吞掉）。
            loop_policy=LoopPolicy(max_rounds=None, error_limit=9999, on_model_error="raise"),
            on_event=_on_event,
            on_messages_changed=_on_round_end,
        ))
        messages[:] = result.messages
        if result.reason == "end_turn":
            log_event("turn_complete", "lead_loop", {"stop_reason": loop_state["last_stop_reason"]})
        elif result.reason == "control_stop":
            if loop_state["idle_requested"]:
                log_event("turn_complete", "lead_loop", {"stop_reason": "idle", "via_tool": "idle"})
            elif loop_state["tool_error_limit_exceeded"]:
                log_event(
                    "turn_complete",
                    "lead_loop",
                    {
                        "stop_reason": "tool_error_limit_exceeded",
                        "tool_error_count": tool_error_count,
                        "max_tool_errors": max_tool_errors,
                    },
                )
        elif result.reason == "manual_compress":
            pass  # manual_compact / manual_compact_error 已在 _on_round_end 记录
        elif result.reason == "interrupted":
            # 仅 dispatch 期间中断才补部分结果——修复 legacy 两轮之间中断时
            # _interrupt_results 仍指向上轮已落盘 results 导致重复追加的问题
            if loop_state["phase"] == "dispatch" and loop_state["partial_results"]:
                messages.append({"role": "user", "content": list(loop_state["partial_results"])})
            safe_print_text("\n[lead] 已中断当前 turn")
            log_event("turn_interrupted", "lead_loop", {
                "message_count": len(messages),
            })
    finally:
        close_usage_scope()


def _handle_repl_root_commands(cmd: str, query: str, history: list):
    global MODEL
    if cmd == "/":
        output = render_repl_command_help()
        safe_print_text(output)
        log_event("repl_command", "repl", {"command": "/", "output": output})
        return "continue"
    # /setup - 模型选择配置
    if cmd.strip() in ("/setup", "/model setup"):
        print("[setup] 模型配置", flush=True)

        base_url = os.getenv("ANTHROPIC_BASE_URL", "")
        api_key = os.getenv("ANTHROPIC_API_KEY", "")
        if not base_url or not api_key:
            print("[x] 缺少 ANTHROPIC_BASE_URL 或 ANTHROPIC_API_KEY，请先配置 .env。", flush=True)
            return "continue"

        print("正在从 API 获取可用模型列表...", flush=True)
        result = ModelRuntime.fetch_models_from_api(base_url, api_key)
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

        msg = MODEL_RUNTIME.save_model_from_setup(selected_model)
        MODEL = MODEL_RUNTIME.active_model_id()
        print(msg, flush=True)
        print("提示：运行 /novel new 初始化小说后，图谱 project_id 会自动配置。", flush=True)
        log_event("repl_command", "repl", {"command": "/setup", "model": selected_model})
        return "continue"

    if cmd.startswith("/model"):
        ok, output = execute_model_command(MODEL_RUNTIME, cmd)
        safe_print_text(output)
        log_event(
            "repl_command" if ok else "repl_command_error",
            "repl",
            {
                "command": cmd,
                "ok": ok,
                "output": output,
                "active_model": current_model_id(),
            },
        )
        return "continue"
    if cmd == "/compact":
        if history:
            print("[manual compact via /compact]")
            try:
                history[:] = auto_compact(history)
            except Exception as exc:
                safe_print_text(f"/compact failed: {exc}")
        log_event("repl_command", "repl", {"command": "/compact", "history_len": len(history)})
        return "continue"
    return None


def _handle_repl_novel_workspace_commands(cmd: str, _query: str, _history: list):
    if cmd == "/novel status":
        output = NOVEL_WORKSPACE.render_status()
        safe_print_text(output)
        log_event("repl_command", "novel_workspace", {"command": "/novel status", "output": output})
        return "continue"
    if cmd == "/novel list":
        output = NOVEL_WORKSPACE.render_archive_list()
        safe_print_text(output)
        log_event("repl_command", "novel_workspace", {"command": "/novel list", "output": output})
        return "continue"
    if cmd.startswith("/novel new"):
        raw = cmd.removeprefix("/novel new").strip()
        project_id = ""
        name = raw
        if "--pid" in raw:
            parts = raw.split("--pid", 1)
            name = parts[0].strip()
            project_id = parts[1].strip()
        _request_openviking_commit("novel_new", allow_disabled=False)
        try:
            result = NOVEL_WORKSPACE.start_new_novel(
                name=name,
                project_id=project_id,
                current_session_id=_current_session_id(),
                current_log_path=_current_log_path(),
            )
            active = result["active"]
            safe_print_text(
                f"New novel ready: {active['name']}\n"
                f"graph_project_id={active['graph_project_id']}\n"
                "Current workspace was archived and cleared. Restart the novel agent process to continue."
            )
            log_event(
                "repl_command",
                "novel_workspace",
                {
                    "command": "/novel new",
                    "name": active.get("name"),
                    "graph_project_id": active.get("graph_project_id"),
                    "archive_id": (result.get("archived_current") or {}).get("archive_id"),
                },
            )
            log_event("session_end", "repl", {"reason": "novel_new", "archive_id": (result.get("archived_current") or {}).get("archive_id")})
            return "break"
        except NovelWorkspaceError as exc:
            safe_print_text(f"Novel workspace error: {exc}")
            log_event("repl_command_error", "novel_workspace", {"command": "/novel new", "error": str(exc)})
            return "continue"
    if cmd.startswith("/novel restore"):
        parts = cmd.split(maxsplit=2)
        if len(parts) != 3:
            output = "Usage: /novel restore <archive-id>"
            safe_print_text(output)
            log_event("repl_command_error", "novel_workspace", {"command": "/novel restore", "error": "invalid_usage"})
            return "continue"
        _request_openviking_commit("novel_restore", allow_disabled=False)
        try:
            result = NOVEL_WORKSPACE.restore_archive(
                parts[2],
                current_session_id=_current_session_id(),
                current_log_path=_current_log_path(),
            )
            active = result["active"]
            safe_print_text(
                f"Archive restored: {parts[2]}\n"
                f"name={active['name']} graph_project_id={active['graph_project_id']}\n"
                "Current workspace was archived before restore. Restart the novel agent process to continue."
            )
            log_event(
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
            log_event("session_end", "repl", {"reason": "novel_restore", "archive_id": parts[2]})
            return "break"
        except NovelWorkspaceError as exc:
            safe_print_text(f"Novel workspace error: {exc}")
            log_event("repl_command_error", "novel_workspace", {"command": "/novel restore", "error": str(exc)})
            return "continue"
    return None


def _handle_repl_session_commands(cmd: str, _query: str, history: list):
    if cmd == "/session current":
        output = _render_session_current()
        safe_print_text(output)
        log_event("repl_command", "repl", {"command": "/session current", "output": output})
        return "continue"
    if cmd == "/session list":
        output = _render_session_list()
        safe_print_text(output)
        log_event("repl_command", "repl", {"command": "/session list", "output": output})
        return "continue"
    if cmd.startswith("/session show"):
        parts = cmd.split(maxsplit=2)
        if len(parts) != 3:
            output = "Usage: /session show <session-id>"
            safe_print_text(output)
            log_event("repl_command_error", "repl", {"command": "/session show", "error": "invalid_usage"})
            return "continue"
        try:
            output = render_session_view(WORKDIR, parts[2])
            safe_print_text(output)
            log_event(
                "repl_command",
                "repl",
                {"command": "/session show", "session_id": parts[2], "output": output},
            )
        except Exception as exc:
            safe_print_text(str(exc))
            log_event(
                "repl_command_error",
                "repl",
                {"command": "/session show", "session_id": parts[2], "error": str(exc)},
            )
        return "continue"
    if cmd.startswith("/session switch"):
        parts = cmd.split(maxsplit=2)
        if len(parts) != 3:
            safe_print_text("Usage: /session switch <session-id>")
            log_event("repl_command_error", "repl", {"command": "/session switch", "error": "invalid_usage"})
            return "continue"
        target_id = parts[2].strip()
        target_history, target_meta = SESSION_STORE.load(target_id)
        if target_meta is None:
            safe_print_text(f"会话 {target_id} 不存在。")
            log_event("repl_command_error", "repl", {"command": "/session switch", "error": "not_found"})
            return "continue"
        old_id = LOGGER.session_id
        # 保存当前会话历史和时间戳
        if history:
            SESSION_STORE.append_messages(old_id, [])
        SESSION_STORE.update_meta(old_id, last_active_at=datetime.now(_CST).isoformat(timespec="seconds"))
        # 切换 session
        history.clear()
        history.extend(target_history)
        # 更新 RuntimeLogger 指向新会话
        _start_repl_session(session_id=target_id)
        # 逐个重启 teammates（保留新会话目录下的历史）
        restart_results = []
        for name in fixed_teammate_names():
            result = TEAM.restart_teammate(name)
            restart_results.append(result)
        safe_print_text(f"[team] {'; '.join(restart_results)}")
        log_event("teammates_restarted_on_switch", "team", {"results": restart_results})
        _replay_history(history) if history else None
        safe_print_text(f"[session] 已切换到会话 {target_id} ({target_meta.get('name', '?')}) — {len(history)} 条消息")
        log_event("session_switch", "repl", {"from": old_id, "to": target_id, "history_len": len(history)})
        return "continue"
    if cmd == "/session new":
        _request_openviking_commit("session_new", allow_disabled=False)
        log_event("session_end", "repl", {"reason": "session_new"})
        SESSION_STORE.update_meta(LOGGER.session_id, last_active_at=datetime.now(_CST).isoformat(timespec="seconds"))
        history.clear()
        _start_repl_session()
        SESSION_STORE.create(LOGGER.session_id, name="(新会话)", model=current_model_id())
        # 重启所有 fixed teammate，清空它们的对话历史
        team_restart_result = TEAM.restart_fixed_teammates()
        safe_print_text(f"[team] {team_restart_result}")
        log_event("teammates_restarted", "team", {"result": team_restart_result})
        output = _render_session_current()
        safe_print_text(output)
        log_event("repl_command", "repl", {"command": "/session new", "output": output})
        return "continue"
    return None


def _handle_repl_memory_commands(cmd: str, _query: str, _history: list):
    if cmd == "/memory status":
        output = _render_memory_status()
        safe_print_text(output)
        log_event("repl_command", "repl", {"command": "/memory status", "output": output})
        return "continue"
    if cmd == "/memory commit":
        result = _request_openviking_commit("manual", allow_disabled=True)
        if result.get("ok"):
            output = json.dumps(result.get("result") or {}, ensure_ascii=False, indent=2)
        else:
            output = str(result.get("error") or result.get("skipped") or "memory commit skipped")
        safe_print_text(output)
        log_event("repl_command", "repl", {"command": "/memory commit", "output": output})
        return "continue"
    if cmd == "/memory on":
        if MEMORY_RUNTIME is not None:
            MEMORY_RUNTIME.set_enabled(True)
            if not MEMORY_RUNTIME.ready and LOGGER is not None:
                retry = MEMORY_RUNTIME.start_session(LOGGER.session_id)
                if retry.get("ok"):
                    log_event(
                        "openviking_session_ready",
                        "memory",
                        {
                            "session_id": LOGGER.session_id,
                            "path": getattr(MEMORY_RUNTIME, "path", ""),
                        },
                    )
                elif retry.get("error"):
                    _log_openviking_error(
                        "session_ready",
                        retry.get("error"),
                        session_id=LOGGER.session_id,
                        path=getattr(MEMORY_RUNTIME, "path", ""),
                    )
        output = _render_memory_status()
        safe_print_text(output)
        log_event("repl_command", "repl", {"command": "/memory on", "output": output})
        return "continue"
    if cmd == "/memory off":
        if MEMORY_RUNTIME is not None:
            MEMORY_RUNTIME.set_enabled(False)
        output = _render_memory_status()
        safe_print_text(output)
        log_event("repl_command", "repl", {"command": "/memory off", "output": output})
        return "continue"
    return None


def _handle_repl_questions_commands(cmd: str, _query: str, _history: list):
    if cmd == "/questions":
        output = _render_pending_questions()
        safe_print_text(output)
        log_event("repl_command", "repl", {"command": "/questions", "output": output})
        return "continue"
    if cmd.startswith("/answer"):
        parts = cmd.split(maxsplit=2)
        if len(parts) != 3:
            output = "Usage: /answer <question_id> <answer>"
            safe_print_text(output)
            log_event("repl_command_error", "repl", {"command": "/answer", "error": "invalid_usage"})
            return "continue"
        result = _submit_pending_answer(parts[2], question_id=parts[1], source="slash_answer")
        output = _answer_result_text(result)
        safe_print_text(output)
        log_event(
            "repl_command" if bool(result.get("ok")) else "repl_command_error",
            "repl",
            {"command": "/answer", "question_id": parts[1], "output": output},
        )
        return "continue"
    return None


def _handle_repl_runtime_commands(cmd: str, _query: str, _history: list):
    if cmd == "/mcp status":
        output = MCP_RUNTIME.render_status()
        safe_print_text(output)
        log_event("repl_command", "repl", {"command": "/mcp status", "output": output})
        return "continue"
    if cmd == "/tasks":
        task_output = TASK_MGR.list_all()
        print(task_output)
        log_event("repl_command", "repl", {"command": "/tasks", "output": task_output})
        return "continue"
    if cmd == "/team":
        team_output = TEAM.list_all()
        print(team_output)
        log_event("repl_command", "repl", {"command": "/team", "output": team_output})
        return "continue"
    if cmd == "/inbox":
        inbox_output = json.dumps(BUS.read_inbox("lead_agent"), indent=2, ensure_ascii=False)
        print(inbox_output)
        log_event("repl_command", "repl", {"command": "/inbox", "output": inbox_output})
        return "continue"
    return None


def run_finalize_apply_all() -> str:
    """整体落盘所有 domain 的 actions（ledger → cards → graph）。"""
    if not FINALIZATION.has_pending_actions():
        return json.dumps({"ok": True, "note": "无待落盘内容"}, ensure_ascii=False)
    # 检查 graph_actions 是否为空，并获取详细诊断
    graph_actions, graph_diagnostics = FINALIZATION.load_actions_with_diagnostics("graph")
    if not graph_actions:
        error_msg = "graph_actions 为空，请等待 graph_agent 完成图谱终稿落盘后再调用此工具"
        if graph_diagnostics:
            error_msg += "\n\n格式诊断:\n" + "\n".join(f"  - {d}" for d in graph_diagnostics)
        return json.dumps({
            "ok": False,
            "error": error_msg
        }, ensure_ascii=False)
    plan = FINALIZATION.load_plan()
    chapter_id = plan.get("chapter_id", "UNKNOWN") if plan else "UNKNOWN"
    ledger_apply = lambda cid, ops: apply_ledger_updates(LEDGER_ROOT, cid, ops)
    card_apply = lambda cid, ops: apply_character_card_updates(WORKDIR, cid, ops)
    results = {}
    for domain in ("ledger", "cards", "graph"):
        r = FINALIZATION.apply_all(domain, ledger_apply=ledger_apply, card_apply=card_apply, graph_apply=apply_graph_actions)
        results[domain] = r
    all_ok = all(r["ok"] for r in results.values())
    if all_ok:
        FINALIZATION.clear_all()
    log_event("finalize_apply_all", "chapter_finalization", {
        "chapter_id": chapter_id,
        "all_ok": all_ok,
        "results": {k: {"ok": v["ok"], "applied": len(v.get("applied", [])), "errors": len(v.get("errors", []))} for k, v in results.items()},
    })
    return json.dumps({
        "ok": all_ok,
        "chapter_id": chapter_id,
        "results": {k: {"ok": v["ok"], "applied": len(v.get("applied", [])), "errors": v.get("errors", [])} for k, v in results.items()},
    }, ensure_ascii=False, indent=2)


def _handle_repl_finalization_commands(cmd: str, _query: str, _history: list):
    if cmd == "/finalize_apply" or cmd.startswith("/finalize_apply "):
        parts = cmd.split()
        if len(parts) != 1:
            print("Usage: /finalize_apply")
            log_event("repl_command_error", "chapter_finalization", {"command": "/finalize_apply", "error": "invalid_usage"})
            return "continue"
        if not FINALIZATION.has_pending_actions():
            safe_print_text("无待落盘内容")
            return "continue"
        plan = FINALIZATION.load_plan()
        chapter_id = plan.get("chapter_id", "UNKNOWN") if plan else "UNKNOWN"
        ledger_apply = lambda cid, ops: apply_ledger_updates(LEDGER_ROOT, cid, ops)
        card_apply = lambda cid, ops: apply_character_card_updates(WORKDIR, cid, ops)
        results = {}
        for domain in ("ledger", "cards", "graph"):
            r = FINALIZATION.apply_all(domain, ledger_apply=ledger_apply, card_apply=card_apply, graph_apply=apply_graph_actions)
            results[domain] = r
        FINALIZATION.clear_all()
        lines = []
        for domain, r in results.items():
            status = "ok" if r["ok"] else "failed"
            lines.append(f"  {domain}: {status} (applied={len(r.get('applied', []))}, errors={len(r.get('errors', []))})")
            for err in r.get("errors", []):
                lines.append(f"    - {err}")
        safe_print_text("finalize_apply 结果:\n" + "\n".join(lines))
        log_event("finalize_apply", "chapter_finalization", {"chapter_id": chapter_id, "results": {k: {"ok": v["ok"]} for k, v in results.items()}})
        return "continue"
    return None


def _handle_repl_checkpoint_commands(cmd: str, _query: str, _history: list):
    """Handle /checkpoint commands for state snapshots."""
    if not cmd.startswith("/checkpoint"):
        return None

    parts = cmd.split(maxsplit=2)
    subcmd = parts[1] if len(parts) > 1 else ""
    args = parts[2] if len(parts) > 2 else ""

    manager = CheckpointManager(workdir=WORKDIR)

    # Connect to graph store for graph backup/restore
    try:
        from novel_graph import NovelGraphStore
        graph_store = NovelGraphStore.from_env()
        manager.set_graph_store(graph_store)
    except Exception:
        pass  # Continue without graph support if connection fails

    if subcmd == "create":
        if not args:
            safe_print_text("错误：请提供检查点名称。用法：/checkpoint create <name>")
            log_event("repl_command_error", "checkpoint", {"command": cmd, "error": "missing_name"})
            return "continue"
        result = manager.create_checkpoint(args)
        if result["ok"]:
            safe_print_text(f"检查点已创建：{result['checkpoint_id']}")
            log_event("repl_command", "checkpoint", {"command": cmd, "checkpoint_id": result["checkpoint_id"]})
        else:
            safe_print_text(f"创建检查点失败：{result.get('error', '未知错误')}")
            log_event("repl_command_error", "checkpoint", {"command": cmd, "error": result.get("error", "unknown")})
        return "continue"

    if subcmd == "list":
        checkpoints = manager.list_checkpoints()
        if not checkpoints:
            safe_print_text("没有找到检查点。")
        else:
            lines = ["检查点列表："]
            for cp in checkpoints:
                lines.append(f"  {cp['checkpoint_id']}  名称={cp['name']}  类型={cp['type']}  文件数={cp['file_count']}")
            safe_print_text("\n".join(lines))
        log_event("repl_command", "checkpoint", {"command": cmd, "count": len(checkpoints)})
        return "continue"

    if subcmd == "restore":
        if not args:
            safe_print_text("错误：请提供检查点ID。用法：/checkpoint restore <checkpoint_id>")
            log_event("repl_command_error", "checkpoint", {"command": cmd, "error": "missing_checkpoint_id"})
            return "continue"
        try:
            backup_input = input("是否备份当前状态？(y/n): ").strip().lower()
            backup_current = backup_input == 'y'
            result = manager.restore_checkpoint(args, backup_current=backup_current)
            if result["ok"]:
                message = f"已回溯到检查点：{result['checkpoint_id']}"
                if result.get("backup_checkpoint_id"):
                    message += f"\n已创建备份：{result['backup_checkpoint_id']}"
                safe_print_text(message)
                log_event("repl_command", "checkpoint", {"command": cmd, "checkpoint_id": args, "backup": backup_current})
            else:
                safe_print_text(f"回溯失败：{result.get('error', '未知错误')}")
                log_event("repl_command_error", "checkpoint", {"command": cmd, "error": result.get("error", "unknown")})
        except ValueError as exc:
            safe_print_text(f"回溯失败：{exc}")
            log_event("repl_command_error", "checkpoint", {"command": cmd, "error": str(exc)})
        return "continue"

    safe_print_text(f"未知检查点命令：{subcmd}")
    log_event("repl_command_error", "checkpoint", {"command": cmd, "error": "unknown_subcommand"})
    return "continue"


def _handle_repl_skill_commands(cmd: str, _query: str, _history: list):
    """Handle direct skill name commands (e.g., /graph refinement)."""
    # 处理直接 skill名称命令（如 /graph refinement）
    if cmd.startswith("/") and not cmd.startswith("/skill"):
        skill_name = cmd[1:].strip()  # 去掉前导 /
        if skill_name in SKILLS.skills:
            agent_target = SKILLS.get_agent_target(skill_name)
            if agent_target:
                # 有 agent 字段：创建任务给指定 agent
                skill_content = SKILLS.load(skill_name)
                try:
                    result_json = TASK_MGR.create(
                        subject=f"执行 skill: {skill_name}",
                        context=skill_content,
                        owner=agent_target,
                    )
                    task = json.loads(result_json)
                    safe_print_text(f"已创建任务 #{task['id']}，{agent_target} 将自动执行 [{skill_name}]")
                    log_event("repl_command", "skill", {
                        "command": cmd, "skill_name": skill_name,
                        "agent": agent_target, "task_id": task["id"],
                    })
                except Exception as exc:
                    safe_print_text(f"创建任务失败：{exc}")
                    log_event("repl_command_error", "skill", {"command": cmd, "error": str(exc)})
            else:
                # 无 agent 字段：打印 skill内容
                result = SKILLS.load(skill_name)
                safe_print_text(result)
                log_event("repl_command", "skill", {"command": cmd, "skill_name": skill_name})
            return "continue"

    return None


def _dispatch_repl_command(query: str, history: list):
    cmd = query.strip()
    handlers = (
        _handle_repl_root_commands,
        _handle_repl_novel_workspace_commands,
        _handle_repl_session_commands,
        _handle_repl_memory_commands,
        _handle_repl_questions_commands,
        _handle_repl_runtime_commands,
        _handle_repl_finalization_commands,
        _handle_repl_checkpoint_commands,
        _handle_repl_skill_commands,
    )
    for handler in handlers:
        action = handler(cmd, query, history)
        if action:
            return action
    return None


@contextlib.contextmanager
def _dummy_context():
    yield


# === SECTION: repl ===


def _cleanup_orphan_session_files(session_ids: list) -> None:
    """清理与空 session 对应的 .logs 和 .traces 文件。"""
    for sid in session_ids:
        prefix = sid[:8] if len(sid) >= 8 and sid[:8].isdigit() else None
        # .logs/<date>/session_<id>.jsonl
        if prefix:
            log_file = WORKDIR / ".logs" / prefix / f"session_{sid}.jsonl"
        else:
            log_file = WORKDIR / ".logs" / f"session_{sid}.jsonl"
        if log_file.exists():
            log_file.unlink(missing_ok=True)
        # .traces/<date>/session_<id>.jsonl
        traces_dir = Path(os.environ.get("NOVEL_AGENT_TRACE_DIR", ".traces"))
        if prefix:
            trace_file = WORKDIR / traces_dir / prefix / f"session_{sid}.jsonl"
        else:
            trace_file = WORKDIR / traces_dir / f"session_{sid}.jsonl"
        if trace_file.exists():
            trace_file.unlink(missing_ok=True)


def _try_restore_session(store: SessionStore, session_id: str) -> Optional[list]:
    """检测并恢复之前的会话历史。返回恢复的 history 或 None。"""
    history, meta = store.load(session_id)
    if not meta or not history:
        return None

    name = meta.get("name", session_id)
    turns = meta.get("history_turns", len(history))
    created = meta.get("created_at", "?")[:19]

    print(f"\n[session] 检测到未关闭的会话 \"{session_id}\" ({turns}轮) — {name}")
    print(f"  创建时间: {created}")
    print(f"  是否恢复之前的对话历史？[Y/n] ", end="", flush=True)

    try:
        answer = input().strip().lower()
    except EOFError:
        answer = "y"

    if answer in ("n", "no"):
        print("[session] 已跳过恢复，从空白历史开始。")
        return None

    print(f"[session] 正在恢复 {turns} 轮对话历史...")
    _replay_history(history)
    print(f"[session] 恢复完成。共 {len(history)} 条消息。")
    return history


def _replay_history(history: list) -> None:
    """将历史消息回放到控制台。"""
    for msg in history:
        role = msg.get("role", "?")
        content = msg.get("content", "")

        if role == "user":
            # 跳过工具结果消息（content 是 list of tool_result dicts）
            if isinstance(content, list):
                continue
            text = flatten_text_content(content) if not isinstance(content, str) else content
            if text.strip():
                print_formatted_text(ANSI(f"[32m>> {text}[0m"))

        elif role == "assistant":
            if isinstance(content, list):
                for block in content:
                    if isinstance(block, dict):
                        btype = block.get("type", "")
                        if btype == "text":
                            txt = block.get("text", "")
                            if txt.strip():
                                print_formatted_text(ANSI(f"[36m{txt}[0m"))
                        elif btype == "tool_use":
                            print_formatted_text(ANSI(f"[33m[tool: {block.get('name', '?')}][0m"))
                    elif hasattr(block, "type"):
                        btype = getattr(block, "type", "")
                        if btype == "text":
                            txt = getattr(block, "text", "")
                            if txt.strip():
                                print_formatted_text(ANSI(f"[36m{txt}[0m"))
                        elif btype == "tool_use":
                            print_formatted_text(ANSI(f"[33m[tool: {getattr(block, 'name', '?')}][0m"))
            elif isinstance(content, str) and content.strip():
                print_formatted_text(ANSI(f"[36m{content}[0m"))


def _check_graph_connectivity() -> dict:
    """启动时探测 Neo4j 图谱连接，返回状态字典（不阻塞启动）。"""
    try:
        store = NovelGraphStore.from_env()
    except Exception as exc:
        return {"ok": False, "error": f"创建连接失败: {exc}"}
    try:
        store.driver.verify_connectivity()
        return {"ok": True}
    except Exception as exc:
        return {"ok": False, "error": f"连接不通: {exc}"}
    finally:
        store.close()


def main():
    _start_repl_session()

    # ── 启动时探测 Neo4j 连接 ──
    graph_status = _check_graph_connectivity()
    if graph_status["ok"]:
        safe_print_text("[graph] Neo4j 图谱连接正常")
        log_event("graph_connectivity_check", "startup", {"ok": True})
    else:
        safe_print_text(
            f"[graph] Neo4j 图谱连接失败: {graph_status.get('error', '未知错误')}\n"
            "  图谱相关功能（update_graph / graph_read_cypher / 章节终稿落盘）将不可用。\n"
            "  请检查 NEO4J_URI / NEO4J_PASSWORD 环境变量或确认 Neo4j 服务已启动。\n"
        )
        log_event("graph_connectivity_check", "startup", {"ok": False, "error": graph_status.get("error")})

    stale_ids = TASK_MGR.reset_stale_tasks()
    if stale_ids:
        safe_print_text(f"[team] 已重置中断任务: {', '.join('#' + tid for tid in stale_ids)}")
        log_event("stale_tasks_reset", "task", {"reset_ids": stale_ids})
    ensured = TEAM.ensure_fixed_teammates()
    print(f"[team] {ensured}")
    log_event("fixed_teammates_ensured", "team", {"message": ensured, "members": TEAM.member_names()})
    global SESSION_STORE
    SESSION_STORE = SessionStore(WORKDIR)
    # ── 启动时清理空 session ──
    removed_sessions = SESSION_STORE.cleanup_empty_sessions()
    if removed_sessions:
        _cleanup_orphan_session_files(removed_sessions)
        safe_print_text(f"[session] 已清理 {len(removed_sessions)} 个空会话")
        log_event("empty_sessions_cleaned", "session", {"count": len(removed_sessions), "ids": removed_sessions})
    restored = _try_restore_session(SESSION_STORE, LOGGER.session_id)
    if restored is not None:
        history = restored
    else:
        SESSION_STORE.create(LOGGER.session_id, name="(新会话)", model=current_model_id())
        history = []
    repl_prompt = create_repl_prompt()
    lead_poller = None
    if repl_prompt is not None and patch_stdout is not None:
        lead_poller = LeadInboxPoller(BUS, print, prompt_session=repl_prompt)
        lead_poller.start()
    history_len_before = len(history)
    try:
        with patch_stdout() if patch_stdout is not None else _dummy_context():
            while True:
                try:
                    inbox_evt = lead_poller.inbox_event if lead_poller else None
                    query = read_repl_input(repl_prompt, "\033[36mnovel-agent >> \033[0m", inbox_event=inbox_evt)
                except (EOFError, KeyboardInterrupt) as _repl_exc:
                    import traceback as _tb
                    _exc_name = type(_repl_exc).__name__
                    _exc_repr = repr(_repl_exc)
                    _exc_tb = "".join(_tb.format_exception(type(_repl_exc), _repl_exc, _repl_exc.__traceback__))
                    print(f"[eval-diag] REPL exited: {_exc_name}, stdin.closed={sys.stdin.closed}, "
                          f"stdin.isatty={sys.stdin.isatty()}, history_len={len(history)}, "
                          f"pending_inbox={len(BUS.peek_inbox('lead_agent'))}", flush=True)
                    print(f"[eval-diag] exc_repr: {_exc_repr}", flush=True)
                    if _exc_tb.strip() and _exc_tb.strip() != "NoneType: None":
                        print(f"[eval-diag] exc_tb:\n{_exc_tb}", flush=True)
                    _request_openviking_commit("session_end", allow_disabled=False)
                    log_event("session_end", "repl", {"reason": "keyboard_interrupt_or_eof",
                              "exc_type": _exc_name, "exc_repr": _exc_repr,
                              "exc_tb": _exc_tb, "stdin_closed": sys.stdin.closed})
                    if TRACE and TRACE.enabled:
                        TRACE.end_session(0)
                    SESSION_STORE.update_meta(LOGGER.session_id, last_active_at=datetime.now(_CST).isoformat(timespec="seconds"))
                    break
                # Timeout (prompt returned None): check inbox and process
                if query is None:
                    if lead_poller:
                        lead_poller.inbox_event.clear()
                    pending = BUS.peek_inbox("lead_agent")
                    if pending:
                        log_event("inbox_wakeup", "repl", {"count": len(pending)})
                        if lead_poller:
                            lead_poller.pause()
                        try:
                            agent_loop(history, turn_query=None)
                        finally:
                            if lead_poller:
                                lead_poller.resume()
                        response_content = history[-1]["content"]
                        assistant_text = flatten_text_content(response_content).strip()
                        if assistant_text:
                            _sync_openviking_message("assistant", assistant_text)
                        new_msgs = history[history_len_before:]
                        if new_msgs:
                            SESSION_STORE.append_messages(LOGGER.session_id, new_msgs)
                            history_len_before = len(history)
                        log_event("inbox_wakeup_rendered", "repl", {"history_len": len(history)})
                        print()
                    continue
                log_event("user_input", "repl", {"query": query})
                if query.strip().lower() in ("q", "exit", ""):
                    _request_openviking_commit("session_end", allow_disabled=False)
                    log_event("session_end", "repl", {"reason": "user_exit"})
                    if TRACE and TRACE.enabled:
                        TRACE.end_session(0)
                    SESSION_STORE.update_meta(LOGGER.session_id, last_active_at=datetime.now(_CST).isoformat(timespec="seconds"))
                    break
                if not query.strip().startswith("/"):
                    direct_answer = _submit_pending_answer(query, source="direct_input")
                    if bool(direct_answer.get("ok")):
                        output = _answer_result_text(direct_answer)
                        safe_print_text(output)
                        log_event("repl_command", "repl", {"command": "<direct_answer>", "output": output})
                        continue
                    if str(direct_answer.get("error", "")) != "no_pending_questions":
                        output = _answer_result_text(direct_answer)
                        safe_print_text(output)
                        log_event("repl_command_error", "repl", {"command": "<direct_answer>", "error": output})
                        continue
                command_action = _dispatch_repl_command(query, history)
                if command_action == "break":
                    break
                if command_action == "continue":
                    continue
                if not MODEL_RUNTIME.has_model():
                    safe_print_text("[!] 尚未配置模型，请先运行 /setup 选择模型。")
                    continue
                _sync_openviking_message("user", query)
                history_len_before = len(history)
                history.append({"role": "user", "content": query})
                SESSION_STORE.append_messages(LOGGER.session_id, [history[-1]])
                history_len_before = len(history)  # 排除已保存的用户消息，避免后续重复写入
                current_meta = SESSION_STORE.load(LOGGER.session_id)[1]
                if current_meta and current_meta.get("name") == "(新会话)":
                    SESSION_STORE.set_name(LOGGER.session_id, query.strip()[:50])
                log_event("dispatch_lead_loop", "repl", {"history_len": len(history)})
                if lead_poller:
                    lead_poller.pause()
                try:
                    agent_loop(history, turn_query=query)
                finally:
                    if lead_poller:
                        lead_poller.resume()
                # Render response
                response_content = history[-1]["content"]
                assistant_text = flatten_text_content(response_content).strip()
                if assistant_text:
                    _sync_openviking_message("assistant", assistant_text)
                new_msgs = history[history_len_before:]
                if new_msgs:
                    SESSION_STORE.append_messages(LOGGER.session_id, new_msgs)
                log_event("response_rendered", "repl", {"history_len": len(history)})
                print()
                # Auto-process inbox: if teammates sent messages during
                # agent_loop, process them immediately without waiting for
                # user input.  Also wait for active teammates to finish
                # before returning to the REPL prompt.
                _drain_max_wait = 600  # 最长等待秒数
                _drain_waited = 0
                while True:
                    pending = BUS.peek_inbox("lead_agent")
                    if pending:
                        _drain_waited = 0  # 有消息就重置等待计时
                        log_event("auto_inbox_drain", "repl", {"count": len(pending)})
                        if lead_poller:
                            lead_poller.inbox_event.clear()
                        if lead_poller:
                            lead_poller.pause()
                        try:
                            agent_loop(history, turn_query=None)
                        finally:
                            if lead_poller:
                                lead_poller.resume()
                        response_content = history[-1]["content"]
                        assistant_text = flatten_text_content(response_content).strip()
                        if assistant_text:
                            _sync_openviking_message("assistant", assistant_text)
                        new_msgs = history[history_len_before:]
                        if new_msgs:
                            SESSION_STORE.append_messages(LOGGER.session_id, new_msgs)
                            history_len_before = len(history)
                        log_event("auto_inbox_rendered", "repl", {"history_len": len(history)})
                        print()
                        continue
                    # 无待处理消息：如果有活跃 teammate，等待其完成
                    if TEAM._has_active_teammates() and _drain_waited < _drain_max_wait:
                        time.sleep(POLL_INTERVAL)
                        _drain_waited += POLL_INTERVAL
                        continue
                    break
                # Eval-mode fallback: LeadInboxPoller 不可用时，无条件等待
                # teammate 发送消息，避免消息被永久阻塞在 inbox。
                if not lead_poller:
                    _eval_wait_max = 600  # 最长等待秒数（10分钟）
                    _eval_waited = 0
                    while _eval_waited < _eval_wait_max:
                        time.sleep(POLL_INTERVAL)
                        _eval_waited += POLL_INTERVAL
                        pending = BUS.peek_inbox("lead_agent")
                        if pending:
                            log_event("eval_inbox_drain", "repl",
                                      {"count": len(pending), "waited_s": _eval_waited})
                            try:
                                agent_loop(history, turn_query=None)
                            except Exception:
                                pass
                            response_content = history[-1]["content"]
                            assistant_text = flatten_text_content(response_content).strip()
                            if assistant_text:
                                _sync_openviking_message("assistant", assistant_text)
                            new_msgs = history[history_len_before:]
                            if new_msgs:
                                SESSION_STORE.append_messages(LOGGER.session_id, new_msgs)
                                history_len_before = len(history)
                            _eval_waited = 0  # 有消息就重置计时
                    if _eval_waited > 0:
                        log_event("eval_wait_done", "repl", {"waited_s": _eval_waited})
                    # 最终 drain：处理循环最后一轮 peek_inbox 之后到达的消息
                    final_pending = BUS.peek_inbox("lead_agent")
                    if final_pending:
                        log_event("eval_final_drain", "repl", {"count": len(final_pending)})
                        try:
                            agent_loop(history, turn_query=None)
                        except Exception:
                            pass
    finally:
        if lead_poller:
            lead_poller.stop()


if __name__ == "__main__":
    main()

