"""Tests for AgentLoop — the unified agent loop deep module."""
import unittest
from unittest.mock import MagicMock


# These will be imported from the module once it exists.
# For now, define stubs so the test file is syntactically valid.
try:
    from my_novel_agent.agent_loop import (
        AgentLoop,
        AgentLoopConfig,
        CompactionCallbacks,
        LoopExit,
        LoopPolicy,
        LoopResult,
        ModelRoundCallbacks,
        ModelRoundInfra,
        ToolResult,
        apply_tiered_compaction,
        execute_model_round,
    )
except ImportError:
    AgentLoop = None
    AgentLoopConfig = None
    CompactionCallbacks = None
    LoopExit = None
    LoopPolicy = None
    LoopResult = None
    ModelRoundCallbacks = None
    ModelRoundInfra = None
    ToolResult = None
    apply_tiered_compaction = None
    execute_model_round = None


class _FakeResponse:
    """Minimal response object matching the Anthropic API shape."""

    def __init__(self, stop_reason="end_turn", content=None, usage=None):
        self.stop_reason = stop_reason
        self.content = content or [{"type": "text", "text": "ok"}]
        self.usage = usage or {"input_tokens": 100, "output_tokens": 50}


class _FakeModelClient:
    """Fake model client that returns pre-configured responses."""

    def __init__(self, responses=None):
        self._responses = list(responses or [_FakeResponse()])
        self._calls = []

    def call(self, *, model, system, messages, tools, max_tokens):
        self._calls.append({
            "model": model, "system": system, "messages": list(messages),
            "tools": tools, "max_tokens": max_tokens,
        })
        idx = min(len(self._calls) - 1, len(self._responses) - 1)
        return self._responses[idx]


class _FakeModelClientStreaming:
    """Fake model client that uses the streaming context manager interface."""

    def __init__(self, response=None):
        self._response = response or _FakeResponse()
        self._calls = []

    def stream(self, *, model, system, messages, tools, max_tokens):
        self._calls.append({
            "model": model, "system": system, "messages": list(messages),
            "tools": tools, "max_tokens": max_tokens,
        })
        return _FakeStream(self._response)


class _FakeStream:
    """Fake stream context manager."""

    def __init__(self, response):
        self._response = response

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def __iter__(self):
        return iter([])

    def get_final_message(self):
        return self._response


def _make_config(**overrides):
    """Helper to build an AgentLoopConfig with sensible defaults."""
    defaults = dict(
        system_prompt="You are a helpful assistant.",
        messages=[],
        tools=[],
        tool_dispatch=lambda name, inp: ToolResult(output="ok"),
        model_client=_FakeModelClient(),
        model_id="test-model",
        context_window=100000,
        max_output_tokens=4096,
        loop_policy=LoopPolicy(),
        compaction_enabled=False,
        stream_enabled=False,
        on_event=None,
        on_messages_changed=None,
    )
    defaults.update(overrides)
    return AgentLoopConfig(**defaults)


