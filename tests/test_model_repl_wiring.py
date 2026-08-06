import unittest
from pathlib import Path


class ModelReplWiringTests(unittest.TestCase):
    def test_repl_model_command_logs_success_and_failure(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "src" / "my_novel_agent" / "novel_agent.py").read_text(encoding="utf-8")

        branch = source.split('if cmd.startswith("/model"):', 1)[1].split('if cmd == "/compact":', 1)[0]
        self.assertIn("execute_model_command(MODEL_RUNTIME, cmd)", branch)
        self.assertIn('"repl_command" if ok else "repl_command_error"', branch)
        self.assertIn('"active_model": current_model_id()', branch)

    def test_repl_wires_session_and_memory_commands(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "src" / "my_novel_agent" / "novel_agent.py").read_text(encoding="utf-8")

        self.assertIn('if cmd == "/session current":', source)
        self.assertIn('if cmd == "/session list":', source)
        self.assertIn('if cmd.startswith("/session show"):', source)
        self.assertIn('if cmd == "/session new":', source)
        self.assertIn('if cmd == "/memory status":', source)
        self.assertIn('if cmd == "/memory commit":', source)
        self.assertIn('if cmd == "/memory on":', source)
        self.assertIn('if cmd == "/memory off":', source)
        self.assertIn('if cmd == "/questions":', source)
        self.assertIn('if cmd.startswith("/answer"):', source)


if __name__ == "__main__":
    unittest.main()
