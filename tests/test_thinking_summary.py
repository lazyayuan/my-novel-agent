#!/usr/bin/env python3
"""
测试：通过提示词引导模型输出思考摘要（text 类型），替代完整 thinking block 打印。

验证目标：
1. 模型能否在 text 输出中先写一行思考摘要，再执行工具调用
2. 摘要长度是否可控（≤120 字符）
3. thinking block 是否仍然存在（供内部推理），但不再需要打印

用法（需 .env 配置好 API key）：
    python -m unittest tests.test_thinking_summary -v

默认跳过真实 API 调用（交互测试）；设 RUN_LIVE_SMOKE=1 时运行。
"""

import json
import os
import unittest
from pathlib import Path

# 加载 .env
try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
except ImportError:
    pass

RUN_LIVE_SMOKE = os.getenv("RUN_LIVE_SMOKE", "0") == "1"

# ── 提示词模板 ──────────────────────────────────────────────────────────────

SYSTEM_BASELINE = "你是一个写作助手。用户会给你一个任务，请思考后调用合适的工具。"

SYSTEM_WITH_SUMMARY = """\
你是一个写作助手。用户会给你一个任务，请思考后调用合适的工具。

【输出规则 — 必须严格遵守】
每次回复时，你必须先输出一段文字（text），格式如下：

[思考摘要] <一句话概括你接下来要做什么，≤80字>

然后再调用工具或输出正文。
注意：即使你要调用工具，也必须先输出上面的思考摘要文字，然后再调用工具。
这是强制要求，不可跳过。
"""

# ── 模拟工具 ────────────────────────────────────────────────────────────────

MOCK_TOOLS = [
    {
        "name": "read_file",
        "description": "读取文件内容",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "文件路径"}
            },
            "required": ["path"]
        }
    },
    {
        "name": "write_file",
        "description": "写入文件内容",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "文件路径"},
                "content": {"type": "string", "description": "要写入的内容"}
            },
            "required": ["path", "content"]
        }
    }
]

# 用一个需要多步推理的复杂任务，让 thinking 更长
USER_MSG = """\
我有一个小说项目，目前第一卷有10章。请帮我分析：
1. 先读取 planning/outlines/global.md 了解全局结构
2. 再读取 planning/outlines/volumes/VOL-001.md 了解第一卷详情
3. 然后判断第一卷的节奏是否合理，给出改进建议

请一步步来。"""


def _make_api_call(system: str, label: str) -> dict:
    """发起一次 API 调用，返回结构化结果。"""
    from anthropic import Anthropic

    base_url = os.getenv("ANTHROPIC_BASE_URL")
    client = Anthropic(base_url=base_url)

    # 从 models.json 读取 model id
    models_path = Path(__file__).resolve().parent.parent / "config" / "models.json"
    model_id = "claude-sonnet-4-20250514"  # fallback
    if models_path.exists():
        cfg = json.loads(models_path.read_text(encoding="utf-8"))
        model_id = cfg.get("default_model", model_id)

    print(f"\n{'='*60}")
    print(f"[{label}] model={model_id}")
    print(f"{'='*60}")

    result = {
        "label": label,
        "model": model_id,
        "thinking_chars": 0,
        "thinking_preview": "",
        "text_blocks": [],
        "tool_uses": [],
        "stop_reason": None,
    }

    with client.messages.stream(
        model=model_id,
        system=system,
        messages=[{"role": "user", "content": USER_MSG}],
        tools=MOCK_TOOLS,
        max_tokens=2048,
    ) as stream:
        in_thinking = False
        thinking_buf = []
        text_buf = []

        for event in stream:
            if event.type == "content_block_start":
                ctype = getattr(event.content_block, "type", None)
                if ctype == "thinking":
                    in_thinking = True
                    thinking_buf = []
                elif ctype == "text":
                    text_buf = []
                elif ctype == "tool_use":
                    pass  # captured in final message
            elif event.type == "content_block_delta":
                dtype = getattr(event.delta, "type", None)
                if dtype == "thinking_delta":
                    thinking_buf.append(event.delta.thinking)
                elif dtype == "text_delta":
                    if in_thinking:
                        in_thinking = False
                        full_thinking = "".join(thinking_buf)
                        result["thinking_chars"] = len(full_thinking)
                        result["thinking_preview"] = full_thinking[:200]
                        print(f"\n  [THINKING BLOCK] ({len(full_thinking)} chars)")
                        print(f"  preview: {full_thinking[:120]}...")
                    text_buf.append(event.delta.text)
            elif event.type == "content_block_stop":
                if in_thinking:
                    in_thinking = False
                    full_thinking = "".join(thinking_buf)
                    result["thinking_chars"] = len(full_thinking)
                    result["thinking_preview"] = full_thinking[:200]
                    print(f"\n  [THINKING BLOCK] ({len(full_thinking)} chars)")
                    print(f"  preview: {full_thinking[:120]}...")
                if text_buf:
                    text = "".join(text_buf)
                    result["text_blocks"].append(text)
                    print(f"\n  [TEXT BLOCK] ({len(text)} chars)")
                    print(f"  {text[:300]}")
                    text_buf = []

    response = stream.get_final_message()
    result["stop_reason"] = response.stop_reason
    print(response)
    # 提取 text 和 tool_use 内容
    for block in response.content:
        if block.type == "text":
            # 可能已经在流式中捕获了，这里做去重
            if not result["text_blocks"]:
                result["text_blocks"].append(block.text)
        elif block.type == "tool_use":
            result["tool_uses"].append({
                "name": block.name,
                "input": block.input,
            })
            print(f"\n  [TOOL USE] {block.name}({json.dumps(block.input, ensure_ascii=False)})")

    return result


