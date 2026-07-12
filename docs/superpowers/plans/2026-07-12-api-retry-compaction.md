# API 调用错误重试与自动压缩 实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在 `stream_messages_create` 中加入分层重试逻辑，当 API 返回 prompt-too-long 错误时自动压缩 messages 并重试，其他错误则退避重试。

**Architecture:** 仅修改 `s_full.py` 的 `stream_messages_create` 函数，新增两个辅助函数（`_is_prompt_too_long` 和 `_force_truncate_messages`）。复用现有的 `rule_compact_messages` 进行 tier1/tier2 压缩，新增强制裁剪作为最终兜底。一处改动保护所有调用点（lead/teammate/subagent）。

**Tech Stack:** Python 3.9+, Anthropic SDK (`anthropic.BadRequestError`), 现有 `context_compaction.rule_compact_messages`

## Global Constraints

- 使用中文 commit message
- 不改动 `context_compaction.py`、`model_runtime.py`、调用方代码
- 复用现有 `rule_compact_messages` 和 `estimate_tokens`，不重复造轮子
- 重试过程必须对用户可见（print 输出）
- 重试耗尽后返回 `None`，不抛异常（保持调用方行为不变）

## 重试循环语义

`_MAX_RETRIES = 3`，循环 `range(_MAX_RETRIES)` = `range(3)`，共 3 次迭代：

- **迭代 0**：初始 API 调用。失败 → 根据错误类型选择压缩（attempt=0 → tier1）或退避。`continue` → 迭代 1。
- **迭代 1**：第 2 次 API 调用。失败 → 压缩（attempt=1 → tier2）或退避。`continue` → 迭代 2。
- **迭代 2**：第 3 次 API 调用。失败 → 压缩（attempt=2 → 强制裁剪）或退避。`continue` → 循环结束。
- 循环结束后 `return None`。

prompt-too-long 路径需要 4 次 API 调用（初始 + tier1 + tier2 + 强制裁剪），但循环只有 3 次迭代。为覆盖完整流程，使用 `range(_MAX_RETRIES + 1)` = `range(4)` = 4 次迭代：

| 迭代 | 用途 | 压缩策略 |
|------|------|----------|
| 0 | 初始调用 | - |
| 1 | tier1 重试 | attempt=0 → tier1 |
| 2 | tier2 重试 | attempt=1 → tier2 |
| 3 | 强制裁剪重试 | attempt=2 → force_truncate |

---

### Task 1: 新增测试文件 `tests/test_stream_retry.py`

**Files:**
- Create: `tests/test_stream_retry.py`

**Interfaces:**
- Consumes: `s_full.stream_messages_create` (现有签名不变), `s_full._is_prompt_too_long`, `s_full._force_truncate_messages`
- Produces: 测试用例覆盖 spec 中定义的 6 个场景

- [ ] **Step 1: 创建完整测试文件**

