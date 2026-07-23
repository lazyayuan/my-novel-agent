# tests/test_eval_trace.py
import json
import tempfile
import unittest
from pathlib import Path

from my_novel_agent.eval.trace import parse_trace_session, TraceSession, TraceRequest, TraceResponse, aggregate_metrics, render_for_judge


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
        self.assertEqual(metrics["session"]["total_input_tokens"], 300)
        self.assertEqual(metrics["session"]["total_output_tokens"], 150)
        self.assertEqual(metrics["session"]["total_duration_s"], 2.0)
        self.assertEqual(metrics["session"]["tool_call_count"], 2)
        self.assertEqual(metrics["session"]["request_count"], 2)
        self.assertAlmostEqual(metrics["session"]["cache_hit_rate"], (80 + 150) / (100 + 200 + 80 + 150), places=4)

    def test_aggregate_handles_missing_responses(self):
        session = TraceSession(session_id="s", model="m")
        session.requests = [TraceRequest(request_id="r1", agent="lead", model="m", system_prompt="", tools=[], messages=[], metadata={})]
        metrics = aggregate_metrics(session)
        self.assertEqual(metrics["session"]["tool_call_count"], 0)
        self.assertEqual(metrics["session"]["request_count"], 1)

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
        self.assertEqual(metrics["session"]["tool_call_count"], 2)
        self.assertEqual(metrics["session"]["tool_error_count"], 0)

    def _req_with_messages(self, rid, agent, inp, out, dur, tool_uses, messages, cache_read=0):
        return TraceRequest(
            request_id=rid, agent=agent, model="m", system_prompt="", tools=[], messages=messages, metadata={},
            response=TraceResponse(
                request_id=rid, stop_reason="tool_use",
                usage={"input_tokens": inp, "output_tokens": out, "cache_creation_input_tokens": 0, "cache_read_input_tokens": cache_read},
                content_summary={"text_blocks": 0, "thinking_blocks": 0, "tool_use_blocks": tool_uses},
                duration_ms=dur,
            ),
        )

    def test_aggregate_returns_session_and_by_agent_layers(self):
        session = TraceSession(session_id="s", model="m")
        session.requests = [
            self._req_with_messages("r1", "lead", 100, 50, 1000, 1, [
                {"role": "assistant", "content": [{"type": "tool_use", "id": "t1", "name": "send_message", "input": {"to": "graph_agent", "blocking": True}}]},
            ], cache_read=80),
            self._req_with_messages("r2", "graph_agent", 200, 100, 800, 2, [
                {"role": "assistant", "content": [{"type": "tool_use", "id": "t2", "name": "dryrun_graph_actions", "input": {"actions": []}}]},
            ], cache_read=150),
        ]
        m = aggregate_metrics(session)
        self.assertIn("session", m)
        self.assertIn("by_agent", m)
        self.assertEqual(m["session"]["request_count"], 2)
        self.assertEqual(m["session"]["tool_call_count"], 3)
        self.assertAlmostEqual(m["session"]["cache_hit_rate"], (80+150)/(100+200+80+150), places=4)
        self.assertEqual(m["session"]["graph_query_count"], 1)
        self.assertEqual(m["session"]["graph_dryrun_count"], 1)
        self.assertIn("lead", m["by_agent"])
        self.assertIn("graph_agent", m["by_agent"])
        self.assertEqual(m["by_agent"]["lead"]["graph_query_count"], 1)
        self.assertEqual(m["by_agent"]["lead"]["graph_dryrun_count"], 0)
        self.assertEqual(m["by_agent"]["graph_agent"]["graph_query_count"], 0)
        self.assertEqual(m["by_agent"]["graph_agent"]["graph_dryrun_count"], 1)
        self.assertEqual(m["by_agent"]["lead"]["total_output_tokens"], 50)
        self.assertEqual(m["by_agent"]["graph_agent"]["total_output_tokens"], 100)

    def test_aggregate_counts_real_tool_errors_and_rate(self):
        session = TraceSession(session_id="s", model="m")
        session.requests = [
            self._req_with_messages("r1", "lead", 10, 5, 100, 2, [
                {"role": "user", "content": [{"type": "tool_result", "is_error": True, "content": "boom"}]},
                {"role": "user", "content": [{"type": "tool_result", "is_error": False, "content": "ok"}]},
            ]),
        ]
        m = aggregate_metrics(session)
        self.assertEqual(m["session"]["tool_error_count"], 1)
        self.assertEqual(m["session"]["tool_call_count"], 2)
        self.assertAlmostEqual(m["session"]["tool_error_rate"], 0.5, places=4)
        self.assertEqual(m["by_agent"]["lead"]["tool_error_count"], 1)

    def test_aggregate_error_via_error_prefix_string(self):
        session = TraceSession(session_id="s", model="m")
        session.requests = [
            self._req_with_messages("r1", "lead", 10, 5, 100, 1, [
                {"role": "user", "content": [{"type": "tool_result", "content": "Error: NEO4J_PASSWORD required"}]},
            ]),
        ]
        m = aggregate_metrics(session)
        self.assertEqual(m["session"]["tool_error_count"], 1)


