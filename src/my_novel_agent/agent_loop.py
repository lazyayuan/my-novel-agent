"""AgentLoop — unified agent loop deep module.

Extracts the shared loop skeleton (model calling, tool dispatch, compaction,
token observation, error circuit-breaking) from the three duplicate loops
in s_full.py (lead / teammate / subagent).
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