```python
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
        from s_full import _is_prompt_too_long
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
        from s_full import _force_truncate_messages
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
        from s_full import estimate_tokens
        total = estimate_tokens(result)
        self.assertLessEqual(total, 500)


class StreamRetryTests(unittest.TestCase):
    """测试 stream_messages_create 的重试行为（仅测试非流式路径 print_stream=False）。"""

    @patch("s_full.rule_compact_messages")
    @patch("s_full.client")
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

        from s_full import stream_messages_create
        result = stream_messages_create(
            model="test", system="sys",
            messages=[{"role": "user", "content": "x" * 10000}],
            tools=[], max_tokens=100, print_stream=False,
        )
        self.assertIsNotNone(result)
        mock_compact.assert_called_once()
        self.assertEqual(mock_compact.call_args[1]["tier"], 1)

    @patch("s_full.rule_compact_messages")
    @patch("s_full.client")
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

        from s_full import stream_messages_create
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

    @patch("s_full.rule_compact_messages")
    @patch("s_full.client")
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

        from s_full import stream_messages_create
        result = stream_messages_create(
            model="test", system="sys",
            messages=[{"role": "user", "content": "x" * 10000}],
            tools=[], max_tokens=100, print_stream=False,
        )
        self.assertIsNone(result)
        # rule_compact_messages 被调用 2 次（iter 0 tier1 一次 + iter 1 tier2 一次）；iter 2 走 force_truncate 不调 rule_compact_messages
        self.assertEqual(mock_compact.call_count, 2)

    @patch("s_full.time.sleep")
    @patch("s_full.client")
    def test_generic_error_backoff_retry(self, mock_client, mock_sleep):
        """非 400 错误 → 退避重试，不触发压缩。"""
        success_resp = _Response()
        mock_client.messages.create.side_effect = [
            Exception("rate limit exceeded"),  # 迭代 0
            Exception("rate limit exceeded"),  # 迭代 1
            Exception("rate limit exceeded"),  # 迭代 2
            success_resp,                       # 迭代 3
        ]

        from s_full import stream_messages_create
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

    @patch("s_full.time.sleep")
    @patch("s_full.client")
    def test_generic_error_all_retries_fail(self, mock_client, mock_sleep):
        """所有通用错误重试均失败 → return None。"""
        mock_client.messages.create.side_effect = [
            Exception("server error"),  # 迭代 0
            Exception("server error"),  # 迭代 1
            Exception("server error"),  # 迭代 2
            Exception("server error"),  # 迭代 3
        ]

        from s_full import stream_messages_create
        result = stream_messages_create(
            model="test", system="sys",
            messages=[{"role": "user", "content": "hello"}],
            tools=[], max_tokens=100, print_stream=False,
        )
        self.assertIsNone(result)
        self.assertEqual(mock_sleep.call_count, 3)
```

- [ ] **Step 2: 运行测试验证全部失败（ImportError）**

Run: `python -m unittest tests.test_stream_retry -v`
Expected: FAIL — `ImportError: cannot import name '_is_prompt_too_long' from 's_full'`

---

### Task 2: 在 s_full.py 中实现重试逻辑

**Files:**
- Modify: `s_full.py:22` — 新增 `BadRequestError` import
- Modify: `s_full.py:417-470` — 重写 `stream_messages_create` + 新增辅助函数

**Interfaces:**
- Consumes: `anthropic.BadRequestError`, `context_compaction.rule_compact_messages` (已在 line 32 import), `estimate_tokens` (line 1998, 模块内已有)
- Produces: `_is_prompt_too_long(error) -> bool`, `_force_truncate_messages(messages, target_tokens) -> list`, `_apply_compaction(messages, attempt) -> list | None`

- [ ] **Step 1: 新增 BadRequestError import**

将 `s_full.py` 第 22 行：
```python
from anthropic import Anthropic
```
改为：
```python
from anthropic import Anthropic, BadRequestError
```

- [ ] **Step 2: 新增模块级常量和辅助函数**

在 `stream_messages_create` 函数之前（~第 416 行前）插入：

