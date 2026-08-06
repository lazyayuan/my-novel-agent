"""AgentLoop — unified agent loop deep module.

Extracts the shared loop skeleton (model calling, tool dispatch, compaction,
token observation, error circuit-breaking) from the three duplicate loops
in novel_agent.py (lead / teammate / subagent).
"""
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Literal, Optional, Tuple, Union


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class LoopPolicy:
    """Parameters controlling loop termination and error handling."""

    max_rounds: Optional[int] = None
    error_limit: int = 5
    error_count_mode: str = "per_tool"  # "per_tool" | "per_round"
    token_budget: Optional[int] = None
    on_error_limit: str = "return"  # "return" | "raise"
    on_model_error: str = "return"  # "return" | "raise"


@dataclass
class ToolResult:
    """Result of a tool dispatch call."""

    output: str
    control: str = "continue"  # "continue" | "stop" | "compress_stop"
    is_error: Optional[bool] = None  # None → 按 output 前缀 "error" 推断


class LoopExit(Exception):
    """调用方自定义的循环终止信号。

    可在 model_client.call / tool_dispatch / on_messages_changed 中抛出，
    AgentLoop.run() 将其转换为 LoopResult(reason=exc.reason)。
    用于骨架终止条件之外的退出路径（预算闸、shutdown 请求、idle、手动压缩等）。
    """

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


@dataclass
class LoopResult:
    """Outcome of a single AgentLoop.run() invocation."""

    # "end_turn" | "error_limit" | "max_rounds" | "budget_exhausted" |
    # "control_stop" | "interrupted" | "model_error" | LoopExit 自定义 reason
    reason: str
    messages: List[Dict[str, Any]] = field(default_factory=list)
    usage: Dict[str, Any] = field(default_factory=dict)
    rounds_used: int = 0


@dataclass
class AgentLoopConfig:
    """Configuration for a single AgentLoop.run() invocation."""

    system_prompt: str
    messages: List[Dict[str, Any]]
    tools: List[Dict[str, Any]]
    tool_dispatch: Callable[[str, Dict[str, Any]], "ToolResult"]
    model_client: Any
    model_id: str
    context_window: int
    max_output_tokens: int
    loop_policy: "LoopPolicy" = field(default_factory=LoopPolicy)
    compaction_enabled: bool = False
    stream_enabled: bool = False
    on_event: Optional[Callable[[str, Dict[str, Any]], None]] = None
    on_messages_changed: Optional[Callable[[List[Dict[str, Any]]], None]] = None


# ---------------------------------------------------------------------------
# AgentLoop
# ---------------------------------------------------------------------------