@unittest.skipIf(AgentLoop is None, "agent_loop module not yet implemented")
class TestEndTurn(unittest.TestCase):
    """Ticket #2: basic end_turn / tool_use loop."""

    def test_end_turn_returns_immediately(self):
        """Model returns end_turn → LoopResult with reason='end_turn'."""
        client = _FakeModelClient(responses=[
            _FakeResponse(stop_reason="end_turn", content=[{"type": "text", "text": "hello"}]),
        ])
        config = _make_config(
            model_client=client,
            messages=[{"role": "user", "content": "hi"}],
        )
        result = AgentLoop.run(config)

        self.assertEqual(result.reason, "end_turn")
        self.assertEqual(len(client._calls), 1)
        # messages in result should contain the original user message + assistant
        self.assertTrue(any(m.get("role") == "assistant" for m in result.messages))

    def test_end_turn_preserves_original_messages(self):
        """LoopResult.messages includes the original user message."""
        client = _FakeModelClient(responses=[
            _FakeResponse(stop_reason="end_turn"),
        ])
        config = _make_config(
            model_client=client,
            messages=[{"role": "user", "content": "what is 2+2?"}],
        )
        result = AgentLoop.run(config)

        self.assertTrue(
            any(m.get("content") == "what is 2+2?" for m in result.messages),
            "Original user message should be in result.messages",
        )

    def test_tool_use_calls_dispatch_and_continues(self):
        """Model returns tool_use → dispatch called → result fed back → model returns end_turn."""
        tool_result = ToolResult(output="4")
        dispatch_calls = []

        def dispatch(name, inp):
            dispatch_calls.append((name, inp))
            return tool_result

        client = _FakeModelClient(responses=[
            _FakeResponse(
                stop_reason="tool_use",
                content=[{
                    "type": "tool_use",
                    "id": "tu_1",
                    "name": "calculator",
                    "input": {"expr": "2+2"},
                }],
            ),
            _FakeResponse(
                stop_reason="end_turn",
                content=[{"type": "text", "text": "The answer is 4."}],
            ),
        ])
        config = _make_config(
            model_client=client,
            tool_dispatch=dispatch,
            tools=[{"name": "calculator", "description": "Calculate math"}],
            messages=[{"role": "user", "content": "what is 2+2?"}],
        )
        result = AgentLoop.run(config)

        self.assertEqual(result.reason, "end_turn")
        self.assertEqual(len(client._calls), 2)  # two model calls
        self.assertEqual(len(dispatch_calls), 1)
        self.assertEqual(dispatch_calls[0][0], "calculator")
        self.assertEqual(dispatch_calls[0][1], {"expr": "2+2"})
        # result.messages should contain tool_result
        self.assertTrue(
            any(m.get("role") == "user" and any(
                isinstance(b, dict) and b.get("type") == "tool_result"
                for b in (m.get("content") if isinstance(m.get("content"), list) else [])
            ) for m in result.messages),
            "Tool result should be in messages",
        )

    def test_multiple_tool_calls_in_sequence(self):
        """Multiple sequential tool_use calls all get dispatched."""
        dispatch_calls = []

        def dispatch(name, inp):
            dispatch_calls.append(name)
            return ToolResult(output="done")

        client = _FakeModelClient(responses=[
            _FakeResponse(
                stop_reason="tool_use",
                content=[{"type": "tool_use", "id": "tu_1", "name": "step1", "input": {}}],
            ),
            _FakeResponse(
                stop_reason="tool_use",
                content=[{"type": "tool_use", "id": "tu_2", "name": "step2", "input": {}}],
            ),
            _FakeResponse(stop_reason="end_turn"),
        ])
        config = _make_config(
            model_client=client,
            tool_dispatch=dispatch,
            tools=[],
            messages=[{"role": "user", "content": "do stuff"}],
        )
        result = AgentLoop.run(config)

        self.assertEqual(result.reason, "end_turn")
        self.assertEqual(dispatch_calls, ["step1", "step2"])
        self.assertEqual(len(client._calls), 3)

    def test_parallel_tool_calls_in_one_response(self):
        """Model returns multiple tool_use blocks → all dispatched in one round."""
        dispatch_calls = []

        def dispatch(name, inp):
            dispatch_calls.append(name)
            return ToolResult(output="ok")

        client = _FakeModelClient(responses=[
            _FakeResponse(
                stop_reason="tool_use",
                content=[
                    {"type": "tool_use", "id": "tu_1", "name": "alpha", "input": {}},
                    {"type": "tool_use", "id": "tu_2", "name": "beta", "input": {}},
                ],
            ),
            _FakeResponse(stop_reason="end_turn"),
        ])
        config = _make_config(
            model_client=client,
            tool_dispatch=dispatch,
            tools=[],
            messages=[{"role": "user", "content": "do both"}],
        )
        result = AgentLoop.run(config)

        self.assertEqual(result.reason, "end_turn")
        self.assertEqual(dispatch_calls, ["alpha", "beta"])
        self.assertEqual(len(client._calls), 2)

    def test_rounds_used_counted(self):
        """LoopResult.rounds_used reflects the number of model calls."""
        client = _FakeModelClient(responses=[
            _FakeResponse(
                stop_reason="tool_use",
                content=[{"type": "tool_use", "id": "tu_1", "name": "t", "input": {}}],
            ),
            _FakeResponse(stop_reason="end_turn"),
        ])
        config = _make_config(model_client=client, messages=[{"role": "user", "content": "go"}])
        result = AgentLoop.run(config)
        self.assertEqual(result.rounds_used, 2)


@unittest.skipIf(AgentLoop is None, "agent_loop module not yet implemented")
class TestToolResult(unittest.TestCase):
    """ToolResult data class behavior."""

    def test_default_control_is_continue(self):
        tr = ToolResult(output="hello")
        self.assertEqual(tr.control, "continue")
        self.assertEqual(tr.output, "hello")


# --- Ticket #3: Termination conditions ---


class _ErrorModelClient:
    """Model client that always raises an exception."""

    def __init__(self, error=None):
        self._error = error or RuntimeError("API error")
        self._call_count = 0

    def call(self, **kwargs):
        self._call_count += 1
        raise self._error


class _CountingModelClient:
    """Model client that returns end_turn but counts calls."""

    def __init__(self):
        self._call_count = 0

    def call(self, **kwargs):
        self._call_count += 1
        return _FakeResponse(stop_reason="end_turn")