class TestForJudgeSummary(unittest.TestCase):
    def test_no_system_prompt_or_tools_in_output(self):
        """system_prompt 和 tools available 完全不在输出中出现。"""
        session = TraceSession(session_id="s", model="m")
        session.requests = [
            TraceRequest(
                request_id="r1", agent="lead", model="m",
                system_prompt="x" * 5000,
                tools=[{"name": "send_message"}, {"name": "bash"}],
                messages=[{"role": "user", "content": "写第11章"}, {"role": "assistant", "content": [{"type": "thinking", "text": "内部推理"}, {"type": "text", "text": "我来调度"}, {"type": "tool_use", "name": "send_message", "input": {"to": "writer_agent", "content": "开始写"}}]}],
                metadata={},
                response=TraceResponse(request_id="r1", stop_reason="tool_use", usage={"input_tokens": 100, "output_tokens": 50, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}, content_summary={"text_blocks": 0, "thinking_blocks": 0, "tool_use_blocks": 1}, duration_ms=1200),
            ),
        ]
        summary = render_for_judge(session)
        self.assertNotIn("system_prompt", summary)
        self.assertNotIn("[tools available]", summary)
        # send_message 工具调用应保留（通过 tool_call 行）
        self.assertIn("send_message", summary)
        self.assertIn("writer_agent", summary)
        # thinking 不出现，text 出现
        self.assertNotIn("内部推理", summary)
        self.assertIn("我来调度", summary)
        # 新 response 行格式
        self.assertIn("duration=1200ms", summary)
        self.assertNotIn("input_tokens", summary)
        self.assertNotIn("cache_read", summary)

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

    def test_overview_lists_agent_stats(self):
        session = TraceSession(session_id="s", model="m")
        session.requests = [
            TraceRequest(request_id="r1", agent="lead", model="m", system_prompt="", tools=[], messages=[
                {"role": "assistant", "content": [{"type": "tool_use", "name": "send_message", "input": {"to": "plan_agent", "content": "写章纲"}}]}
            ], metadata={}, response=TraceResponse(request_id="r1", stop_reason="tool_use", usage={}, content_summary={"tool_use_blocks": 1}, duration_ms=100)),
            TraceRequest(request_id="r2", agent="plan_agent", model="m", system_prompt="", tools=[], messages=[
                {"role": "user", "content": "写章纲"},
                {"role": "assistant", "content": [{"type": "tool_use", "name": "read_file", "input": {"path": "a.md"}}, {"type": "tool_use", "name": "write_file", "input": {"path": "b.md"}}]}
            ], metadata={}, response=TraceResponse(request_id="r2", stop_reason="tool_use", usage={}, content_summary={"tool_use_blocks": 2}, duration_ms=200)),
            TraceRequest(request_id="r3", agent="lead", model="m", system_prompt="", tools=[], messages=[
                {"role": "assistant", "content": [{"type": "tool_use", "name": "send_message", "input": {"to": "graph_agent", "content": "查图"}}]},
                {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "x", "is_error": True, "content": "Error: something"}]}
            ], metadata={}, response=TraceResponse(request_id="r3", stop_reason="tool_use", usage={}, content_summary={"tool_use_blocks": 1}, duration_ms=300)),
            TraceRequest(request_id="r4", agent="graph_agent", model="m", system_prompt="", tools=[], messages=[
                {"role": "user", "content": "查图"},
                {"role": "assistant", "content": [{"type": "tool_use", "name": "graph_read_cypher", "input": {"cypher": "MATCH"}}]}
            ], metadata={}, response=TraceResponse(request_id="r4", stop_reason="tool_use", usage={}, content_summary={"tool_use_blocks": 1}, duration_ms=400)),
        ]
        summary = render_for_judge(session)
        self.assertIn("- lead: 2 requests, 2 tool_calls, 1 errors", summary)
        self.assertIn("- plan_agent: 1 requests, 2 tool_calls, 0 errors", summary)
        self.assertIn("- graph_agent: 1 requests, 1 tool_calls, 0 errors", summary)
        self.assertIn("- session totals: 4 requests, 5 tool_calls, 1 errors", summary)

    def test_delta_only_prints_new_messages(self):
        """同 agent 两轮，第二轮只打印新增消息，不含第一轮历史。"""
        session = TraceSession(session_id="s", model="m")
        session.requests = [
            TraceRequest(request_id="r1", agent="lead", model="m", system_prompt="", tools=[], messages=[
                {"role": "user", "content": "任务A"},
                {"role": "assistant", "content": [{"type": "tool_use", "name": "read_file", "input": {"path": "a.md"}}]},
                {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": "文件A内容"}]}
            ], metadata={}, response=TraceResponse(request_id="r1", stop_reason="tool_use", usage={}, content_summary={"tool_use_blocks": 1}, duration_ms=100)),
            TraceRequest(request_id="r2", agent="lead", model="m", system_prompt="", tools=[], messages=[
                {"role": "user", "content": "任务A"},
                {"role": "assistant", "content": [{"type": "tool_use", "name": "read_file", "input": {"path": "a.md"}}]},
                {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": "文件A内容"}]},
                {"role": "assistant", "content": [{"type": "text", "text": "已读完，接下来写 b"}, {"type": "tool_use", "name": "write_file", "input": {"path": "b.md"}}]},
                {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t2", "content": "OK"}]}
            ], metadata={}, response=TraceResponse(request_id="r2", stop_reason="tool_use", usage={}, content_summary={"tool_use_blocks": 1}, duration_ms=200)),
        ]
        summary = render_for_judge(session)
        # Request 2 部分
        r2_start = summary.index("## Request 2")
        r2_section = summary[r2_start:]
        # R2 应包含新增的 write_file，不包含旧的 read_file(a.md)
        self.assertIn("write_file", r2_section)
        self.assertIn("已读完，接下来写 b", r2_section)
        # R2 不应重复旧的 tool_call
        self.assertNotIn('read_file(path="a.md")', r2_section)

    def test_cursor_isolated_per_agent(self):
        """不同 agent 的游标各自隔离。"""
        session = TraceSession(session_id="s", model="m")
        session.requests = [
            TraceRequest(request_id="r1", agent="lead", model="m", system_prompt="", tools=[], messages=[
                {"role": "user", "content": "lead任务"},
                {"role": "assistant", "content": [{"type": "tool_use", "name": "send_message", "input": {"to": "plan_agent", "content": "写章纲"}}]},
                {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": "OK"}]}
            ], metadata={}, response=TraceResponse(request_id="r1", stop_reason="tool_use", usage={}, content_summary={"tool_use_blocks": 1}, duration_ms=100)),
            TraceRequest(request_id="r2", agent="plan_agent", model="m", system_prompt="", tools=[], messages=[
                {"role": "user", "content": "写章纲"},
                {"role": "assistant", "content": [{"type": "tool_use", "name": "read_file", "input": {"path": "outlines/global.md"}}]}
            ], metadata={}, response=TraceResponse(request_id="r2", stop_reason="tool_use", usage={}, content_summary={"tool_use_blocks": 1}, duration_ms=200)),
            TraceRequest(request_id="r3", agent="lead", model="m", system_prompt="", tools=[], messages=[
                {"role": "user", "content": "lead任务"},
                {"role": "assistant", "content": [{"type": "tool_use", "name": "send_message", "input": {"to": "plan_agent", "content": "写章纲"}}]},
                {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": "OK"}]},
                {"role": "assistant", "content": [{"type": "text", "text": "章纲委派完成"}]}
            ], metadata={}, response=TraceResponse(request_id="r3", stop_reason="end_turn", usage={}, content_summary={"tool_use_blocks": 0}, duration_ms=300)),
        ]
        summary = render_for_judge(session)
        r2_section = summary[summary.index("## Request 2"):summary.index("## Request 3")]
        # plan_agent 首轮应打印全部 messages（2条）
        self.assertIn("写章纲", r2_section)
        self.assertIn('read_file(path="outlines/global.md")', r2_section)
        r3_section = summary[summary.index("## Request 3"):]
        # lead 第二轮只打印新增的 1 条 assistant text
        self.assertIn("章纲委派完成", r3_section)
        self.assertNotIn("send_message", r3_section)  # 旧调用不重复

    def test_assistant_text_preserved_thinking_skipped(self):
        session = TraceSession(session_id="s", model="m")
        session.requests = [
            TraceRequest(request_id="r1", agent="lead", model="m", system_prompt="", tools=[], messages=[
                {"role": "user", "content": "任务"},
                {"role": "assistant", "content": [
                    {"type": "thinking", "text": "这是内部推理，很长很长"},
                    {"type": "text", "text": "我决定委派给 plan_agent"},
                    {"type": "tool_use", "name": "send_message", "input": {"to": "plan_agent", "content": "写章纲"}}
                ]}
            ], metadata={}, response=TraceResponse(request_id="r1", stop_reason="tool_use", usage={}, content_summary={"tool_use_blocks": 1}, duration_ms=100)),
        ]
        summary = render_for_judge(session)
        self.assertNotIn("内部推理", summary)
        self.assertIn("我决定委派给 plan_agent", summary)

    def test_tool_result_error_detailed_success_brief(self):
        session = TraceSession(session_id="s", model="m")
        long_error = "Error: " + "x" * 500
        long_success = "y" * 300
        session.requests = [
            TraceRequest(request_id="r1", agent="lead", model="m", system_prompt="", tools=[], messages=[
                {"role": "user", "content": "任务"},
                {"role": "assistant", "content": [
                    {"type": "tool_use", "name": "bash", "input": {"command": "ls"}},
                    {"type": "tool_use", "name": "read_file", "input": {"path": "a.md"}}
                ]},
                {"role": "user", "content": [
                    {"type": "tool_result", "tool_use_id": "t1", "is_error": True, "content": long_error},
                    {"type": "tool_result", "tool_use_id": "t2", "content": long_success}
                ]}
            ], metadata={}, response=TraceResponse(request_id="r1", stop_reason="tool_use", usage={}, content_summary={"tool_use_blocks": 2}, duration_ms=100)),
        ]
        summary = render_for_judge(session)
        # tool_result 现在被跳过，不再输出
        self.assertNotIn("[tool_result ERROR]", summary)
        self.assertNotIn("[tool_result]", summary)
        # 只输出 tool_use 和 response
        self.assertIn("[tool_call] bash(command=\"ls\")", summary)
        self.assertIn("[tool_call] read_file(path=\"a.md\")", summary)

    def test_tool_input_summarized_by_type(self):
        long_context = "背景：" + "A" * 400
        session = TraceSession(session_id="s", model="m")
        session.requests = [
            TraceRequest(request_id="r1", agent="lead", model="m", system_prompt="", tools=[], messages=[
                {"role": "user", "content": "任务"},
                {"role": "assistant", "content": [
                    {"type": "tool_use", "name": "task_create", "input": {"subject": "CH-011 章纲编写", "chapter_id": "CH-011", "owner": "plan_agent", "context": long_context}},
                    {"type": "tool_use", "name": "read_file", "input": {"path": "planning/outlines/global.md", "limit": 50}}
                ]},
                {"role": "user", "content": [
                    {"type": "tool_result", "tool_use_id": "t1", "content": "Task created"},
                    {"type": "tool_result", "tool_use_id": "t2", "content": "# Global outline..."}
                ]}
            ], metadata={}, response=TraceResponse(request_id="r1", stop_reason="tool_use", usage={}, content_summary={"tool_use_blocks": 2}, duration_ms=100)),
        ]
        summary = render_for_judge(session)
        self.assertIn('task_create(subject="CH-011 章纲编写", chapter_id="CH-011", owner="plan_agent")', summary)
        self.assertNotIn(long_context[:50], summary)  # context 不出现
        self.assertIn('read_file(path="planning/outlines/global.md")', summary)
        self.assertNotIn('"limit"', summary)  # limit 不出现

    def test_compaction_resets_cursor(self):
        """messages 被压缩后游标重置，打印全量。"""
        session = TraceSession(session_id="s", model="m")
        session.requests = [
            TraceRequest(request_id="r1", agent="lead", model="m", system_prompt="", tools=[], messages=[
                {"role": "user", "content": "A"},
                {"role": "assistant", "content": [{"type": "tool_use", "name": "bash", "input": {"command": "ls"}}]},
                {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": "OK"}]},
                {"role": "assistant", "content": [{"type": "tool_use", "name": "bash", "input": {"command": "cat a"}}]},
                {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t2", "content": "file A"}]}
            ], metadata={}, response=TraceResponse(request_id="r1", stop_reason="tool_use", usage={}, content_summary={"tool_use_blocks": 2}, duration_ms=100)),
            # compaction: messages 被压缩为 3 条（少于 cursor=5）
            TraceRequest(request_id="r2", agent="lead", model="m", system_prompt="", tools=[], messages=[
                {"role": "user", "content": "A"},
                {"role": "assistant", "content": [{"type": "text", "text": "已读文件A"}]},
                {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": "OK"}]}
            ], metadata={}, response=TraceResponse(request_id="r2", stop_reason="tool_use", usage={}, content_summary={"tool_use_blocks": 0}, duration_ms=200)),
        ]
        summary = render_for_judge(session)
        r2_section = summary[summary.index("## Request 2"):]
        # compaction 后应打印全量 3 条消息
        self.assertIn("已读文件A", r2_section)
        # 不含旧的 bash 命令
        self.assertNotIn("cat a", r2_section)

    def test_error_content_without_is_error_flag(self):
        """is_error 未设置但内容以 Error: 开头时，仍按错误处理。但 tool_result 现在被跳过。"""
        error_text = "Error: read_file path 'evals/cases/write-ch-013/task.md' is not allowed by prompt rules for this agent role."
        session = TraceSession(session_id="s", model="m")
        session.requests = [
            TraceRequest(request_id="r1", agent="lead", model="m", system_prompt="", tools=[], messages=[
                {"role": "assistant", "content": [{"type": "tool_use", "name": "read_file", "input": {"path": "x.md"}}]},
                {"role": "user", "content": [
                    {"type": "tool_result", "tool_use_id": "t1", "content": error_text}
                ]}
            ], metadata={}, response=TraceResponse(request_id="r1", stop_reason="tool_use", usage={}, content_summary={"tool_use_blocks": 1}, duration_ms=100)),
        ]
        summary = render_for_judge(session)
        # tool_result 现在被跳过，不再输出
        self.assertNotIn("[tool_result ERROR]", summary)
        self.assertNotIn("is not allowed", summary)
        # 只输出 tool_use
        self.assertIn("[tool_call] read_file(path=\"x.md\")", summary)

    def test_response_line_format(self):
        session = TraceSession(session_id="s", model="m")
        session.requests = [
            TraceRequest(request_id="r1", agent="lead", model="m", system_prompt="", tools=[], messages=[],
                         metadata={},
                         response=TraceResponse(request_id="r1", stop_reason="end_turn", usage={"input_tokens": 99, "output_tokens": 42, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 50}, content_summary={"text_blocks": 0, "thinking_blocks": 0, "tool_use_blocks": 0}, duration_ms=500)),
        ]
        summary = render_for_judge(session)
        self.assertIn("stop=end_turn", summary)
        self.assertIn("tool_use=0", summary)
        self.assertIn("duration=500ms", summary)
        self.assertNotIn("input_tokens", summary)
        self.assertNotIn("output_tokens", summary)
        self.assertNotIn("cache_read", summary)


if __name__ == "__main__":
    unittest.main()
