import unittest
from pathlib import Path


class ModelReplWiringTests(unittest.TestCase):
    def test_repl_model_command_logs_success_and_failure(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "s_full.py").read_text(encoding="utf-8")

        branch = source.split('if query.strip().startswith("/model"):', 1)[1].split('if query.strip() == "/compact":', 1)[0]
        self.assertIn("execute_model_command(MODEL_RUNTIME, query.strip())", branch)
        self.assertIn('"repl_command" if ok else "repl_command_error"', branch)
        self.assertIn('"active_model": current_model_id()', branch)

    def test_repl_wires_session_and_memory_commands(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "s_full.py").read_text(encoding="utf-8")

        self.assertIn('if query.strip() == "/session current":', source)
        self.assertIn('if query.strip() == "/session list":', source)
        self.assertIn('if query.strip().startswith("/session show"):', source)
        self.assertIn('if query.strip() == "/session new":', source)
        self.assertIn('if query.strip() == "/memory status":', source)
        self.assertIn('if query.strip() == "/memory commit":', source)
        self.assertIn('if query.strip() == "/memory on":', source)
        self.assertIn('if query.strip() == "/memory off":', source)
        self.assertIn('if query.strip() == "/questions":', source)
        self.assertIn('if query.strip().startswith("/answer"):', source)


if __name__ == "__main__":
    unittest.main()