class AgentLoop:
    """Unified agent loop.  Call run() with a config to execute one work phase."""

    @staticmethod
    def run(config: AgentLoopConfig) -> LoopResult:
        messages = list(config.messages)
        total_usage: Dict[str, Any] = {}
        rounds = 0
        policy = config.loop_policy

        # Error tracking
        error_streak: int = 0          # per_tool: consecutive failures of same tool
        error_count_this_round: int = 0  # per_round: errors in current round
        last_error_tool: Optional[str] = None

        try:
          while True:
            # --- Call model ---
            try:
                response = config.model_client.call(
                    model=config.model_id,
                    system=config.system_prompt,
                    messages=messages,
                    tools=config.tools,
                    max_tokens=config.max_output_tokens,
                )
            except LoopExit:
                raise  # 调用方自定义终止，不能被 model_error 路径吞掉
            except Exception:
                if policy.on_model_error == "raise":
                    raise
                return LoopResult(
                    reason="model_error", messages=messages,
                    usage=total_usage, rounds_used=rounds,
                )

            rounds += 1
            _merge_usage(total_usage, getattr(response, "usage", None) or {})

            # --- Post-round checks ---
            if policy.max_rounds is not None and rounds >= policy.max_rounds:
                messages.append(_assistant_message(response))
                _emit_token_summary(config, total_usage)
                return LoopResult(
                    reason="max_rounds", messages=messages,
                    usage=total_usage, rounds_used=rounds,
                )
            if policy.token_budget is not None:
                total_tokens = total_usage.get("input_tokens", 0) + total_usage.get("output_tokens", 0)
                if total_tokens > policy.token_budget:
                    messages.append(_assistant_message(response))
                    _emit_token_summary(config, total_usage)
                    return LoopResult(
                        reason="budget_exhausted", messages=messages,
                        usage=total_usage, rounds_used=rounds,
                    )

            if getattr(response, "stop_reason", None) != "tool_use":
                messages.append(_assistant_message(response))
                _emit_token_summary(config, total_usage)
                return LoopResult(
                    reason="end_turn", messages=messages,
                    usage=total_usage, rounds_used=rounds,
                )

            # --- tool_use → dispatch ---
            messages.append(_assistant_message(response))
            tool_blocks = [
                b for b in (getattr(response, "content", None) or [])
                if isinstance(b, dict) and b.get("type") == "tool_use"
            ]
            tool_result_content = []
            round_had_error = False

            for block in tool_blocks:
                tool_name = block["name"]
                if config.on_event:
                    config.on_event("tool_start", {"tool_name": tool_name, "tool_use_id": block["id"]})
                tr = config.tool_dispatch(tool_name, block.get("input", {}))
                tool_result = {
                    "type": "tool_result",
                    "tool_use_id": block["id"],
                    "content": tr.output,
                }
                if tr.is_error:
                    tool_result["is_error"] = True
                tool_result_content.append(tool_result)

                # --- Error tracking ---
                if tr.is_error is not None:
                    is_error = tr.is_error
                else:
                    is_error = tr.output.startswith("error") if tr.output else False
                if is_error:
                    round_had_error = True
                    if policy.error_count_mode == "per_tool":
                        if tool_name == last_error_tool:
                            error_streak += 1
                        else:
                            error_streak = 1
                            last_error_tool = tool_name
                    else:  # per_round
                        pass  # counted after the round
                else:
                    if policy.error_count_mode == "per_tool":
                        error_streak = 0
                        last_error_tool = None

                # --- Control signal ---
                if tr.control != "continue":
                    messages.append({"role": "user", "content": tool_result_content})
                    if tr.control == "compress_stop":
                        messages = _apply_compaction(messages)
                    if config.on_messages_changed:
                        config.on_messages_changed(messages)
                    _emit_token_summary(config, total_usage)
                    return LoopResult(
                        reason="control_stop", messages=messages,
                        usage=total_usage, rounds_used=rounds,
                    )

            # --- Post-round error limit check ---
            if policy.error_count_mode == "per_round":
                if round_had_error:
                    error_count_this_round += 1
                if error_count_this_round >= policy.error_limit:
                    messages.append({"role": "user", "content": tool_result_content})
                    if policy.on_error_limit == "raise":
                        raise RuntimeError(f"Error limit ({policy.error_limit}) exceeded")
                    _emit_token_summary(config, total_usage)
                    return LoopResult(
                        reason="error_limit", messages=messages,
                        usage=total_usage, rounds_used=rounds,
                    )
            elif policy.error_count_mode == "per_tool":
                if error_streak >= policy.error_limit:
                    messages.append({"role": "user", "content": tool_result_content})
                    if policy.on_error_limit == "raise":
                        raise RuntimeError(f"Error limit ({policy.error_limit}) exceeded for tool '{last_error_tool}'")
                    _emit_token_summary(config, total_usage)
                    return LoopResult(
                        reason="error_limit", messages=messages,
                        usage=total_usage, rounds_used=rounds,
                    )

            # Append tool results and continue
            messages.append({"role": "user", "content": tool_result_content})
            if config.on_messages_changed:
                config.on_messages_changed(messages)
        except KeyboardInterrupt:
            # 覆盖整轮（含 tool_dispatch 与回调）：messages 已含当前轮
            # assistant 消息（若已追加），tool_result 可能缺失，由调用侧重建。
            return LoopResult(
                reason="interrupted", messages=messages,
                usage=total_usage, rounds_used=rounds,
            )
        except LoopExit as exc:
            return LoopResult(
                reason=exc.reason, messages=messages,
                usage=total_usage, rounds_used=rounds,
            )


def _assistant_message(response: Any) -> Dict[str, Any]:
    """Build an assistant message dict from an API response."""
    content = getattr(response, "content", None) or []
    normalized = []
    for block in content:
        if isinstance(block, dict):
            normalized.append(block)
        else:
            normalized.append({
                "type": getattr(block, "type", "text"),
                "text": getattr(block, "text", ""),
            })
    return {"role": "assistant", "content": normalized}