@unittest.skipIf(AgentLoop is None, "agent_loop module not yet implemented")
class TestErrorCircuitBreaker(unittest.TestCase):
    """Error limit triggers loop termination."""

    def test_model_error_returns_with_reason(self):
        """Single model error with on_model_error='return' → reason='model_error'."""
        client = _ErrorModelClient()
        config = _make_config(
            model_client=client,
            loop_policy=LoopPolicy(on_model_error="return"),
            messages=[{"role": "user", "content": "go"}],
        )
        result = AgentLoop.run(config)
        self.assertEqual(result.reason, "model_error")
        self.assertEqual(result.rounds_used, 0)

    def test_model_error_raises_when_configured(self):
        """on_model_error='raise' → exception propagates."""
        client = _ErrorModelClient(RuntimeError("boom"))
        config = _make_config(
            model_client=client,
            loop_policy=LoopPolicy(on_model_error="raise"),
            messages=[{"role": "user", "content": "go"}],
        )
        with self.assertRaises(RuntimeError):
            AgentLoop.run(config)

    def test_tool_error_limit_per_tool(self):
        """Same tool fails error_limit times → terminates."""
        call_count = 0

        def dispatch(name, inp):
            nonlocal call_count
            call_count += 1
            return ToolResult(output=f"error {call_count}")

        # Model always returns tool_use for "failing_tool", except when
        # loop should stop.  We use error_limit=3 so 3 failed tool calls
        # should trigger termination.
        client = _FakeModelClient(responses=[
            _FakeResponse(stop_reason="tool_use", content=[
                {"type": "tool_use", "id": f"tu_{i}", "name": "failing_tool", "input": {}}
            ])
            for i in range(10)  # more than enough
        ])
        config = _make_config(
            model_client=client,
            tool_dispatch=dispatch,
            loop_policy=LoopPolicy(error_limit=3, error_count_mode="per_tool"),
            messages=[{"role": "user", "content": "go"}],
        )
        result = AgentLoop.run(config)
        self.assertEqual(result.reason, "error_limit")
        self.assertEqual(call_count, 3)

    def test_error_limit_resets_on_success(self):
        """Error count resets when a tool succeeds (per_tool mode)."""
        call_count = 0

        def dispatch(name, inp):
            nonlocal call_count
            call_count += 1
            if name == "fail":
                return ToolResult(output="error")
            return ToolResult(output="ok")

        client = _FakeModelClient(responses=[
            # fail, fail, success, fail, fail, success, fail → 7 calls
            _FakeResponse(stop_reason="tool_use", content=[
                {"type": "tool_use", "id": "tu_1", "name": "fail", "input": {}}
            ]),
            _FakeResponse(stop_reason="tool_use", content=[
                {"type": "tool_use", "id": "tu_2", "name": "fail", "input": {}}
            ]),
            _FakeResponse(stop_reason="tool_use", content=[
                {"type": "tool_use", "id": "tu_3", "name": "ok", "input": {}}
            ]),
            _FakeResponse(stop_reason="tool_use", content=[
                {"type": "tool_use", "id": "tu_4", "name": "fail", "input": {}}
            ]),
            _FakeResponse(stop_reason="tool_use", content=[
                {"type": "tool_use", "id": "tu_5", "name": "fail", "input": {}}
            ]),
            _FakeResponse(stop_reason="tool_use", content=[
                {"type": "tool_use", "id": "tu_6", "name": "ok", "input": {}}
            ]),
            _FakeResponse(stop_reason="tool_use", content=[
                {"type": "tool_use", "id": "tu_7", "name": "fail", "input": {}}
            ]),
            _FakeResponse(stop_reason="end_turn"),
        ])
        config = _make_config(
            model_client=client,
            tool_dispatch=dispatch,
            loop_policy=LoopPolicy(error_limit=3, error_count_mode="per_tool"),
            messages=[{"role": "user", "content": "go"}],
        )
        result = AgentLoop.run(config)
        # Should complete normally — fail streaks never hit 3
        self.assertEqual(result.reason, "end_turn")
        self.assertEqual(call_count, 7)


@unittest.skipIf(AgentLoop is None, "agent_loop module not yet implemented")
class TestMaxRounds(unittest.TestCase):
    """max_rounds terminates the loop."""

    def test_max_rounds_returns_reason(self):
        """Loop hits max_rounds → reason='max_rounds'."""
        client = _FakeModelClient(responses=[
            _FakeResponse(stop_reason="end_turn"),
        ] * 10)
        config = _make_config(
            model_client=client,
            loop_policy=LoopPolicy(max_rounds=1),
            messages=[{"role": "user", "content": "go"}],
        )
        result = AgentLoop.run(config)
        self.assertEqual(result.reason, "max_rounds")
        self.assertEqual(result.rounds_used, 1)

    def test_max_rounds_with_tool_use(self):
        """max_rounds counts tool_use rounds too."""
        call_count = 0

        def dispatch(name, inp):
            return ToolResult(output="ok")

        client = _FakeModelClient(responses=[
            _FakeResponse(stop_reason="tool_use", content=[
                {"type": "tool_use", "id": f"tu_{i}", "name": "t", "input": {}}
            ])
            for i in range(5)
        ])
        config = _make_config(
            model_client=client,
            tool_dispatch=dispatch,
            loop_policy=LoopPolicy(max_rounds=3),
            messages=[{"role": "user", "content": "go"}],
        )
        result = AgentLoop.run(config)
        self.assertEqual(result.reason, "max_rounds")
        self.assertEqual(result.rounds_used, 3)