```python
# --- stream_messages_create 重试配置 ---
_FORCE_TRUNCATE_TARGET = 10000   # 强制裁剪目标 input tokens
_RETRY_BACKOFF_BASE = 1          # 通用错误退避基数（秒）
_MAX_RETRIES = 3                 # 最大重试次数

_PROMPT_TOO_LONG_KEYWORDS = [
    "prompt is too long",
    "prompt too long",
    "too many tokens",
    "context length",
    "maximum context length",
]


def _is_prompt_too_long(error: BadRequestError) -> bool:
    """检测 BadRequestError 是否为 prompt-too-long 类型（兼容多种模型/代理措辞）。"""
    msg = str(error).lower()
    return any(kw in msg for kw in _PROMPT_TOO_LONG_KEYWORDS)


def _force_truncate_messages(messages: list, target_tokens: int) -> list:
    """强行裁剪 messages 到 target_tokens 左右。保留最后 4 条 + 裁剪占位符。"""
    PROTECTED_TAIL = 4
    if not messages or estimate_tokens(messages) <= target_tokens:
        return list(messages)
    if len(messages) <= PROTECTED_TAIL:
        return list(messages[-PROTECTED_TAIL:])
    tail = list(messages[-PROTECTED_TAIL:])
    head = list(messages[:-PROTECTED_TAIL])
    while head and estimate_tokens(head + tail) > target_tokens:
        head.pop(0)
    placeholder = {"role": "user", "content": "[上下文已裁剪：早期对话记录已移除]"}
    return [placeholder] + head + tail


def _apply_compaction(messages: list, attempt: int) -> list | None:
    """根据 attempt 序号选择压缩策略，返回压缩后的 messages。全部失败返回 None。

    attempt 与策略的对应关系（无 fallthrough）：
    - 0: tier1 rule_compact_messages
    - 1: tier2 rule_compact_messages
    - 2: 强制裁剪到 _FORCE_TRUNCATE_TARGET tokens
    """
    before_tokens = estimate_tokens(messages)
    if attempt == 0:
        print(f"[stream] prompt too long (~{before_tokens} tokens), 尝试 tier1 压缩后重试...")
        result = rule_compact_messages(messages, tier=1)
        if result.changed:
            after_tokens = estimate_tokens(result.messages)
            pct = max(0, 100 - int(after_tokens / max(1, before_tokens) * 100))
            print(f"[stream] tier1 压缩完成: {before_tokens} → {after_tokens} tokens (节省 {pct}%)")
            return result.messages
        # tier1 无效果，直接尝试 tier2
        print(f"[stream] tier1 压缩无效果, 尝试 tier2 压缩...")
        result = rule_compact_messages(messages, tier=2)
        if result.changed:
            after_tokens = estimate_tokens(result.messages)
            pct = max(0, 100 - int(after_tokens / max(1, before_tokens) * 100))
            print(f"[stream] tier2 压缩完成: {before_tokens} → {after_tokens} tokens (节省 {pct}%)")
            return result.messages
        # tier2 也无效果，强制裁剪
        print(f"[stream] 规则压缩无效果, 强制裁剪到 ~{_FORCE_TRUNCATE_TARGET} tokens...")
        truncated = _force_truncate_messages(messages, _FORCE_TRUNCATE_TARGET)
        after_tokens = estimate_tokens(truncated)
        print(f"[stream] 裁剪完成: {before_tokens} → {after_tokens} tokens")
        return truncated
    if attempt == 1:
        print(f"[stream] 尝试 tier2 压缩后重试...")
        result = rule_compact_messages(messages, tier=2)
        if result.changed:
            after_tokens = estimate_tokens(result.messages)
            pct = max(0, 100 - int(after_tokens / max(1, before_tokens) * 100))
            print(f"[stream] tier2 压缩完成: {before_tokens} → {after_tokens} tokens (节省 {pct}%)")
            return result.messages
        print(f"[stream] tier2 压缩无效果, 强制裁剪到 ~{_FORCE_TRUNCATE_TARGET} tokens...")
        truncated = _force_truncate_messages(messages, _FORCE_TRUNCATE_TARGET)
        after_tokens = estimate_tokens(truncated)
        print(f"[stream] 裁剪完成: {before_tokens} → {after_tokens} tokens")
        return truncated
    if attempt == 2:
        print(f"[stream] 强制裁剪到 ~{_FORCE_TRUNCATE_TARGET} tokens...")
        truncated = _force_truncate_messages(messages, _FORCE_TRUNCATE_TARGET)
        after_tokens = estimate_tokens(truncated)
        print(f"[stream] 裁剪完成: {before_tokens} → {after_tokens} tokens")
        return truncated
    return None
```

- [ ] **Step 3: 重写 stream_messages_create**

将 `s_full.py` 第 417-470 行的 `stream_messages_create` 整体替换为：