def _merge_usage(total: Dict[str, Any], incoming: Dict[str, Any]) -> None:
    """Add incoming usage numbers into the running total."""
    for key in ("input_tokens", "output_tokens",
                "cache_creation_input_tokens", "cache_read_input_tokens"):
        total[key] = total.get(key, 0) + int(incoming.get(key, 0) or 0)


def _emit_token_summary(config: AgentLoopConfig, usage: Dict[str, Any]) -> None:
    """Emit a token_summary event via on_event callback."""
    if not config.on_event:
        return
    config.on_event("token_summary", {
        "input_tokens": usage.get("input_tokens", 0),
        "output_tokens": usage.get("output_tokens", 0),
        "cache_creation_input_tokens": usage.get("cache_creation_input_tokens", 0),
        "cache_read_input_tokens": usage.get("cache_read_input_tokens", 0),
    })


# ---------------------------------------------------------------------------
# Shared model-round infrastructure (Issue #4/#5 内置化)
#
# 三处 _model_call 闭包（lead/teammate/subagent）共享的请求流水线与压缩逻辑。
# 通过显式回调注入依赖，保持骨架可测试、不耦合 novel_agent 全局。
# ---------------------------------------------------------------------------

@dataclass
class ModelRoundInfra:
    """单次模型请求轮次的静态上下文。"""

    agent: str
    log_category: str
    model_id: str
    system_prompt: str
    tools: List[Dict[str, Any]]
    max_output_tokens: int
    usage_scope: Any = None
    trace_request_id: str = ""


@dataclass
class ModelRoundCallbacks:
    """模型请求流水线的副作用回调（全部可选，缺省为 no-op）。"""

    log_event: Optional[Callable[..., None]] = None
    summarize_log: Optional[Callable[[Any], Dict[str, Any]]] = None
    observe_estimate: Optional[Callable[..., Dict[str, Any]]] = None
    observe_actual: Optional[Callable[..., None]] = None
    snapshot_usage: Optional[Callable[[Any], Dict[str, Any]]] = None
    trace: Any = None
    stream_create: Optional[Callable[..., Any]] = None
    normalize_response: Optional[Callable[[Any], Any]] = None


