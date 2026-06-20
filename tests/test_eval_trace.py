# tests/test_eval_trace.py
import json
import tempfile
import unittest
from pathlib import Path

from eval_trace import parse_trace_session, TraceSession, TraceRequest, TraceResponse, aggregate_metrics, render_for_judge


class TestParseTraceSession(unittest.TestCase):
    def _write_trace(self, dir_path: Path, session_id: str, events: list) -> Path:
        dir_path.mkdir(parents=True, exist_ok=True)
        path = dir_path / f"session_{session_id}.jsonl"
        with path.open("w", encoding="utf-8") as f:
            for ev in events:
                f.write(json.dumps(ev, ensure_ascii=False) + "\n")
        return path

    def test_parse_collects_request_and_response_events(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            date_dir = tmp / "20260620"
            sid = "202606201736-b8e7"
            self._write_trace(date_dir, sid, [
                {"ts": "2026-06-20T09:36:32Z", "epoch_ms": 1, "session_id": sid, "seq": 1, "event": "trace_session_start", "data": {"session_id": sid, "model": "test-model"}},
                {"ts": "2026-06-20T09:36:33Z", "epoch_ms": 2, "session_id": sid, "seq": 2, "event": "trace_request", "agent": "lead", "data": {"request_id": "req_1", "model": "test-model", "system_prompt": "s", "tools": [{"name": "send_message"}], "messages": [], "metadata": {"tool_count": 1, "message_count": 0}}},
                {"ts": "2026-06-20T09:36:34Z", "epoch_ms": 3, "session_id": sid, "seq": 3, "event": "trace_response", "agent": "lead", "data": {"request_id": "req_1", "stop_reason": "tool_use", "usage": {"input_tokens": 100, "output_tokens": 50, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 80}, "content_summary": {"text_blocks": 1, "thinking_blocks": 0, "tool_use_blocks": 2}, "duration_ms": 1200}},
                {"ts": "2026-06-20T09:36:35Z", "epoch_ms": 4, "session_id": sid, "seq": 4, "event": "trace_session_end", "data": {"session_id": sid, "total_requests": 1}},
            ])
            session = parse_trace_session(tmp, sid)
            self.assertIsInstance(session, TraceSession)
            self.assertEqual(session.session_id, sid)
            self.assertEqual(len(session.requests), 1)
            self.assertEqual(session.requests[0].request_id, "req_1")
            self.assertEqual(session.requests[0].agent, "lead")
            self.assertEqual(session.requests[0].response.usage["input_tokens"], 100)
            self.assertEqual(session.requests[0].response.tool_use_blocks, 2)
            self.assertEqual(session.requests[0].response.duration_ms, 1200)

    def test_parse_ignores_other_sessions_in_same_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            date_dir = tmp / "20260620"
            sid_a = "202606201736-b8e7"
            sid_b = "202606201800-aaaa"
            events = []
            for sid in (sid_a, sid_b):
                events.append({"ts": "t", "epoch_ms": 1, "session_id": sid, "seq": 1, "event": "trace_session_start", "data": {"session_id": sid, "model": "m"}})
                events.append({"ts": "t", "epoch_ms": 2, "session_id": sid, "seq": 2, "event": "trace_request", "agent": "lead", "data": {"request_id": f"req_{sid}", "model": "m", "system_prompt": "", "tools": [], "messages": [], "metadata": {"tool_count": 0, "message_count": 0}}})
                events.append({"ts": "t", "epoch_ms": 3, "session_id": sid, "seq": 3, "event": "trace_response", "agent": "lead", "data": {"request_id": f"req_{sid}", "stop_reason": "end_turn", "usage": {"input_tokens": 10, "output_tokens": 5, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}, "content_summary": {"text_blocks": 1, "thinking_blocks": 0, "tool_use_blocks": 0}, "duration_ms": 100}})
            self._write_trace(date_dir, sid_a, events)
            session = parse_trace_session(tmp, sid_a)
            self.assertEqual(len(session.requests), 1)
            self.assertEqual(session.requests[0].request_id, "req_202606201736-b8e7")


class TestAggregateMetrics(unittest.TestCase):
    def test_aggregate_sums_tokens_duration_and_tool_calls(self):
        sid = "202606201736-b8e7"
        session = TraceSession(session_id=sid, model="m")
        session.requests = [
            TraceRequest(
                request_id="r1", agent="lead", model="m", system_prompt="", tools=[], messages=[], metadata={},
                response=TraceResponse(
                    request_id="r1", stop_reason="tool_use",
                    usage={"input_tokens": 100, "output_tokens": 50, "cache_creation_input_tokens": 20, "cache_read_input_tokens": 80},
                    content_summary={"text_blocks": 1, "thinking_blocks": 0, "tool_use_blocks": 2},
                    duration_ms=1200,
                ),
            ),
            TraceRequest(
                request_id="r2", agent="writer_agent", model="m", system_prompt="", tools=[], messages=[], metadata={},
                response=TraceResponse(
                    request_id="r2", stop_reason="end_turn",
                    usage={"input_tokens": 200, "output_tokens": 100, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 150},
                    content_summary={"text_blocks": 1, "thinking_blocks": 0, "tool_use_blocks": 0},
                    duration_ms=800,
                ),
            ),
        ]
        metrics = aggregate_metrics(session)
        self.assertEqual(metrics["total_input_tokens"], 300)
        self.assertEqual(metrics["total_output_tokens"], 150)
        self.assertEqual(metrics["total_tokens"], 450)
        self.assertEqual(metrics["total_duration_ms"], 2000)
        self.assertEqual(metrics["tool_call_count"], 2)
        self.assertEqual(metrics["request_count"], 2)
        self.assertAlmostEqual(metrics["cache_hit_rate"], (80 + 150) / (100 + 200), places=4)

    def test_aggregate_handles_missing_responses(self):
        session = TraceSession(session_id="s", model="m")
        session.requests = [TraceRequest(request_id="r1", agent="lead", model="m", system_prompt="", tools=[], messages=[], metadata={})]
        metrics = aggregate_metrics(session)
        self.assertEqual(metrics["total_tokens"], 0)
        self.assertEqual(metrics["tool_call_count"], 0)
        self.assertEqual(metrics["request_count"], 1)

    def test_aggregate_counts_tool_errors(self):
        session = TraceSession(session_id="s", model="m")
        session.requests = [
            TraceRequest(
                request_id="r1", agent="lead", model="m", system_prompt="", tools=[], messages=[], metadata={},
                response=TraceResponse(request_id="r1", stop_reason="tool_use", usage={"input_tokens": 10, "output_tokens": 5, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}, content_summary={"text_blocks": 0, "thinking_blocks": 0, "tool_use_blocks": 1}, duration_ms=100),
            ),
            TraceRequest(
                request_id="r2", agent="lead", model="m", system_prompt="", tools=[], messages=[], metadata={},
                response=TraceResponse(request_id="r2", stop_reason="tool_use", usage={"input_tokens": 10, "output_tokens": 5, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}, content_summary={"text_blocks": 0, "thinking_blocks": 0, "tool_use_blocks": 1}, duration_ms=100),
            ),
        ]
        metrics = aggregate_metrics(session)
        # 2 次工具调用，0 次 error（无 error 标记字段时为 0）
        self.assertEqual(metrics["tool_call_count"], 2)
        self.assertEqual(metrics["tool_error_count"], 0)


class TestForJudgeSummary(unittest.TestCase):
    def test_summary_includes_tool_calls_and_skips_long_system_prompt(self):
        sid = "202606201736-b8e7"
        long_prompt = "x" * 5000
        session = TraceSession(session_id=sid, model="m")
        session.requests = [
            TraceRequest(
                request_id="r1", agent="lead", model="m",
                system_prompt=long_prompt,
                tools=[{"name": "send_message"}, {"name": "peek_inbox"}],
                messages=[{"role": "user", "content": "写第11章"}, {"role": "assistant", "content": [{"type": "tool_use", "name": "send_message", "input": {"to": "writer_agent", "content": "开始写"}}]}],
                metadata={"tool_count": 2, "message_count": 2},
                response=TraceResponse(request_id="r1", stop_reason="tool_use", usage={"input_tokens": 100, "output_tokens": 50, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}, content_summary={"text_blocks": 0, "thinking_blocks": 0, "tool_use_blocks": 1}, duration_ms=1200),
            ),
        ]
        summary = render_for_judge(session)
        # 系统提示过长应被截断
        self.assertIn("[system_prompt truncated", summary)
        self.assertNotIn("x" * 1000, summary)
        # 工具调用应保留
        self.assertIn("send_message", summary)
        self.assertIn("writer_agent", summary)
        # 指标应保留
        self.assertIn("input_tokens=100", summary)
        self.assertIn("duration_ms=1200", summary)

    def test_summary_lists_each_request_with_agent(self):
        session = TraceSession(session_id="s", model="m")
        session.requests = [
            TraceRequest(request_id="r1", agent="lead", model="m", system_prompt="", tools=[], messages=[], metadata={},
                         response=TraceResponse(request_id="r1", stop_reason="end_turn", usage={"input_tokens": 10, "output_tokens": 5, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}, content_summary={"text_blocks": 1, "thinking_blocks": 0, "tool_use_blocks": 0}, duration_ms=100)),
            TraceRequest(request_id="r2", agent="writer_agent", model="m", system_prompt="", tools=[], messages=[], metadata={},
                         response=TraceResponse(request_id="r2", stop_reason="end_turn", usage={"input_tokens": 20, "output_tokens": 8, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}, content_summary={"text_blocks": 1, "thinking_blocks": 0, "tool_use_blocks": 0}, duration_ms=200)),
        ]
        summary = render_for_judge(session)
        self.assertIn("[lead]", summary)
        self.assertIn("[writer_agent]", summary)


if __name__ == "__main__":
    unittest.main()