@unittest.skipIf(AgentLoop is None, "agent_loop module not yet implemented")
class TestTokenBudget(unittest.TestCase):
    """token_budget terminates when usage exceeds budget."""

    def test_budget_exhausted_returns_reason(self):
        """First response already exceeds budget → reason='budget_exhausted'."""
        client = _FakeModelClient(responses=[
            _FakeResponse(
                stop_reason="end_turn",
                usage={"input_tokens": 5000, "output_tokens": 1000},
            ),
        ])
        config = _make_config(
            model_client=client,
            loop_policy=LoopPolicy(token_budget=500),
            messages=[{"role": "user", "content": "go"}],
        )
        result = AgentLoop.run(config)
        self.assertEqual(result.reason, "budget_exhausted")

    def test_budget_not_exceeded_completes_normally(self):
        """Usage within budget → normal end_turn."""
        client = _FakeModelClient(responses=[
            _FakeResponse(
                stop_reason="end_turn",
                usage={"input_tokens": 100, "output_tokens": 50},
            ),
        ])
        config = _make_config(
            model_client=client,
            loop_policy=LoopPolicy(token_budget=10000),
            messages=[{"role": "user", "content": "go"}],
        )
        result = AgentLoop.run(config)
        self.assertEqual(result.reason, "end_turn")


# --- Ticket #4: Control signals + compaction ---


@unittest.skipIf(AgentLoop is None, "agent_loop module not yet implemented")
class TestControlSignals(unittest.TestCase):
    """ToolResult.control signals terminate or compress the loop."""

    def test_control_stop_terminates_immediately(self):
        """control='stop' → reason='control_stop', no further model calls."""
        call_count = [0]

        def dispatch(name, inp):
            call_count[0] += 1
            return ToolResult(output="stopped", control="stop")

        client = _FakeModelClient(responses=[
            _FakeResponse(stop_reason="tool_use", content=[
                {"type": "tool_use", "id": "tu_1", "name": "halt", "input": {}},
            ]),
            _FakeResponse(stop_reason="end_turn"),  # should never be reached
        ])
        config = _make_config(
            model_client=client,
            tool_dispatch=dispatch,
            messages=[{"role": "user", "content": "go"}],
        )
        result = AgentLoop.run(config)
        self.assertEqual(result.reason, "control_stop")
        self.assertEqual(call_count[0], 1)
        self.assertEqual(len(client._calls), 1)  # only one model call

    def test_control_compress_stop_triggers_compression(self):
        """control='compress_stop' → reason='control_stop', messages compressed."""
        def dispatch(name, inp):
            return ToolResult(output="ok", control="compress_stop")

        client = _FakeModelClient(responses=[
            _FakeResponse(stop_reason="tool_use", content=[
                {"type": "tool_use", "id": "tu_1", "name": "compact", "input": {}},
            ]),
        ])
        # Patch the compaction function to verify it's called
        with unittest.mock.patch(
            "my_novel_agent.agent_loop._apply_compaction",  # will be our internal fn
            side_effect=lambda msgs, **kw: [{"role": "user", "content": "[compacted]"}],
        ) as mock_compact:
            config = _make_config(
                model_client=client,
                tool_dispatch=dispatch,
                compaction_enabled=True,
                messages=[{"role": "user", "content": "a" * 10000}],
            )
            result = AgentLoop.run(config)
            self.assertEqual(result.reason, "control_stop")
            # Compression should have been attempted
            # (exact assertion depends on implementation)


@unittest.skipIf(AgentLoop is None, "agent_loop module not yet implemented")
class TestCompaction(unittest.TestCase):
    """compaction_enabled triggers context compression."""

    def test_compaction_disabled_does_not_compress(self):
        """compaction_enabled=False → no compression, messages unchanged."""
        client = _FakeModelClient(responses=[
            _FakeResponse(stop_reason="end_turn"),
        ])
        config = _make_config(
            model_client=client,
            compaction_enabled=False,
            messages=[{"role": "user", "content": "hello"}],
        )
        result = AgentLoop.run(config)
        # Original message preserved
        self.assertTrue(any(m.get("content") == "hello" for m in result.messages))

    def test_compaction_enabled_estimates_and_may_compress(self):
        """compaction_enabled=True → context estimation happens before each model call."""
        client = _FakeModelClient(responses=[
            _FakeResponse(stop_reason="end_turn"),
        ])
        config = _make_config(
            model_client=client,
            compaction_enabled=True,
            context_window=100000,
            messages=[{"role": "user", "content": "hello"}],
        )
        # Should not crash even with small messages (no compression needed)
        result = AgentLoop.run(config)
        self.assertEqual(result.reason, "end_turn")


# --- Ticket #5: Callbacks ---