def execute_model_round(
    messages: List[Dict[str, Any]],
    infra: "ModelRoundInfra",
    cb: "ModelRoundCallbacks",
    *,
    round_log_ctx: Optional[Dict[str, Any]] = None,
    on_after_estimate: Optional[Callable[[Dict[str, Any], Dict[str, Any]], None]] = None,
) -> Tuple[Any, Dict[str, Any]]:
    """执行一次模型请求的共享流水线，返回 (归一化响应, estimate_meta)。

    流水线：model_request 日志 → context_estimate 观测 → [on_after_estimate] →
    trace 请求 → stream 调用 → trace 响应 → context_actual 观测 →
    model_response 日志 → 归一化。
    stream 返回 None 时抛 RuntimeError（与 legacy 三处的失败语义一致）。
    on_after_estimate(estimate_meta, request_payload) 可在 stream 前抛异常中止。
    """
    log_event = cb.log_event or (lambda *a, **k: None)
    summarize_log = cb.summarize_log or (
        lambda value: {"sha256": None, "chars": len(str(value)), "preview": str(value)[:320]}
    )
    observe_estimate = cb.observe_estimate or (lambda *a, **k: {})
    observe_actual = cb.observe_actual or (lambda *a, **k: None)
    snapshot_usage = cb.snapshot_usage or (lambda _resp: {})
    normalize = cb.normalize_response or (lambda r: r)
    ctx = dict(round_log_ctx or {})

    log_event(
        "model_request",
        infra.log_category,
        {
            **ctx,
            "model": infra.model_id,
            "message_count": len(messages),
            "recent_message_count": min(2, len(messages)),
            "recent_messages_meta": summarize_log(messages[-2:]),
            "system_prompt_len": len(infra.system_prompt),
            "tool_count": len(infra.tools),
            "max_tokens": infra.max_output_tokens,
        },
    )
    request_payload = {
        "system": infra.system_prompt,
        "messages": messages,
        "tools": infra.tools,
        "max_tokens": infra.max_output_tokens,
    }
    estimate_meta = observe_estimate(
        infra.agent,
        infra.model_id,
        request_payload,
        infra.max_output_tokens,
        scope=infra.usage_scope,
    ) or {}

    if on_after_estimate is not None:
        on_after_estimate(estimate_meta, request_payload)

    trace = cb.trace
    trace_enabled = bool(trace is not None and getattr(trace, "enabled", False))
    trace_start_time = None
    if trace_enabled:
        trace.log_request(
            agent=infra.agent,
            request_id=infra.trace_request_id,
            payload={
                "model": infra.model_id,
                "system_prompt": infra.system_prompt,
                "tools": infra.tools,
                "messages": messages,
                "metadata": {
                    "system_prompt_len": len(infra.system_prompt),
                    "tool_count": len(infra.tools),
                    "message_count": len(messages),
                },
            },
        )
        import time as _time
        trace_start_time = _time.time()

    raw = cb.stream_create(
        model=infra.model_id,
        system=infra.system_prompt,
        messages=messages,
        tools=infra.tools,
        max_tokens=infra.max_output_tokens,
    )
    if raw is None:
        raise RuntimeError("模型调用失败：未获得有效响应（重试耗尽或被中断）")

    if trace_enabled:
        import time as _time
        elapsed_ms = int((_time.time() - trace_start_time) * 1000)
        usage = getattr(raw, "usage", None)
        content = getattr(raw, "content", None) or []
        trace.log_response(
            agent=infra.agent,
            request_id=infra.trace_request_id,
            response={
                "stop_reason": getattr(raw, "stop_reason", "unknown"),
                "usage": {
                    "input_tokens": getattr(usage, "input_tokens", 0),
                    "output_tokens": getattr(usage, "output_tokens", 0),
                    "cache_creation_input_tokens": getattr(usage, "cache_creation_input_tokens", 0),
                    "cache_read_input_tokens": getattr(usage, "cache_read_input_tokens", 0),
                },
                "content_summary": {
                    "text_blocks": sum(1 for b in content if getattr(b, "type", None) == "text"),
                    "thinking_blocks": sum(1 for b in content if getattr(b, "type", None) == "thinking"),
                    "tool_use_blocks": sum(1 for b in content if getattr(b, "type", None) == "tool_use"),
                },
                "content": content,
                "duration_ms": elapsed_ms,
            },
        )

    usage_snapshot = snapshot_usage(raw)
    observe_actual(
        infra.agent,
        infra.model_id,
        int(estimate_meta.get("payload_units") or 1),
        usage_snapshot,
        scope=infra.usage_scope,
    )
    log_event(
        "model_response",
        infra.log_category,
        {
            **ctx,
            "model": infra.model_id,
            "stop_reason": getattr(raw, "stop_reason", None),
            "usage": usage_snapshot,
            "content": getattr(raw, "content", None),
        },
    )
    return normalize(raw), estimate_meta


def _decision_value(decision: Any, key: str, default: Any = None) -> Any:
    if isinstance(decision, dict):
        return decision.get(key, default)
    return getattr(decision, key, default)


def _result_value(result: Any, key: str, default: Any = None) -> Any:
    if isinstance(result, dict):
        return result.get(key, default)
    return getattr(result, key, default)


@dataclass
class CompactionCallbacks:
    """压缩流水线的副作用回调。"""

    plan_compaction: Callable[..., Tuple[Any, Any]]
    auto_compact: Callable[[List[Dict[str, Any]]], List[Dict[str, Any]]]
    rule_compact: Optional[Callable[..., Any]] = None
    log_event: Optional[Callable[..., None]] = None
    progress_emit: Optional[Callable[..., Any]] = None
    # 压缩实际应用（messages 被原地改写）时触发；lead 用它给记忆游标置兜底标志
    on_compacted: Optional[Callable[[], None]] = None


