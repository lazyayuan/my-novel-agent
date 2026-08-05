"""trace_logging.py 单元测试"""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from my_novel_agent.trace_logging import TraceLogger


class TestTraceLoggerInit(unittest.TestCase):
    """TraceLogger 初始化测试"""

    def test_disabled_by_default(self):
        """默认禁用"""
        with tempfile.TemporaryDirectory() as tmpdir:
            with patch.dict(os.environ, {}, clear=False):
                os.environ.pop("NOVEL_AGENT_TRACE", None)
                logger = TraceLogger(log_dir=tmpdir)
                self.assertFalse(logger.enabled)

    def test_enabled_via_parameter(self):
        """通过参数启用"""
        with tempfile.TemporaryDirectory() as tmpdir:
            logger = TraceLogger(enabled=True, log_dir=tmpdir)
            self.assertTrue(logger.enabled)

    def test_enabled_via_env_var(self):
        """通过环境变量启用"""
        with tempfile.TemporaryDirectory() as tmpdir:
            with patch.dict(os.environ, {"NOVEL_AGENT_TRACE": "1"}):
                logger = TraceLogger(log_dir=tmpdir)
                self.assertTrue(logger.enabled)

    def test_log_dir_created(self):
        """启用时创建日志目录"""
        with tempfile.TemporaryDirectory() as tmpdir:
            log_dir = os.path.join(tmpdir, "traces")
            logger = TraceLogger(enabled=True, log_dir=log_dir)
            self.assertTrue(os.path.exists(log_dir))


class TestTraceLoggerRequestResponse(unittest.TestCase):
    """请求/响应日志测试"""

    def _create_logger(self, tmpdir):
        """创建启用的 logger"""
        logger = TraceLogger(enabled=True, log_dir=tmpdir)
        logger.start_session("test-session", "test-model")
        return logger

    def _read_events(self, tmpdir):
        """读取所有事件"""
        events = []
        for path in Path(tmpdir).rglob("*.jsonl"):
            with open(path, "r", encoding="utf-8") as f:
                for line in f:
                    if line.strip():
                        events.append(json.loads(line))
        return events

    def test_log_request(self):
        """记录 API 请求"""
        with tempfile.TemporaryDirectory() as tmpdir:
            logger = self._create_logger(tmpdir)

            logger.log_request(
                agent="lead",
                request_id="req_001",
                payload={
                    "system_prompt": "你是 lead agent",
                    "tools": [{"name": "read_file"}],
                    "messages": [{"role": "user", "content": "你好"}],
                    "metadata": {
                        "system_prompt_len": 10,
                        "tool_count": 1,
                        "message_count": 1,
                    },
                },
            )

            logger.end_session(1)

            events = self._read_events(tmpdir)
            request_events = [e for e in events if e["event"] == "trace_request"]
            self.assertEqual(len(request_events), 1)

            event = request_events[0]
            self.assertEqual(event["agent"], "lead")
            self.assertEqual(event["data"]["request_id"], "req_001")
            self.assertEqual(event["data"]["system_prompt"], "你是 lead agent")
            self.assertEqual(len(event["data"]["tools"]), 1)
            self.assertEqual(len(event["data"]["messages"]), 1)

    def test_log_response(self):
        """记录 API 响应"""
        with tempfile.TemporaryDirectory() as tmpdir:
            logger = self._create_logger(tmpdir)

            logger.log_response(
                agent="lead",
                request_id="req_001",
                response={
                    "stop_reason": "tool_use",
                    "usage": {
                        "input_tokens": 45000,
                        "output_tokens": 1200,
                        "cache_creation_input_tokens": 10000,
                        "cache_read_input_tokens": 35000,
                    },
                    "content_summary": {
                        "text_blocks": 2,
                        "thinking_blocks": 1,
                        "tool_use_blocks": 3,
                    },
                    "duration_ms": 2333,
                },
            )

            logger.end_session(1)

            events = self._read_events(tmpdir)
            response_events = [e for e in events if e["event"] == "trace_response"]
            self.assertEqual(len(response_events), 1)

            event = response_events[0]
            self.assertEqual(event["agent"], "lead")
            self.assertEqual(event["data"]["request_id"], "req_001")
            self.assertEqual(event["data"]["usage"]["cache_read_input_tokens"], 35000)

    def test_request_response_pair(self):
        """请求和响应通过 request_id 关联"""
        with tempfile.TemporaryDirectory() as tmpdir:
            logger = self._create_logger(tmpdir)

            logger.log_request(
                agent="lead",
                request_id="req_002",
                payload={"system_prompt": "test", "tools": [], "messages": [], "metadata": {}},
            )
            logger.log_response(
                agent="lead",
                request_id="req_002",
                response={"stop_reason": "end_turn", "usage": {}, "content_summary": {}, "duration_ms": 100},
            )

            logger.end_session(2)

            events = self._read_events(tmpdir)
            request_ids = [e["data"]["request_id"] for e in events if "request_id" in e.get("data", {})]
            self.assertEqual(len(request_ids), 2)
            self.assertEqual(request_ids[0], request_ids[1])

    def test_disabled_no_write(self):
        """禁用时不写入文件"""
        with tempfile.TemporaryDirectory() as tmpdir:
            logger = TraceLogger(enabled=False, log_dir=tmpdir)
            logger.log_request(agent="lead", request_id="req_003", payload={})

            events = self._read_events(tmpdir)
            self.assertEqual(len(events), 0)


class TestTraceLoggerCompaction(unittest.TestCase):
    """上下文压缩事件测试"""

    def test_log_context_compaction(self):
        """记录上下文压缩事件"""
        with tempfile.TemporaryDirectory() as tmpdir:
            logger = TraceLogger(enabled=True, log_dir=tmpdir)
            logger.start_session("test-session", "test-model")

            logger.log_context_compaction(
                agent="lead",
                before_tokens=480000,
                after_tokens=120000,
                tier=3,
                summary="压缩了 360k tokens 的历史消息",
            )

            logger.end_session(0)

            # 读取事件
            events = []
            for path in Path(tmpdir).rglob("*.jsonl"):
                with open(path, "r", encoding="utf-8") as f:
                    for line in f:
                        if line.strip():
                            events.append(json.loads(line))

            compaction_events = [e for e in events if e["event"] == "trace_context_compaction"]
            self.assertEqual(len(compaction_events), 1)

            event = compaction_events[0]
            self.assertEqual(event["agent"], "lead")
            self.assertEqual(event["data"]["before_tokens"], 480000)
            self.assertEqual(event["data"]["after_tokens"], 120000)
            self.assertEqual(event["data"]["tier"], 3)


if __name__ == "__main__":
    unittest.main()
