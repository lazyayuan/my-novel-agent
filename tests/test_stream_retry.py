"""tests/test_stream_retry.py — stream_messages_create 重试与自动压缩测试。"""
import unittest
from unittest.mock import patch, MagicMock


class _TextBlock:
    def __init__(self, text: str):
        self.type = "text"
        self.text = text


class _Response:
    def __init__(self, stop_reason="end_turn", content=None):
        self.stop_reason = stop_reason
        self.content = content or [_TextBlock("ok")]
        self.usage = MagicMock(input_tokens=100, output_tokens=50)


def _make_bad_request_error(msg="prompt is too long"):
    """构造最小的 BadRequestError 实例。"""
    from anthropic import BadRequestError
    mock_response = MagicMock()
    mock_response.status_code = 400
    mock_response.json.return_value = {"error": {"message": msg}}
    return BadRequestError(
        message=msg, response=mock_response,
        body={"error": {"message": msg}},
    )


class PromptTooLongDetectionTests(unittest.TestCase):
    """测试 _is_prompt_too_long 对不同错误消息的兼容性。"""

    def _call(self, message: str) -> bool:
        from my_novel_agent.novel_agent import _is_prompt_too_long
        return _is_prompt_too_long(_make_bad_request_error(message))

    def test_standard_message(self):
        self.assertTrue(self._call("prompt is too long: 200000 tokens > 168000 limit"))

    def test_prompt_too_long_variant(self):
        self.assertTrue(self._call("prompt too long for model"))

    def test_too_many_tokens(self):
        self.assertTrue(self._call("too many tokens in the request"))

    def test_context_length(self):
        self.assertTrue(self._call("context length exceeded maximum"))

    def test_maximum_context_length(self):
        self.assertTrue(self._call("maximum context length is 200000"))

    def test_unrelated_bad_request_is_false(self):
        self.assertFalse(self._call("invalid model parameter"))

    def test_empty_message_is_false(self):
        self.assertFalse(self._call(""))


class ForceTruncateTests(unittest.TestCase):
    """测试 _force_truncate_messages 的裁剪逻辑。"""

    def _call(self, messages: list, target: int = 100) -> list:
        from my_novel_agent.novel_agent import _force_truncate_messages
        return _force_truncate_messages(messages, target_tokens=target)

    def test_short_messages_unchanged(self):
        msgs = [{"role": "user", "content": "hi"}]
        result = self._call(msgs, target=10000)
        self.assertEqual(result, msgs)

    def test_preserves_last_4_messages(self):
        msgs = [{"role": "user", "content": f"msg-{i} " * 50} for i in range(10)]
        result = self._call(msgs, target=50)
        self.assertGreaterEqual(len(result), 4)
        self.assertEqual(result[-4:], msgs[-4:])

    def test_inserts_placeholder_when_trimmed(self):
        msgs = [{"role": "user", "content": f"msg-{i} " * 100} for i in range(20)]
        result = self._call(msgs, target=50)
        self.assertIn("已裁剪", result[0]["content"])

    def test_respects_target_tokens(self):
        msgs = [{"role": "user", "content": "x " * 1000} for _ in range(20)]
        result = self._call(msgs, target=200)
        from my_novel_agent.novel_agent import estimate_tokens
        total = estimate_tokens(result)
        self.assertLessEqual(total, 2500)

    def test_preserves_protected_prefix_before_trim_placeholder(self):
        from my_novel_agent.novel_agent import _force_truncate_messages
        outline = {"role": "user", "content": "outline"}
        msgs = [outline] + [
            {"role": "user", "content": f"msg-{i} " * 100}
            for i in range(20)
        ]

        result = _force_truncate_messages(
            msgs,
            target_tokens=50,
            protected_prefix_messages=1,
        )

        self.assertEqual(outline, result[0])
        self.assertIn("已裁剪", result[1]["content"])


