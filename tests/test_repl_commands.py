import unittest
from pathlib import Path

from my_novel_agent.repl_commands import REPL_COMMANDS
from my_novel_agent.repl_commands import render_repl_command_help


class ReplCommandHelpTests(unittest.TestCase):
    def test_help_lists_all_declared_commands_with_short_descriptions(self):
        output = render_repl_command_help()

        for command in REPL_COMMANDS:
            self.assertIn(command.usage, output)
            self.assertIn(command.description, output)

        self.assertIn("Available commands:", output)

    def test_repl_wires_slash_to_help_before_model_loop(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "src" / "my_novel_agent" / "novel_agent.py").read_text(encoding="utf-8")

        help_branch = 'if cmd == "/":'
        self.assertIn(help_branch, source)
        self.assertIn("render_repl_command_help()", source)

        self.assertLess(source.index(help_branch), source.index('if cmd.startswith("/model")'))


class CheckpointCommandTests(unittest.TestCase):
    def test_checkpoint_commands_exist(self):
        """Test that checkpoint commands are defined."""
        checkpoint_commands = [cmd for cmd in REPL_COMMANDS if cmd.usage.startswith("/checkpoint")]

        self.assertEqual(len(checkpoint_commands), 3)

        # Check create command
        create_cmd = next((cmd for cmd in checkpoint_commands if "create" in cmd.usage), None)
        self.assertIsNotNone(create_cmd)
        self.assertIn("创建检查点", create_cmd.description)

        # Check list command
        list_cmd = next((cmd for cmd in checkpoint_commands if "list" in cmd.usage), None)
        self.assertIsNotNone(list_cmd)
        self.assertIn("列出所有检查点", list_cmd.description)

        # Check restore command
        restore_cmd = next((cmd for cmd in checkpoint_commands if "restore" in cmd.usage), None)
        self.assertIsNotNone(restore_cmd)
        self.assertIn("回溯到指定检查点", restore_cmd.description)


if __name__ == "__main__":
    unittest.main()
