import unittest
from pathlib import Path

from repl_commands import REPL_COMMANDS
from repl_commands import render_repl_command_help


class ReplCommandHelpTests(unittest.TestCase):
    def test_help_lists_all_declared_commands_with_short_descriptions(self):
        output = render_repl_command_help()

        for command in REPL_COMMANDS:
            self.assertIn(command.usage, output)
            self.assertIn(command.description, output)

        self.assertIn("Available commands:", output)

    def test_repl_wires_slash_to_help_before_model_loop(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "s_full.py").read_text(encoding="utf-8")

        help_branch = 'if query.strip() == "/":'
        self.assertIn(help_branch, source)
        self.assertIn("render_repl_command_help()", source)

        self.assertLess(source.index(help_branch), source.index('if query.strip().startswith("/model"):'))


if __name__ == "__main__":
    unittest.main()
