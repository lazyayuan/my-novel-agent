import json
import tempfile
import unittest
from pathlib import Path

from my_novel_agent.model_runtime import ModelConfigError
from my_novel_agent.model_runtime import ModelRuntime


class ModelRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)

    def _write_models(self, payload: dict):
        path = self.root / "config" / "models.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return path

    def test_loads_valid_default_model_from_registry(self):
        self._write_models(
            {
                "default_model": "model-a",
                "models": [
                    {"id": "model-a", "label": "Alpha", "context_window": 200000},
                    {"id": "model-b", "context_window": 100000},
                ],
            }
        )

        runtime = ModelRuntime(self.root, env_model_id="fallback-model")

        self.assertTrue(runtime.has_registry())
        self.assertEqual("model-a", runtime.active_model_id())
        self.assertEqual("model-a", runtime.default_model_id())
        self.assertEqual(200000, runtime.active_model_config()["context_window"])

    def test_rejects_invalid_registry_default_model(self):
        self._write_models(
            {
                "default_model": "missing",
                "models": [
                    {"id": "model-a", "context_window": 200000},
                ],
            }
        )

        with self.assertRaises(ModelConfigError):
            ModelRuntime(self.root, env_model_id="fallback-model")

    def test_falls_back_to_env_model_when_registry_missing(self):
        runtime = ModelRuntime(self.root, env_model_id="env-model")

        self.assertFalse(runtime.has_registry())
        self.assertEqual("env-model", runtime.active_model_id())
        self.assertIsNone(runtime.active_model_config()["context_window"])

    def test_switch_model_persists_default_model(self):
        config_path = self._write_models(
            {
                "default_model": "model-a",
                "models": [
                    {"id": "model-a", "context_window": 200000},
                    {"id": "model-b", "context_window": 100000},
                ],
            }
        )
        runtime = ModelRuntime(self.root, env_model_id="fallback-model")

        runtime.switch_model("model-b")

        self.assertEqual("model-b", runtime.active_model_id())
        persisted = json.loads(config_path.read_text(encoding="utf-8"))
        self.assertEqual("model-b", persisted["default_model"])

    def test_switch_rejects_unknown_model_without_mutating_config(self):
        config_path = self._write_models(
            {
                "default_model": "model-a",
                "models": [
                    {"id": "model-a", "context_window": 200000},
                ],
            }
        )
        before = config_path.read_text(encoding="utf-8")
        runtime = ModelRuntime(self.root, env_model_id="fallback-model")

        with self.assertRaises(ModelConfigError):
            runtime.switch_model("missing-model")

        self.assertEqual("model-a", runtime.active_model_id())
        self.assertEqual(before, config_path.read_text(encoding="utf-8"))

    def test_loads_optional_subagent_token_budgets(self):
        self._write_models(
            {
                "default_model": "model-a",
                "models": [
                    {"id": "model-a", "context_window": 200000},
                ],
                "subagent_token_budgets": {
                    "default": 60000,
                    "Explore": 30000,
                    "general-purpose": 45000,
                },
            }
        )

        runtime = ModelRuntime(self.root, env_model_id="fallback-model")

        self.assertEqual(30000, runtime.subagent_token_budget("Explore"))
        self.assertEqual(45000, runtime.subagent_token_budget("general-purpose"))
        # graph_explorer 无专属预算，回退 default（与 _subagent_profile 回退 Explore 语义一致）
        self.assertEqual(60000, runtime.subagent_token_budget("graph_explorer"))
        self.assertEqual(60000, runtime.subagent_token_budget("unknown"))

    def test_omitted_subagent_token_budgets_returns_none(self):
        self._write_models(
            {
                "default_model": "model-a",
                "models": [
                    {"id": "model-a", "context_window": 200000},
                ],
            }
        )
        runtime = ModelRuntime(self.root, env_model_id="fallback-model")
        self.assertIsNone(runtime.subagent_token_budget("Explore"))
        self.assertIsNone(runtime.subagent_token_budget("general-purpose"))
        self.assertIsNone(runtime.subagent_token_budget("graph_explorer"))

    def test_rejects_invalid_subagent_budget_config(self):
        cases = [
            {"Explore": 30000},
            {"default": "60000"},
            {"default": -1},
            {"default": 60000, "explore": 30000},
            {"default": 60000, "general-purpose": 0},
        ]
        for payload in cases:
            with self.subTest(payload=payload):
                self._write_models(
                    {
                        "default_model": "model-a",
                        "models": [{"id": "model-a", "context_window": 200000}],
                        "subagent_token_budgets": payload,
                    }
                )
                with self.assertRaises(ModelConfigError):
                    ModelRuntime(self.root, env_model_id="fallback-model")

    def test_max_output_tokens_defaults_when_omitted(self):
        self._write_models(
            {
                "default_model": "model-a",
                "models": [{"id": "model-a", "context_window": 200000}],
            }
        )
        runtime = ModelRuntime(self.root, env_model_id="fallback-model")
        self.assertEqual(16000, runtime.active_model_config()["max_output_tokens"])

    def test_max_output_tokens_from_config(self):
        self._write_models(
            {
                "default_model": "model-a",
                "models": [
                    {"id": "model-a", "context_window": 200000, "max_output_tokens": 32000},
                ],
            }
        )
        runtime = ModelRuntime(self.root, env_model_id="fallback-model")
        self.assertEqual(32000, runtime.active_model_config()["max_output_tokens"])

    def test_max_output_tokens_per_model(self):
        self._write_models(
            {
                "default_model": "model-a",
                "models": [
                    {"id": "model-a", "context_window": 200000, "max_output_tokens": 32000},
                    {"id": "model-b", "context_window": 100000, "max_output_tokens": 8192},
                ],
            }
        )
        runtime = ModelRuntime(self.root, env_model_id="fallback-model")
        self.assertEqual(32000, runtime.model_config("model-a")["max_output_tokens"])
        self.assertEqual(8192, runtime.model_config("model-b")["max_output_tokens"])

    def test_rejects_invalid_max_output_tokens(self):
        for bad_value in [0, -1, "big", 3.14]:
            with self.subTest(bad_value=bad_value):
                self._write_models(
                    {
                        "default_model": "model-a",
                        "models": [
                            {"id": "model-a", "context_window": 200000, "max_output_tokens": bad_value},
                        ],
                    }
                )
                with self.assertRaises(ModelConfigError):
                    ModelRuntime(self.root, env_model_id="fallback-model")


if __name__ == "__main__":
    unittest.main()