@unittest.skipUnless(RUN_LIVE_SMOKE, "Set RUN_LIVE_SMOKE=1 运行真实 API 交互测试")
class TestThinkingSummary(unittest.TestCase):
    """验证提示词引导思考摘要的可行性。"""

    def test_baseline_has_verbose_thinking(self):
        """基线：不加摘要提示词，thinking block 通常很长。"""
        result = _make_api_call(SYSTEM_BASELINE, "BASELINE")
        print(f"\n--- BASELINE 结果 ---")
        print(f"  thinking_chars: {result['thinking_chars']}")
        print(f"  text_blocks: {len(result['text_blocks'])}")
        print(f"  tool_uses: {len(result['tool_uses'])}")
        # baseline 应该有 thinking block
        # （如果模型不支持 extended thinking，thinking_chars 可能为 0）

    def test_summary_prompt_produces_brief_text(self):
        """核心测试：加摘要提示词后，text 输出开头应有 [思考摘要] 行。"""
        result = _make_api_call(SYSTEM_WITH_SUMMARY, "WITH_SUMMARY")
        print(f"\n--- WITH_SUMMARY 结果 ---")
        print(f"  thinking_chars: {result['thinking_chars']}")
        print(f"  text_blocks: {len(result['text_blocks'])}")
        print(f"  tool_uses: {len(result['tool_uses'])}")

        # 检查 text 输出中是否包含思考摘要
        all_text = "\n".join(result["text_blocks"])
        has_summary_marker = "[思考摘要]" in all_text
        print(f"  包含[思考摘要]标记: {has_summary_marker}")

        if result["text_blocks"]:
            first_text = result["text_blocks"][0]
            lines = first_text.strip().splitlines()
            if lines:
                first_line = lines[0]
                print(f"  首行: {first_line}")
                print(f"  首行长度: {len(first_line)}")

        # 软断言：记录结果但不强制失败（这是可行性探索）
        if not has_summary_marker:
            print("\n  ⚠ 模型未在 text 输出中包含 [思考摘要] 标记，需要调整提示词")
        else:
            print("\n  ✓ 模型在 text 输出中包含了 [思考摘要] 标记")

        # 至少应该有 text 输出或 tool_use
        self.assertTrue(
            result["text_blocks"] or result["tool_uses"],
            "模型应至少输出 text 或 tool_use"
        )


@unittest.skipUnless(RUN_LIVE_SMOKE, "Set RUN_LIVE_SMOKE=1 运行真实 API 交互测试")
class TestThinkingSummaryComparison(unittest.TestCase):
    """对比基线 vs 摘要提示词的输出差异。"""

    def test_compare_output_structure(self):
        """对比两种模式下的输出结构差异。"""
        baseline = _make_api_call(SYSTEM_BASELINE, "BASELINE")
        summary = _make_api_call(SYSTEM_WITH_SUMMARY, "WITH_SUMMARY")

        print(f"\n{'='*60}")
        print(f"对比结果:")
        print(f"  {'指标':<25} {'BASELINE':>12} {'WITH_SUMMARY':>12}")
        print(f"  {'-'*49}")
        print(f"  {'thinking_chars':<25} {baseline['thinking_chars']:>12} {summary['thinking_chars']:>12}")
        print(f"  {'text_blocks':<25} {len(baseline['text_blocks']):>12} {len(summary['text_blocks']):>12}")
        print(f"  {'tool_uses':<25} {len(baseline['tool_uses']):>12} {len(summary['tool_uses']):>12}")

        all_summary_text = "\n".join(summary["text_blocks"])
        has_marker = "[思考摘要]" in all_summary_text
        print(f"  {'包含[思考摘要]':<25} {'否':>12} {'是' if has_marker else '否':>12}")
        print(f"{'='*60}")

        if has_marker:
            # 提取摘要行
            for line in all_summary_text.splitlines():
                if "[思考摘要]" in line:
                    print(f"\n  摘要行: {line.strip()}")
                    print(f"  摘要长度: {len(line.strip())} chars")
                    break


if __name__ == "__main__":
    unittest.main()