@unittest.skipIf(AgentLoop is None, "agent_loop module not yet implemented")
class TestCallbacks(unittest.TestCase):
    """on_event and on_messages_changed callbacks."""

    def test_on_messages_changed_called_after_tool_round(self):
        """on_messages_changed fires after each tool_result round."""
        persist_calls = []

        def persist(msgs):
            persist_calls.append(list(msgs))

        def dispatch(name, inp):
            return ToolResult(output="ok")

        client = _FakeModelClient(responses=[
            _FakeResponse(stop_reason="tool_use", content=[
                {"type": "tool_use", "id": "tu_1", "name": "t", "input": {}},
            ]),
            _FakeResponse(stop_reason="end_turn"),
        ])
        config = _make_config(
            model_client=client,
            tool_dispatch=dispatch,
            on_messages_changed=persist,
            messages=[{"role": "user", "content": "go"}],
        )
        result = AgentLoop.run(config)
        self.assertEqual(len(persist_calls), 1)
        # Persisted messages should contain tool_result
        self.assertTrue(any(
            m.get("role") == "user" for m in persist_calls[0]
        ))

    def test_on_messages_changed_not_called_on_end_turn(self):
        """on_messages_changed does NOT fire on pure end_turn (no tool round)."""
        persist_calls = []

        def persist(msgs):
            persist_calls.append(list(msgs))

        client = _FakeModelClient(responses=[
            _FakeResponse(stop_reason="end_turn"),
        ])
        config = _make_config(
            model_client=client,
            on_messages_changed=persist,
            messages=[{"role": "user", "content": "go"}],
        )
        AgentLoop.run(config)
        self.assertEqual(len(persist_calls), 0)

    def test_on_event_called_for_token_summary(self):
        """on_event fires with 'token_summary' at loop end."""
        events = []

        def on_event(event_type, payload):
            events.append((event_type, payload))

        client = _FakeModelClient(responses=[
            _FakeResponse(
                stop_reason="end_turn",
                usage={"input_tokens": 100, "output_tokens": 50},
            ),
        ])
        config = _make_config(
            model_client=client,
            on_event=on_event,
            messages=[{"role": "user", "content": "go"}],
        )
        AgentLoop.run(config)
        summary_events = [e for e in events if e[0] == "token_summary"]
        self.assertTrue(len(summary_events) >= 1)
        payload = summary_events[0][1]
        self.assertIn("input_tokens", payload)

    def test_on_event_called_for_tool_start(self):
        """on_event fires with 'tool_start' before each tool dispatch."""
        events = []

        def on_event(event_type, payload):
            events.append((event_type, payload))

        def dispatch(name, inp):
            return ToolResult(output="ok")

        client = _FakeModelClient(responses=[
            _FakeResponse(stop_reason="tool_use", content=[
                {"type": "tool_use", "id": "tu_1", "name": "my_tool", "input": {}},
            ]),
            _FakeResponse(stop_reason="end_turn"),
        ])
        config = _make_config(
            model_client=client,
            tool_dispatch=dispatch,
            on_event=on_event,
            messages=[{"role": "user", "content": "go"}],
        )
        AgentLoop.run(config)
        tool_starts = [e for e in events if e[0] == "tool_start"]
        self.assertEqual(len(tool_starts), 1)
        self.assertEqual(tool_starts[0][1]["tool_name"], "my_tool")

    def test_callbacks_none_does_not_crash(self):
        """Both callbacks as None should not cause errors."""
        client = _FakeModelClient(responses=[
            _FakeResponse(stop_reason="end_turn"),
        ])
        config = _make_config(
            model_client=client,
            on_event=None,
            on_messages_changed=None,
            messages=[{"role": "user", "content": "go"}],
        )
        result = AgentLoop.run(config)
        self.assertEqual(result.reason, "end_turn")


# --- 集成适配：显式错误标记 / LoopExit / 中断扩展 ---