```python
def stream_messages_create(*, model: str, system: str, messages: list, tools: list, max_tokens: int, print_stream: bool = True, agent: str = ""):
    """调用 Anthropic API，含分层重试：prompt-too-long → 压缩重试，其他错误 → 退避重试。"""
    # --- 非流式路径 ---
    if not print_stream:
        compacted = list(messages)
        for attempt in range(_MAX_RETRIES + 1):
            try:
                return client.messages.create(
                    model=model, system=system, messages=compacted,
                    tools=tools, max_tokens=max_tokens,
                )
            except KeyboardInterrupt:
                return None
            except BadRequestError as e:
                if _is_prompt_too_long(e) and attempt < _MAX_RETRIES:
                    compacted = _apply_compaction(compacted, attempt) or compacted
                    continue
                if attempt < _MAX_RETRIES:
                    wait = _RETRY_BACKOFF_BASE * (attempt + 1)
                    print(f"[stream] API 错误 ({type(e).__name__}), 退避 {wait}s 后重试 ({attempt + 1}/{_MAX_RETRIES})...")
                    time.sleep(wait)
                    continue
                return None
            except Exception as e:
                if attempt < _MAX_RETRIES:
                    wait = _RETRY_BACKOFF_BASE * (attempt + 1)
                    print(f"[stream] API 错误 ({type(e).__name__}), 退避 {wait}s 后重试 ({attempt + 1}/{_MAX_RETRIES})...")
                    time.sleep(wait)
                    continue
                return None
        return None

    # --- 流式路径 ---
    compacted = list(messages)
    for attempt in range(_MAX_RETRIES + 1):
        try:
            with client.messages.stream(
                model=model, system=system, messages=compacted,
                tools=tools, max_tokens=max_tokens,
            ) as stream:
                _in_thinking = False
                _summary_emitted = False
                _thinking_header_printed = False
                for event in stream:
                    if event.type == "content_block_start":
                        if getattr(event.content_block, "type", None) == "thinking":
                            _in_thinking = True
                            _thinking_header_printed = False
                    elif event.type == "content_block_delta":
                        if getattr(event.delta, "type", None) == "thinking_delta":
                            if not _thinking_header_printed:
                                prefix = f"  [{agent}] " if agent else "  "
                                _stream_print(f"{prefix}💭 ")
                                _thinking_header_printed = True
                            _stream_print(event.delta.thinking)
                        elif getattr(event.delta, "type", None) == "text_delta":
                            if _in_thinking:
                                _in_thinking = False
                                if _thinking_header_printed:
                                    _stream_print("\n")
                                    _thinking_header_printed = False
                            if "[思考摘要]" in event.delta.text:
                                _summary_emitted = True
                            _stream_print(event.delta.text)
                    elif event.type == "content_block_stop":
                        if _in_thinking:
                            _in_thinking = False
                            if _thinking_header_printed:
                                _stream_print("\n")
                                _thinking_header_printed = False
            # stream context 正常结束，获取结果
            try:
                response = stream.get_final_message()
                if response.stop_reason != "tool_use":
                    _stream_print("\n")
                return response
            except Exception:
                return None
        except KeyboardInterrupt:
            return None
        except BadRequestError as e:
            if _is_prompt_too_long(e) and attempt < _MAX_RETRIES:
                compacted = _apply_compaction(compacted, attempt) or compacted
                continue
            if attempt < _MAX_RETRIES:
                wait = _RETRY_BACKOFF_BASE * (attempt + 1)
                print(f"[stream] API 错误 ({type(e).__name__}), 退避 {wait}s 后重试 ({attempt + 1}/{_MAX_RETRIES})...")
                time.sleep(wait)
                continue
            return None
        except Exception as e:
            if attempt < _MAX_RETRIES:
                wait = _RETRY_BACKOFF_BASE * (attempt + 1)
                print(f"[stream] API 错误 ({type(e).__name__}), 退避 {wait}s 后重试 ({attempt + 1}/{_MAX_RETRIES})...")
                time.sleep(wait)
                continue
            return None
    return None
```

- [ ] **Step 4: 运行全部新测试**

Run: `python -m unittest tests.test_stream_retry -v`
Expected: 全部 PASS

- [ ] **Step 5: 运行现有相关测试验证无回归**

Run: `python -m unittest tests.test_lead_loop_error_recovery -v`
Run: `python -m unittest tests.test_lead_loop_context_compaction -v`
Run: `python -m unittest tests.test_context_compaction -v`
Expected: 全部 PASS

- [ ] **Step 6: Commit**

```bash
git add s_full.py tests/test_stream_retry.py
git commit -m "feat: stream_messages_create 新增分层重试与自动压缩"
```

---

### Task 3: 端到端验证

**Files:** 无新文件

- [ ] **Step 1: 运行完整测试集确认无回归**

```powershell
python -m unittest tests.test_stream_retry -v
python -m unittest tests.test_lead_loop_error_recovery -v
python -m unittest tests.test_teammate_loop_error_recovery -v
python -m unittest tests.test_context_compaction -v
python -m unittest tests.test_lead_loop_context_compaction -v
```

Expected: 全部 PASS

- [ ] **Step 2: Commit（如有最终调整）**

```bash
git add -A
git commit -m "test: 补充重试逻辑的端到端测试验证"
```
