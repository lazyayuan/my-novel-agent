import json
import tempfile
import unittest
from pathlib import Path

from my_novel_agent.model_runtime import execute_model_command
from my_novel_agent.model_runtime import ModelRuntime


class ModelCommandTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)
        config_path = self.root / "config" / "models.json"
        config_path.parent.mkdir(parents=True, exist_ok=True)
        config_path.write_text(
            json.dumps(
                {
                    "default_model": "model-a",
                    "models": [
                        {"id": "model-a", "label": "Alpha", "context_window": 200000},
                        {"id": "model-b", "label": "Beta", "context_window": 100000},
                    ],
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        self.runtime = ModelRuntime(self.root, env_model_id="env-model")

    def test_model_command_renders_status(self):
        ok, text = execute_model_command(self.runtime, "/model")

        self.assertTrue(ok)
        self.assertIn("active: model-a", text)
        self.assertIn("default: model-a", text)
        self.assertIn("model-b", text)

    def test_model_use_switches_and_persists(self):
        ok, text = execute_model_command(self.runtime, "/model use model-b")

        self.assertTrue(ok)
        self.assertIn("switched to 'model-b'", text)
        self.assertEqual("model-b", self.runtime.active_model_id())

        persisted = json.loads((self.root / "config" / "models.json").read_text(encoding="utf-8"))
        self.assertEqual("model-b", persisted["default_model"])

    def test_model_use_rejects_unknown(self):
        ok, text = execute_model_command(self.runtime, "/model use missing")

        self.assertFalse(ok)
        self.assertIn("Unknown model", text)
        self.assertEqual("model-a", self.runtime.active_model_id())


if __name__ == "__main__":
    unittest.main()