@unittest.skipIf(AgentLoop is None, "agent_loop module not yet implemented")
class TestIsErrorFlag(unittest.TestCase):
    """ToolResult.is_error 显式标记优先于 output 前缀推断。"""

    def test_is_error_true_counts_error_despite_normal_output(self):
        """is_error=True + 无前缀输出 → 计入错误上限。"""
        call_count = 0

        def dispatch(name, inp):
            nonlocal call_count
            call_count += 1
            return ToolResult(output="工具 read_file 调用失败: boom", is_error=True)

        client = _FakeModelClient(responses=[
            _FakeResponse(stop_reason="tool_use", content=[
                {"type": "tool_use", "id": f"tu_{i}", "name": "t", "input": {}}
            ])
            for i in range(10)
        ])
        config = _make_config(
            model_client=client,
            tool_dispatch=dispatch,
            loop_policy=LoopPolicy(error_limit=3, error_count_mode="per_tool"),
            messages=[{"role": "user", "content": "go"}],
        )
        result = AgentLoop.run(config)
        self.assertEqual(result.reason, "error_limit")
        self.assertEqual(call_count, 3)

    def test_is_error_false_suppresses_prefix_detection(self):
        """is_error=False + "error" 前缀输出 → 不计错，循环正常结束。"""
        call_count = 0

        def dispatch(name, inp):
            nonlocal call_count
            call_count += 1
            return ToolResult(output="error-looking text that is not a failure", is_error=False)

        client = _FakeModelClient(responses=[
            _FakeResponse(stop_reason="tool_use", content=[
                {"type": "tool_use", "id": f"tu_{i}", "name": "t", "input": {}}
            ])
            for i in range(4)
        ] + [_FakeResponse(stop_reason="end_turn")])
        config = _make_config(
            model_client=client,
            tool_dispatch=dispatch,
            loop_policy=LoopPolicy(error_limit=3, error_count_mode="per_tool"),
            messages=[{"role": "user", "content": "go"}],
        )
        result = AgentLoop.run(config)
        self.assertEqual(result.reason, "end_turn")
        self.assertEqual(call_count, 4)

    def test_is_error_true_propagates_to_tool_result_dict(self):
        """is_error=True → tool_result dict 携带 "is_error": True（模型可见）。"""
        def dispatch(name, inp):
            return ToolResult(output="failed", is_error=True)

        client = _FakeModelClient(responses=[
            _FakeResponse(stop_reason="tool_use", content=[
                {"type": "tool_use", "id": "tu_1", "name": "t", "input": {}},
            ]),
            _FakeResponse(stop_reason="end_turn"),
        ])
        config = _make_config(
            model_client=client,
            tool_dispatch=dispatch,
            messages=[{"role": "user", "content": "go"}],
        )
        result = AgentLoop.run(config)
        tool_results = [
            b for m in result.messages
            if m.get("role") == "user" and isinstance(m.get("content"), list)
            for b in m["content"]
            if isinstance(b, dict) and b.get("type") == "tool_result"
        ]
        self.assertEqual(len(tool_results), 1)
        self.assertTrue(tool_results[0].get("is_error"))

    def test_is_error_none_without_prefix_absent_from_dict(self):
        """is_error=None + 正常输出 → tool_result 不带 is_error 键。"""
        def dispatch(name, inp):
            return ToolResult(output="all good")

        client = _FakeModelClient(responses=[
            _FakeResponse(stop_reason="tool_use", content=[
                {"type": "tool_use", "id": "tu_1", "name": "t", "input": {}},
            ]),
            _FakeResponse(stop_reason="end_turn"),
        ])
        config = _make_config(
            model_client=client,
            tool_dispatch=dispatch,
            messages=[{"role": "user", "content": "go"}],
        )
        result = AgentLoop.run(config)
        tool_results = [
            b for m in result.messages
            if m.get("role") == "user" and isinstance(m.get("content"), list)
            for b in m["content"]
            if isinstance(b, dict) and b.get("type") == "tool_result"
        ]
        self.assertNotIn("is_error", tool_results[0])


class _LoopExitModelClient:
    """首次调用即抛 LoopExit 的 fake model client。"""

    def __init__(self, reason):
        self._reason = reason

    def call(self, *, model, system, messages, tools, max_tokens):
        raise LoopExit(self._reason)


@unittest.skipIf(AgentLoop is None, "agent_loop module not yet implemented")
class TestLoopExit(unittest.TestCase):
    """LoopExit 从三个 hook 点抛出均转换为自定义 reason 的 LoopResult。"""

    def test_loop_exit_from_model_client(self):
        config = _make_config(
            model_client=_LoopExitModelClient("budget_exhausted"),
            messages=[{"role": "user", "content": "go"}],
        )
        result = AgentLoop.run(config)
        self.assertEqual(result.reason, "budget_exhausted")
        self.assertEqual(result.rounds_used, 0)

    def test_loop_exit_not_swallowed_as_model_error(self):
        """on_model_error='return' 也不能把 LoopExit 变成 model_error。"""
        config = _make_config(
            model_client=_LoopExitModelClient("shutdown_request"),
            loop_policy=LoopPolicy(on_model_error="return"),
            messages=[{"role": "user", "content": "go"}],
        )
        result = AgentLoop.run(config)
        self.assertEqual(result.reason, "shutdown_request")

    def test_loop_exit_from_tool_dispatch(self):
        def dispatch(name, inp):
            raise LoopExit("idle")

        client = _FakeModelClient(responses=[
            _FakeResponse(stop_reason="tool_use", content=[
                {"type": "tool_use", "id": "tu_1", "name": "idle", "input": {}},
            ]),
        ])
        config = _make_config(
            model_client=client,
            tool_dispatch=dispatch,
            messages=[{"role": "user", "content": "go"}],
        )
        result = AgentLoop.run(config)
        self.assertEqual(result.reason, "idle")
        self.assertEqual(result.rounds_used, 1)

    def test_loop_exit_from_on_messages_changed_keeps_round_messages(self):
        """轮末回调抛 LoopExit 时，该轮 tool_result 已追加到 messages。"""
        def dispatch(name, inp):
            return ToolResult(output="ok")

        def on_changed(msgs):
            raise LoopExit("manual_compress")

        client = _FakeModelClient(responses=[
            _FakeResponse(stop_reason="tool_use", content=[
                {"type": "tool_use", "id": "tu_1", "name": "t", "input": {}},
            ]),
        ])
        config = _make_config(
            model_client=client,
            tool_dispatch=dispatch,
            on_messages_changed=on_changed,
            messages=[{"role": "user", "content": "go"}],
        )
        result = AgentLoop.run(config)
        self.assertEqual(result.reason, "manual_compress")
        self.assertTrue(any(
            m.get("role") == "user" and isinstance(m.get("content"), list) and any(
                isinstance(b, dict) and b.get("type") == "tool_result"
                for b in m["content"]
            )
            for m in result.messages
        ))