def apply_tiered_compaction(
    messages: List[Dict[str, Any]],
    requested_tier: int,
    tier3_failures: int,
    tier3_disabled: bool,
    cb: "CompactionCallbacks",
    *,
    agent: str,
    log_category: str,
    round_log_ctx: Optional[Dict[str, Any]] = None,
    protected_tail_messages: int = 8,
) -> Tuple[int, bool]:
    """对 messages 原地应用 tier 2/3 压缩，返回 (新 tier3_failures, tier3_disabled)。

    与 legacy lead/teammate 压缩块同构：tier>=3 走 auto_compact（含熔断），
    tier 1/2 走 rule_compact。所有观测/日志/进度播报经回调发出。
    """
    log_event = cb.log_event or (lambda *a, **k: None)
    progress_emit = cb.progress_emit or (lambda *a, **k: False)
    ctx = dict(round_log_ctx or {})

    def _replan() -> Tuple[Any, Any]:
        return cb.plan_compaction(messages)

    if requested_tier >= 3 and not tier3_disabled:
        _, before_estimate = _replan()
        before_input = int((before_estimate or {}).get("input_estimate") or 0)
        try:
            compacted = cb.auto_compact(messages)
        except Exception as exc:
            tier3_failures += 1
            if tier3_failures >= 3:
                tier3_disabled = True
            log_event(
                "context_compaction",
                log_category,
                {
                    **ctx,
                    "agent": agent,
                    "tier": 3,
                    "requested_tier": requested_tier,
                    "before_estimate": before_input,
                    "error": str(exc),
                    "summary_called": True,
                    "changed": False,
                    "circuit_open": tier3_disabled,
                    "consecutive_failures": tier3_failures,
                },
            )
            progress_emit(
                agent,
                "上下文压缩",
                f"Tier3 失败 ({tier3_failures}次)",
                "保留原上下文继续",
                is_error=True,
                error_text=str(exc),
            )
            return tier3_failures, tier3_disabled
        tier3_failures = 0
        if compacted != messages:
            messages[:] = list(compacted)
            if cb.on_compacted is not None:
                cb.on_compacted()
            _, after_estimate = _replan()
            log_event(
                "context_compaction",
                log_category,
                {
                    **ctx,
                    "agent": agent,
                    "tier": 3,
                    "requested_tier": requested_tier,
                    "before_estimate": before_input,
                    "after_estimate": int((after_estimate or {}).get("input_estimate") or 0),
                    "summary_called": True,
                    "circuit_open": False,
                },
            )
            before_k = before_input // 1000
            after_k = int((after_estimate or {}).get("input_estimate") or 0) // 1000
            progress_emit(
                agent,
                "上下文压缩",
                f"Tier3: {before_k}k→{after_k}k",
                "继续请求模型",
            )
        return tier3_failures, tier3_disabled

    applied_tier = min(requested_tier, 2)
    if requested_tier < 3 and applied_tier > 0 and callable(cb.rule_compact):
        _, before_estimate = _replan()
        before_input = int((before_estimate or {}).get("input_estimate") or 0)
        try:
            compaction_result = cb.rule_compact(
                messages,
                tier=applied_tier,
                protected_tail_messages=protected_tail_messages,
            )
        except Exception as exc:
            log_event(
                "context_compaction",
                log_category,
                {
                    **ctx,
                    "agent": agent,
                    "tier": applied_tier,
                    "requested_tier": requested_tier,
                    "before_estimate": before_input,
                    "error": str(exc),
                    "summary_called": False,
                    "changed": False,
                },
            )
            return tier3_failures, tier3_disabled
        if bool(_result_value(compaction_result, "changed", False)):
            messages[:] = list(_result_value(compaction_result, "messages", messages))
            if cb.on_compacted is not None:
                cb.on_compacted()
            stats = dict(_result_value(compaction_result, "stats", {}) or {})
            _, after_estimate = _replan()
            graph_hits = int(stats.get("graph_evidence_preserved") or 0)
            log_event(
                "context_compaction",
                log_category,
                {
                    **ctx,
                    "agent": agent,
                    "tier": applied_tier,
                    "requested_tier": requested_tier,
                    "before_estimate": before_input,
                    "after_estimate": int((after_estimate or {}).get("input_estimate") or 0),
                    "summary_called": False,
                    **stats,
                },
            )
            progress_emit(
                agent,
                "上下文整理",
                f"Tier {applied_tier} 已压缩旧读取与过程消息，保留图谱证据 {graph_hits} 条",
                "继续请求模型",
            )
        else:
            log_event(
                "context_compaction",
                log_category,
                {
                    **ctx,
                    "agent": agent,
                    "tier": applied_tier,
                    "requested_tier": requested_tier,
                    "before_estimate": before_input,
                    "summary_called": False,
                    "changed": False,
                    "reason": "no_compactable_messages",
                },
            )
    return tier3_failures, tier3_disabled


def _apply_compaction(messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Apply Tier3 compaction (summary extraction) to messages."""
    from my_novel_agent.context_compaction import (
        extract_summary_text,
        rule_compact_messages,
        shrink_summary_delta,
    )
    result = rule_compact_messages(messages, tier=2)
    if result.changed:
        return result.messages
    # Fallback: shrink summary delta
    return shrink_summary_delta(messages)
