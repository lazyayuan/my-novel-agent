"""LoopRuntime 适配器：novel_agent 三个 loop 调用点共用协作闭包的唯一解析入口。

单向依赖 agent_loop.py（回调 dataclass 所在模块），不反向 import novel_agent。

解析必须惰性发生在每次 loop 入口函数体内（对 novel_agent 的 globals() 调
resolve_loop_runtime），绝不能在 import/启动时预绑定或缓存为模块级单例——
回归测试靠调用时 mock.patch.dict(novel_agent.__dict__, {...}) 注入假依赖。
"""

import dataclasses
from typing import Any, Callable, Mapping, Optional

from my_novel_agent.agent_loop import CompactionCallbacks
from my_novel_agent.agent_loop import ModelRoundCallbacks


# LoopRuntime 字段名 → 来源命名空间（novel_agent globals）中的依赖键名
_SOURCE_KEYS = {
    "summarize_log": "summarize_log_value",
    "tool_output_log_fields": "tool_output_log_fields",
    "current_model_id": "current_model_id",
    "begin_usage_scope": "begin_usage_scope",
    "end_usage_scope": "end_usage_scope",
    "emit_token_summary": "emit_token_summary",
    "observe_estimate": "observe_context_estimate",
    "observe_actual": "observe_context_actual",
    "snapshot_usage": "snapshot_usage",
    "emit_progress": "emit_progress",
    "plan_compaction": "plan_context_compaction",
    "rule_compact": "rule_compact_messages",
    "tool_progress_snapshot": "_tool_progress_snapshot",
    "subagent_token_budget": "subagent_token_budget_for_profile",
}


@dataclasses.dataclass(frozen=True)
class LoopRuntime:
    """三个 loop 调用点的共用协作闭包。

    字段默认值是三份前导兜底 lambda 的唯一权威合并副本；
    current_model_id 的兜底需读来源命名空间的 MODEL，由 resolve_loop_runtime 提供。
    """

    summarize_log: Callable[..., Any] = lambda value: {"sha256": None, "chars": len(str(value)), "preview": str(value)[:320]}
    tool_output_log_fields: Callable[..., Any] = lambda _tool_name, output, _status: {"output_mode": "full", "output": output}
    current_model_id: Callable[[], str] = lambda: ""
    begin_usage_scope: Callable[..., Any] = lambda _agent: None
    end_usage_scope: Callable[..., Any] = lambda _scope: None
    emit_token_summary: Callable[..., Any] = lambda *_args, **_kwargs: None
    observe_estimate: Callable[..., Any] = lambda *_args, **_kwargs: {}
    observe_actual: Callable[..., Any] = lambda *_args, **_kwargs: {}
    snapshot_usage: Callable[..., Any] = lambda _resp: {}
    emit_progress: Callable[..., Any] = lambda *_args, **_kwargs: False
    plan_compaction: Callable[..., Any] = lambda **_kwargs: (
        {"tier": 0, "projected_ratio": None, "estimated_input_tokens": 0, "context_window": None},
        {},
    )
    rule_compact: Optional[Callable[..., Any]] = None
    tool_progress_snapshot: Callable[..., Any] = lambda tool_name, output, status: (
        f"{tool_name} 完成",
        str(output or "")[:120],
        str(status) != "ok",
        str(output or ""),
    )
    subagent_token_budget: Callable[..., Any] = lambda _agent_role: None

    def model_round_callbacks(self, *, log_event, trace, stream_create, normalize_response=None) -> ModelRoundCallbacks:
        return ModelRoundCallbacks(
            log_event=log_event,
            summarize_log=self.summarize_log,
            observe_estimate=self.observe_estimate,
            observe_actual=self.observe_actual,
            snapshot_usage=self.snapshot_usage,
            trace=trace,
            stream_create=stream_create,
            normalize_response=normalize_response,
        )

    def compaction_callbacks(self, *, plan_factory, auto_compact, log_event,
                             on_compacted=None) -> CompactionCallbacks:
        return CompactionCallbacks(
            plan_compaction=plan_factory,
            auto_compact=auto_compact,
            rule_compact=self.rule_compact,
            log_event=log_event,
            progress_emit=self.emit_progress,
            on_compacted=on_compacted,
        )

    def open_scope(self, agent: str):
        return self.begin_usage_scope(agent)

    def close_scope(self, agent: str, scope):
        self.emit_token_summary(agent, self.current_model_id(), scope=scope)
        self.end_usage_scope(scope)


def resolve_loop_runtime(source: Mapping) -> LoopRuntime:
    """从来源命名空间（调用点传 novel_agent 的 globals()）惰性解析 LoopRuntime。

    逐字段：source.get(依赖键) 为 callable 则用之，否则落字段默认。
    每次 loop 入口调用时重新解析，禁止缓存结果。
    """
    defaults = {f.name: f.default for f in dataclasses.fields(LoopRuntime)}
    resolved = {}
    for name, source_key in _SOURCE_KEYS.items():
        candidate = source.get(source_key)
        if callable(candidate):
            resolved[name] = candidate
        elif name == "current_model_id":
            # 兜底需读来源命名空间的 MODEL（同构 legacy 前导的 globals() 语义）
            resolved[name] = lambda: str(source.get("MODEL", ""))
        else:
            resolved[name] = defaults[name]
    return LoopRuntime(**resolved)