@unittest.skipIf(AgentLoop is None, "agent_loop module not yet implemented")
class TestInterruptDuringDispatch(unittest.TestCase):
    """KeyboardInterrupt 发生在工具分发期间也返回 interrupted。"""

    def test_interrupt_in_dispatch_returns_partial_messages(self):
        def dispatch(name, inp):
            raise KeyboardInterrupt()

        client = _FakeModelClient(responses=[
            _FakeResponse(stop_reason="tool_use", content=[
                {"type": "tool_use", "id": "tu_1", "name": "t", "input": {}},
            ]),
        ])
        config = _make_config(
            model_client=client,
            tool_dispatch=dispatch,
            messages=[{"role": "user", "content": "go"}],
        )
        result = AgentLoop.run(config)
        self.assertEqual(result.reason, "interrupted")
        self.assertEqual(result.rounds_used, 1)
        # assistant 消息（含 tool_use）已追加，tool_result 缺失
        self.assertTrue(any(m.get("role") == "assistant" for m in result.messages))
        self.assertFalse(any(
            isinstance(b, dict) and b.get("type") == "tool_result"
            for m in result.messages if isinstance(m.get("content"), list)
            for b in m["content"]
        ))


# ---------------------------------------------------------------------------
# execute_model_round tests
# ---------------------------------------------------------------------------

class TestExecuteModelRound(unittest.TestCase):
    """Tests for the shared model-round pipeline."""

    def _make_infra(self, **overrides):
        defaults = dict(
            agent="test-agent",
            log_category="test",
            model_id="test-model",
            system_prompt="You are a test.",
            tools=[{"name": "foo"}],
            max_output_tokens=1024,
        )
        defaults.update(overrides)
        return ModelRoundInfra(**defaults)

    def _make_callbacks(self, response=None, **overrides):
        resp = response or _FakeResponse()
        defaults = dict(
            stream_create=lambda **kw: resp,
            normalize_response=lambda r: r,
            snapshot_usage=lambda r: {"input_tokens": 100, "output_tokens": 50},
        )
        defaults.update(overrides)
        return ModelRoundCallbacks(**defaults)

    def test_returns_normalized_response_and_estimate(self):
        raw = _FakeResponse(stop_reason="end_turn")
        cb = self._make_callbacks(response=raw)
        result, estimate = execute_model_round(
            [{"role": "user", "content": "hi"}],
            self._make_infra(),
            cb,
        )
        self.assertIs(result, raw)
        self.assertIsInstance(estimate, dict)

    def test_none_response_raises_runtime_error(self):
        cb = self._make_callbacks(stream_create=lambda **kw: None)
        with self.assertRaises(RuntimeError) as ctx:
            execute_model_round([], self._make_infra(), cb)
        self.assertIn("模型调用失败", str(ctx.exception))

    def test_log_event_called_with_model_request_and_response(self):
        events = []
        cb = self._make_callbacks(
            log_event=lambda name, cat, payload: events.append((name, cat)),
        )
        execute_model_round([], self._make_infra(), cb)
        names = [e[0] for e in events]
        self.assertIn("model_request", names)
        self.assertIn("model_response", names)

    def test_observe_estimate_and_actual_called(self):
        calls = {"estimate": 0, "actual": 0}
        cb = self._make_callbacks(
            observe_estimate=lambda *a, **k: (calls.__setitem__("estimate", calls["estimate"] + 1), {"payload_units": 2})[1],
            observe_actual=lambda *a, **k: calls.__setitem__("actual", calls["actual"] + 1),
        )
        execute_model_round([], self._make_infra(), cb)
        self.assertEqual(calls["estimate"], 1)
        self.assertEqual(calls["actual"], 1)

    def test_trace_request_and_response_logged(self):
        trace = MagicMock()
        trace.enabled = True
        cb = self._make_callbacks(trace=trace)
        infra = self._make_infra(trace_request_id="req_abc")
        execute_model_round([], infra, cb)
        trace.log_request.assert_called_once()
        trace.log_response.assert_called_once()
        self.assertEqual(trace.log_request.call_args[1]["request_id"], "req_abc")

    def test_trace_disabled_skips_logging(self):
        trace = MagicMock()
        trace.enabled = False
        cb = self._make_callbacks(trace=trace)
        execute_model_round([], self._make_infra(), cb)
        trace.log_request.assert_not_called()
        trace.log_response.assert_not_called()

    def test_normalize_response_applied(self):
        raw = _FakeResponse()
        sentinel = object()
        cb = self._make_callbacks(response=raw, normalize_response=lambda r: sentinel)
        result, _ = execute_model_round([], self._make_infra(), cb)
        self.assertIs(result, sentinel)

    def test_round_log_ctx_merged_into_events(self):
        events = []
        cb = self._make_callbacks(
            log_event=lambda name, cat, payload: events.append(payload),
        )
        execute_model_round([], self._make_infra(), cb, round_log_ctx={"round_index": 7})
        self.assertTrue(all(e.get("round_index") == 7 for e in events))