class StreamRetryTests(unittest.TestCase):
    """测试 stream_messages_create 的重试行为（仅测试非流式路径 print_stream=False）。"""

    @patch("my_novel_agent.novel_agent.rule_compact_messages")
    @patch("my_novel_agent.novel_agent.client")
    def test_prompt_too_long_tier1_success(self, mock_client, mock_compact):
        """400(prompt-too-long) → tier1 压缩 → 重试成功。"""
        success_resp = _Response()
        mock_client.messages.create.side_effect = [
            _make_bad_request_error(),  # 迭代 0：初始调用失败
            success_resp,               # 迭代 1：tier1 压缩后重试成功
        ]
        mock_compact.return_value = MagicMock(
            messages=[{"role": "user", "content": "compressed"}],
            changed=True, tier=1, stats={},
        )

        from my_novel_agent.novel_agent import stream_messages_create
        result = stream_messages_create(
            model="test", system="sys",
            messages=[{"role": "user", "content": "x" * 10000}],
            tools=[], max_tokens=100, print_stream=False,
        )
        self.assertIsNotNone(result)
        mock_compact.assert_called_once()
        self.assertEqual(mock_compact.call_args[1]["tier"], 1)

    @patch("my_novel_agent.novel_agent.rule_compact_messages")
    @patch("my_novel_agent.novel_agent.client")
    def test_prompt_too_long_tier1_fail_tier2_success(self, mock_client, mock_compact):
        """400 → tier1 压缩 → 仍失败 → tier2 压缩 → 成功。"""
        success_resp = _Response()
        mock_client.messages.create.side_effect = [
            _make_bad_request_error(),  # 迭代 0：初始调用失败
            _make_bad_request_error(),  # 迭代 1：tier1 压缩后仍失败
            success_resp,               # 迭代 2：tier2 压缩后成功
        ]
        mock_compact.side_effect = [
            MagicMock(messages=[{"role": "user", "content": "t1"}], changed=True, tier=1, stats={}),
            MagicMock(messages=[{"role": "user", "content": "t2"}], changed=True, tier=2, stats={}),
        ]

        from my_novel_agent.novel_agent import stream_messages_create
        result = stream_messages_create(
            model="test", system="sys",
            messages=[{"role": "user", "content": "x" * 10000}],
            tools=[], max_tokens=100, print_stream=False,
        )
        self.assertIsNotNone(result)
        self.assertEqual(mock_compact.call_count, 2)
        # 验证两次调用的 tier 参数
        self.assertEqual(mock_compact.call_args_list[0][1]["tier"], 1)
        self.assertEqual(mock_compact.call_args_list[1][1]["tier"], 2)

    @patch("my_novel_agent.novel_agent.rule_compact_messages")
    @patch("my_novel_agent.novel_agent.client")
    def test_all_retries_fail_returns_none(self, mock_client, mock_compact):
        """所有重试均失败（tier1/tier2/force_truncate 都无法解决）→ return None。"""
        mock_client.messages.create.side_effect = [
            _make_bad_request_error(),  # 迭代 0
            _make_bad_request_error(),  # 迭代 1：tier1 后
            _make_bad_request_error(),  # 迭代 2：tier2 后
            _make_bad_request_error(),  # 迭代 3：force_truncate 后
        ]
        mock_compact.return_value = MagicMock(
            messages=[{"role": "user", "content": "t"}],
            changed=True, tier=2, stats={},
        )

        from my_novel_agent.novel_agent import stream_messages_create
        result = stream_messages_create(
            model="test", system="sys",
            messages=[{"role": "user", "content": "x" * 10000}],
            tools=[], max_tokens=100, print_stream=False,
        )
        self.assertIsNone(result)
        # rule_compact_messages 被调用 2 次（iter 0 tier1 一次 + iter 1 tier2 一次）；iter 2 走 force_truncate 不调 rule_compact_messages
        self.assertEqual(mock_compact.call_count, 2)

    @patch("my_novel_agent.novel_agent.time.sleep")
    @patch("my_novel_agent.novel_agent.client")
    def test_generic_error_backoff_retry(self, mock_client, mock_sleep):
        """非 400 错误 → 退避重试，不触发压缩。"""
        success_resp = _Response()
        mock_client.messages.create.side_effect = [
            Exception("rate limit exceeded"),  # 迭代 0
            Exception("rate limit exceeded"),  # 迭代 1
            Exception("rate limit exceeded"),  # 迭代 2
            success_resp,                       # 迭代 3
        ]

        from my_novel_agent.novel_agent import stream_messages_create
        result = stream_messages_create(
            model="test", system="sys",
            messages=[{"role": "user", "content": "hello"}],
            tools=[], max_tokens=100, print_stream=False,
        )
        self.assertIsNotNone(result)
        # 3 次失败 → 3 次退避等待
        self.assertEqual(mock_sleep.call_count, 3)
        mock_sleep.assert_any_call(1)
        mock_sleep.assert_any_call(2)
        mock_sleep.assert_any_call(3)

    @patch("my_novel_agent.novel_agent.time.sleep")
    @patch("my_novel_agent.novel_agent.client")
    def test_generic_error_all_retries_fail(self, mock_client, mock_sleep):
        """所有通用错误重试均失败 → return None。"""
        mock_client.messages.create.side_effect = [
            Exception("server error"),  # 迭代 0
            Exception("server error"),  # 迭代 1
            Exception("server error"),  # 迭代 2
            Exception("server error"),  # 迭代 3
        ]

        from my_novel_agent.novel_agent import stream_messages_create
        result = stream_messages_create(
            model="test", system="sys",
            messages=[{"role": "user", "content": "hello"}],
            tools=[], max_tokens=100, print_stream=False,
        )
        self.assertIsNone(result)
        self.assertEqual(mock_sleep.call_count, 3)
