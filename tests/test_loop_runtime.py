"""loop_runtime 单元测试：resolve 命中 / 兜底形状 / 组装映射 / 惰性解析回归锁。

只测外部行为：给定依赖来源 Mapping，产出的 runtime 各字段在调用时表现出
正确的兜底形状；组装出的回调对象字段映射正确；novel_agent._loop_runtime() 在
mock.patch.dict(novel_agent.__dict__, {...}) 下必须拿到被 patch 的值（禁止在
import/启动期提前固化解析）。
"""
import dataclasses
import unittest
from unittest import mock

from my_novel_agent import novel_agent
from my_novel_agent.agent_loop import CompactionCallbacks
from my_novel_agent.agent_loop import ModelRoundCallbacks
from my_novel_agent.loop_runtime import LoopRuntime
from my_novel_agent.loop_runtime import resolve_loop_runtime

_ALL_SOURCES = {
    "summarize_log_value": lambda value: {"s": value},
    "tool_output_log_fields": lambda name, output, status: {"t": output},
    "current_model_id": lambda: "model-hit",
    "begin_usage_scope": lambda agent: {"scope": agent},
    "end_usage_scope": lambda scope: ("end", scope),
    "emit_token_summary": lambda *a, **k: ("summary", a, k),
    "observe_context_estimate": lambda *a, **k: {"est": 1},
    "observe_context_actual": lambda *a, **k: {"act": 1},
    "snapshot_usage": lambda resp: {"snap": resp},
    "emit_progress": lambda *a, **k: True,
    "plan_context_compaction": lambda **kw: ({"tier": 9}, {"x": 1}),
    "rule_compact_messages": lambda msgs, **kw: {"rc": msgs},
    "_tool_progress_snapshot": lambda name, output, status: ("a", "b", False, "c"),
    "subagent_token_budget_for_profile": lambda role: 123,
}


class ResolveLoopRuntimeTests(unittest.TestCase):
    def test_resolve_uses_callable_source_values(self):
        rt = resolve_loop_runtime(dict(_ALL_SOURCES))
        self.assertIs(rt.summarize_log, _ALL_SOURCES["summarize_log_value"])
        self.assertIs(rt.tool_output_log_fields, _ALL_SOURCES["tool_output_log_fields"])
        self.assertIs(rt.current_model_id, _ALL_SOURCES["current_model_id"])
        self.assertIs(rt.begin_usage_scope, _ALL_SOURCES["begin_usage_scope"])
        self.assertIs(rt.end_usage_scope, _ALL_SOURCES["end_usage_scope"])
        self.assertIs(rt.emit_token_summary, _ALL_SOURCES["emit_token_summary"])
        self.assertIs(rt.observe_estimate, _ALL_SOURCES["observe_context_estimate"])
        self.assertIs(rt.observe_actual, _ALL_SOURCES["observe_context_actual"])
        self.assertIs(rt.snapshot_usage, _ALL_SOURCES["snapshot_usage"])
        self.assertIs(rt.emit_progress, _ALL_SOURCES["emit_progress"])
        self.assertIs(rt.plan_compaction, _ALL_SOURCES["plan_context_compaction"])
        self.assertIs(rt.rule_compact, _ALL_SOURCES["rule_compact_messages"])
        self.assertIs(rt.tool_progress_snapshot, _ALL_SOURCES["_tool_progress_snapshot"])
        self.assertIs(rt.subagent_token_budget, _ALL_SOURCES["subagent_token_budget_for_profile"])

    def test_fallback_shapes_when_source_missing(self):
        rt = resolve_loop_runtime({})
        plan, extra = rt.plan_compaction(model_id="m", payload={}, max_output_tokens=1)
        self.assertIsInstance(plan, dict)
        self.assertIn("tier", plan)
        self.assertEqual(extra, {})
        title, preview, is_error, full = rt.tool_progress_snapshot("bash", "out-text", "error")
        self.assertIn("bash", title)
        self.assertEqual(preview, "out-text")
        self.assertIsInstance(is_error, bool)
        self.assertTrue(is_error)
        self.assertEqual(full, "out-text")
        self.assertFalse(rt.tool_progress_snapshot("read", "ok-out", "ok")[2])
        self.assertIs(rt.emit_progress("lead", "阶段", "摘要", "下一步"), False)
        self.assertEqual(rt.snapshot_usage(object()), {})
        self.assertEqual(rt.observe_estimate("a", "m", {}, 1), {})
        self.assertEqual(rt.observe_actual("a", "m", 1, {}), {})
        self.assertIsNone(rt.rule_compact)
        self.assertEqual(
            rt.tool_output_log_fields("graph_read_cypher", "rows", "ok"),
            {"output_mode": "full", "output": "rows"},
        )
        self.assertIsInstance(rt.summarize_log("value"), dict)
        self.assertIsNone(rt.begin_usage_scope("a"))
        self.assertIsNone(rt.end_usage_scope({}))
        self.assertIsNone(rt.emit_token_summary("a", "m"))
        self.assertIsNone(rt.subagent_token_budget("Explore"))
        self.assertIsInstance(rt.current_model_id(), str)

    def test_non_callable_source_values_fall_back(self):
        rt = resolve_loop_runtime({"plan_context_compaction": "not-callable", "rule_compact_messages": None})
        plan, extra = rt.plan_compaction()
        self.assertEqual(plan["tier"], 0)
        self.assertEqual(extra, {})
        self.assertIsNone(rt.rule_compact)

    def test_current_model_id_fallback_reads_source_model(self):
        rt = resolve_loop_runtime({"MODEL": "fallback-model"})
        self.assertEqual(rt.current_model_id(), "fallback-model")

    def test_runtime_is_frozen(self):
        rt = resolve_loop_runtime({})
        with self.assertRaises(dataclasses.FrozenInstanceError):
            rt.plan_compaction = lambda **kw: ({}, {})


