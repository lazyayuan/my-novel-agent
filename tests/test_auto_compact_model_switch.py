import ast
import copy
import tempfile
import unittest
from pathlib import Path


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
    source = (root / "s_full.py").read_text(encoding="utf-8")
    module = ast.parse(source, filename="s_full.py")
    node = next(item for item in module.body if isinstance(item, ast.FunctionDef) and item.name == "auto_compact")
    fragment = ast.Module(body=[node], type_ignores=[])
    code = compile(fragment, filename="s_full.py", mode="exec")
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
                }
            )
            compacted = auto_compact([{"role": "user", "content": "hello"}])
            self.assertEqual(expected_model, client_obj.messages.calls[0]["model"])
            self.assertEqual(1, len(compacted))

        run_once("model-a")
        model_state["id"] = "model-b"
        run_once("model-b")


if __name__ == "__main__":
    unittest.main()
