import ast
import copy
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace


class _TextBlock:
    def __init__(self, text: str):
        self.type = "text"
        self.text = text


class _Response:
    def __init__(self, summary: str):
        self.content = [_TextBlock(summary)]


class _FakeMessages:
    def __init__(self, responses: list):
        self._responses = list(responses)
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(copy.deepcopy(kwargs))
        if not self._responses:
            raise AssertionError("No prepared response left for client.messages.create")
        return self._responses.pop(0)


class _FakeClient:
    def __init__(self, responses: list):
        self.messages = _FakeMessages(responses)


def _load_auto_compact(globals_dict: dict):
    root = Path(__file__).resolve().parents[1]
    source = (root / "src" / "my_novel_agent" / "novel_agent.py").read_text(encoding="utf-8")
    module = ast.parse(source, filename="novel_agent.py")
    # auto_compact 内部调用模块级辅助函数 _callable_or_default，需一并提取
    # 否则单独 exec 后命名空间缺该函数名，运行时报 NameError。
    nodes = [
        item for item in module.body
        if isinstance(item, ast.FunctionDef) and item.name in ("auto_compact", "_callable_or_default")
    ]
    fragment = ast.Module(body=nodes, type_ignores=[])
    code = compile(fragment, filename="novel_agent.py", mode="exec")
    namespace = dict(globals_dict)
    exec(code, namespace)
    return namespace["auto_compact"]


class AutoCompactModelSwitchTests(unittest.TestCase):
    def test_auto_compact_uses_current_model_id(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        transcript_dir = Path(temp_dir.name) / ".transcripts"
        model_state = {"id": "model-a"}

        def run_once(expected_model: str):
            client_obj = _FakeClient([_Response("summary")])
            auto_compact = _load_auto_compact(
                {
                    "TRANSCRIPT_DIR": transcript_dir,
                    "json": __import__("json"),
                    "time": __import__("time"),
                    "client": client_obj,
                    "current_model_id": lambda: model_state["id"],
                    "TRACE": None,
                    "split_messages_for_summary": lambda messages, **_kwargs: (
                        messages[:-1],
                        messages[-1:],
                        max(0, len(messages) - 1),
                    ),
                }
            )
            compacted = auto_compact(
                [
                    {"role": "user", "content": "old"},
                    {"role": "assistant", "content": "tail"},
                ]
            )
            self.assertEqual(expected_model, client_obj.messages.calls[0]["model"])
            self.assertEqual("<compressed_context>summary</compressed_context>", compacted[0]["content"])
            self.assertEqual("tail", compacted[1]["content"])
            # synthetic message at the end
            self.assertEqual(3, len(compacted))
            self.assertIn("Continue", compacted[2]["content"])

        run_once("model-a")
        model_state["id"] = "model-b"
        run_once("model-b")

    def test_auto_compact_keeps_only_summary_tag_and_protected_tail(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        transcript_dir = Path(temp_dir.name) / ".transcripts"
        client_obj = _FakeClient([_Response("<analysis>secret</analysis><summary>handoff</summary>")])
        auto_compact = _load_auto_compact(
            {
                "TRANSCRIPT_DIR": transcript_dir,
                "json": __import__("json"),
                "time": __import__("time"),
                "client": client_obj,
                "current_model_id": lambda: "model-a",
                "TRACE": None,
                "rule_compact_messages": lambda messages, **_kwargs: SimpleNamespace(
                    messages=list(messages),
                    changed=False,
                    tier=2,
                    stats={},
                ),
                "split_messages_for_summary": lambda messages, **_kwargs: (
                    messages[:-2],
                    messages[-2:],
                    max(0, len(messages) - 2),
                ),
                "extract_summary_text": lambda text: "handoff" if "<summary>" in text else text,
            }
        )

        compacted = auto_compact(
            [
                {"role": "user", "content": "old-1"},
                {"role": "assistant", "content": "old-2"},
                {"role": "user", "content": "tail-1"},
                {"role": "assistant", "content": "tail-2"},
            ]
        )

        self.assertEqual("<compressed_context>handoff</compressed_context>", compacted[0]["content"])
        self.assertEqual("tail-1", compacted[1]["content"])
        self.assertEqual("tail-2", compacted[2]["content"])
        # synthetic message at the end
        self.assertEqual(4, len(compacted))
        self.assertIn("Continue", compacted[3]["content"])


if __name__ == "__main__":
    unittest.main()