# ---------------------------------------------------------------------------
# apply_tiered_compaction tests
# ---------------------------------------------------------------------------

class TestApplyTieredCompaction(unittest.TestCase):
    """Tests for the shared tiered compaction logic."""

    def _make_cb(self, **overrides):
        defaults = dict(
            plan_compaction=lambda messages: (
                {"tier": 0, "projected_ratio": None, "estimated_input_tokens": 0, "context_window": None},
                {"input_estimate": 5000},
            ),
            auto_compact=lambda msgs: list(msgs),
        )
        defaults.update(overrides)
        return CompactionCallbacks(**defaults)

    def test_tier0_noop(self):
        msgs = [{"role": "user", "content": "hi"}]
        original = list(msgs)
        f, d = apply_tiered_compaction(msgs, 0, 0, False, self._make_cb(), agent="a", log_category="t")
        self.assertEqual(msgs, original)
        self.assertEqual(f, 0)
        self.assertFalse(d)

    def test_tier3_success_compacts(self):
        msgs = [{"role": "user", "content": f"msg{i}"} for i in range(20)]
        compacted = msgs[:5]
        cb = self._make_cb(auto_compact=lambda m: compacted)
        f, d = apply_tiered_compaction(msgs, 3, 0, False, cb, agent="a", log_category="t")
        self.assertEqual(len(msgs), 5)
        self.assertEqual(f, 0)
        self.assertFalse(d)

    def test_tier3_failure_increments_counter(self):
        msgs = [{"role": "user", "content": "hi"}]
        cb = self._make_cb(auto_compact=lambda m: (_ for _ in ()).throw(RuntimeError("boom")))
        f, d = apply_tiered_compaction(msgs, 3, 0, False, cb, agent="a", log_category="t")
        self.assertEqual(f, 1)
        self.assertFalse(d)

    def test_tier3_circuit_opens_after_3_failures(self):
        msgs = [{"role": "user", "content": "hi"}]
        cb = self._make_cb(auto_compact=lambda m: (_ for _ in ()).throw(RuntimeError("boom")))
        f, d = apply_tiered_compaction(msgs, 3, 2, False, cb, agent="a", log_category="t")
        self.assertEqual(f, 3)
        self.assertTrue(d)

    def test_tier3_disabled_skips(self):
        msgs = [{"role": "user", "content": "hi"}]
        called = {"auto": False}
        cb = self._make_cb(auto_compact=lambda m: (called.__setitem__("auto", True), m)[1])
        f, d = apply_tiered_compaction(msgs, 3, 3, True, cb, agent="a", log_category="t")
        self.assertFalse(called["auto"])
        self.assertTrue(d)

    def test_tier2_rule_compact_applied(self):
        msgs = [{"role": "user", "content": f"msg{i}"} for i in range(20)]
        compacted = msgs[:8]
        cb = self._make_cb(
            rule_compact=lambda m, **kw: {"messages": compacted, "changed": True, "stats": {"graph_evidence_preserved": 3}},
        )
        f, d = apply_tiered_compaction(msgs, 2, 0, False, cb, agent="a", log_category="t")
        self.assertEqual(len(msgs), 8)

    def test_tier2_no_change_keeps_messages(self):
        msgs = [{"role": "user", "content": "hi"}]
        original = list(msgs)
        cb = self._make_cb(
            rule_compact=lambda m, **kw: {"messages": list(m), "changed": False, "stats": {}},
        )
        apply_tiered_compaction(msgs, 2, 0, False, cb, agent="a", log_category="t")
        self.assertEqual(msgs, original)

    def test_progress_emit_called_on_tier3_success(self):
        progress_calls = []
        msgs = [{"role": "user", "content": f"msg{i}"} for i in range(20)]
        cb = self._make_cb(
            auto_compact=lambda m: m[:5],
            progress_emit=lambda *a, **k: progress_calls.append(a),
        )
        apply_tiered_compaction(msgs, 3, 0, False, cb, agent="a", log_category="t")
        self.assertTrue(any("Tier3" in str(c) for c in progress_calls))


if __name__ == "__main__":
    unittest.main()
