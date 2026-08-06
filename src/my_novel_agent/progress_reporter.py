import os
import re
import sys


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
    sensitive_re = _PROGRESS_SENSITIVE_RE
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


def _default_emit(text: str):
    print(text)


class ProgressReporter:
    def __init__(
        self,
        *,
        min_interval_sec: int = 0,
        max_chars: int = 120,
        now_fn=None,
        emit_fn=None,
        format_tool_display=None,
    ):
        self.max_chars = max(32, int(max_chars))
        self._emit_fn = emit_fn or _default_emit
        self._format_tool_display_fn = format_tool_display or (lambda tool_name, tool_input: tool_name)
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
        display = self._format_tool_display_fn(tool_name, tool_input)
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

    def set_focus(self, agent: str) -> None:
        """单 agent 模式：只显示指定 agent 的输出。"""
        self._enabled_agents = {agent}

    def set_focus_all(self) -> None:
        """全量模式：恢复 lead + 所有已知队友。"""
        self._enabled_agents = {"lead"} | _PROGRESS_KNOWN_AGENTS