class AdapterAssemblyTests(unittest.TestCase):
    def test_model_round_callbacks_field_mapping(self):
        rt = LoopRuntime()
        log_event = lambda *a, **k: None
        trace = object()
        stream_create = lambda **kw: "stream"
        normalize = lambda resp: resp
        cb = rt.model_round_callbacks(
            log_event=log_event, trace=trace, stream_create=stream_create, normalize_response=normalize,
        )
        self.assertIsInstance(cb, ModelRoundCallbacks)
        self.assertIs(cb.log_event, log_event)
        self.assertIs(cb.trace, trace)
        self.assertIs(cb.stream_create, stream_create)
        self.assertIs(cb.normalize_response, normalize)
        self.assertIs(cb.summarize_log, rt.summarize_log)
        self.assertIs(cb.observe_estimate, rt.observe_estimate)
        self.assertIs(cb.observe_actual, rt.observe_actual)
        self.assertIs(cb.snapshot_usage, rt.snapshot_usage)
        self.assertIsNone(rt.model_round_callbacks(log_event=log_event, trace=trace, stream_create=stream_create).normalize_response)

    def test_compaction_callbacks_field_mapping(self):
        rt = LoopRuntime()
        log_event = lambda *a, **k: None
        plan_factory = lambda msgs: ({"tier": 0}, {})
        auto_compact = lambda msgs: msgs
        cb = rt.compaction_callbacks(plan_factory=plan_factory, auto_compact=auto_compact, log_event=log_event)
        self.assertIsInstance(cb, CompactionCallbacks)
        self.assertIs(cb.plan_compaction, plan_factory)
        self.assertIs(cb.auto_compact, auto_compact)
        self.assertIs(cb.log_event, log_event)
        self.assertIs(cb.rule_compact, rt.rule_compact)
        self.assertIs(cb.progress_emit, rt.emit_progress)

    def test_scope_open_close_sequence(self):
        calls = []
        rt = resolve_loop_runtime({
            "begin_usage_scope": lambda agent: {"agent": agent},
            "end_usage_scope": lambda scope: calls.append(("end", scope)),
            "emit_token_summary": lambda agent, model_id, scope=None: calls.append(("emit", agent, model_id, scope)),
            "current_model_id": lambda: "model-x",
        })
        scope = rt.open_scope("lead")
        self.assertEqual(scope, {"agent": "lead"})
        rt.close_scope("lead", scope)
        self.assertEqual(calls, [("emit", "lead", "model-x", scope), ("end", scope)])


class LazyResolutionRegressionTests(unittest.TestCase):
    """可执行契约：解析必须惰性发生在 _loop_runtime() 调用时的 novel_agent globals() 上。"""

    def test_patch_dict_injection_is_visible_to_loop_runtime(self):
        fake_plan = lambda **kw: ({"tier": 7}, {})
        fake_model_id = lambda: "patched-model"
        with mock.patch.dict(novel_agent.__dict__, {
            "plan_context_compaction": fake_plan,
            "current_model_id": fake_model_id,
        }):
            rt = novel_agent._loop_runtime()
            self.assertIs(rt.plan_compaction, fake_plan)
            self.assertEqual(rt.current_model_id(), "patched-model")
        # 退出 patch 后重新解析必须拿到模块真实依赖（证明无缓存单例）
        rt_after = novel_agent._loop_runtime()
        self.assertIsNot(rt_after.plan_compaction, fake_plan)
        self.assertEqual(novel_agent.plan_context_compaction, rt_after.plan_compaction)


if __name__ == "__main__":
    unittest.main()
