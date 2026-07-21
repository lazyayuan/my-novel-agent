import json
import tempfile
import unittest
from pathlib import Path

from my_novel_agent.hook_runtime import HookManager


class HookRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)

    def write_hook_config(self, data: dict):
        (self.root / ".hooks.json").write_text(json.dumps(data), encoding="utf-8")

    def make_script(self, name: str, content: str) -> str:
        path = self.root / name
        path.write_text(content, encoding="utf-8")
        return f'python "{path}"'

    def trusted(self):
        (self.root / ".hooks.trusted").write_text("trusted", encoding="utf-8")

    def test_hooks_are_disabled_without_trust_marker(self):
        marker_file = self.root / "session_marker.txt"
        command = self.make_script(
            "session_start.py",
            f"from pathlib import Path\nPath(r'''{marker_file}''').write_text('ran', encoding='utf-8')\n",
        )
        self.write_hook_config({"hooks": {"SessionStart": [{"command": command}]}})
        manager = HookManager(self.root)

        result = manager.run_hooks("SessionStart", {"agent_name": "lead", "agent_kind": "lead"})
        self.assertFalse(result["blocked"])
        self.assertEqual([], result["messages"])
        self.assertFalse(marker_file.exists())

    def test_matcher_behavior(self):
        self.trusted()
        bash_command = self.make_script(
            "bash_hook.py",
            "import sys\nsys.stderr.write('bash-hook')\nraise SystemExit(2)\n",
        )
        read_command = self.make_script(
            "read_hook.py",
            "import sys\nsys.stderr.write('read-hook')\nraise SystemExit(2)\n",
        )
        self.write_hook_config(
            {
                "hooks": {
                    "PreToolUse": [
                        {"matcher": "bash", "command": bash_command},
                        {"matcher": "read_file", "command": read_command},
                    ]
                }
            }
        )
        manager = HookManager(self.root)
        result = manager.run_hooks(
            "PreToolUse",
            {"tool_name": "bash", "tool_input": {}, "agent_name": "lead", "agent_kind": "lead"},
        )
        self.assertIn("bash-hook", result["messages"])
        self.assertNotIn("read-hook", result["messages"])

    def test_exit_codes_continue_block_and_inject(self):
        self.trusted()
        continue_cmd = self.make_script("continue.py", "raise SystemExit(0)\n")
        block_cmd = self.make_script(
            "block.py",
            "import sys\nsys.stderr.write('blocked for policy')\nraise SystemExit(1)\n",
        )
        inject_cmd = self.make_script(
            "inject.py",
            "import sys\nsys.stderr.write('inject-note')\nraise SystemExit(2)\n",
        )
        self.write_hook_config(
            {
                "hooks": {
                    "PreToolUse": [
                        {"matcher": "bash", "command": continue_cmd},
                        {"matcher": "bash", "command": block_cmd},
                    ],
                    "PostToolUse": [{"matcher": "bash", "command": inject_cmd}],
                }
            }
        )
        manager = HookManager(self.root)
        pre = manager.run_hooks(
            "PreToolUse",
            {"tool_name": "bash", "tool_input": {}, "agent_name": "lead", "agent_kind": "lead"},
        )
        self.assertTrue(pre["blocked"])
        self.assertIn("blocked for policy", pre.get("block_reason", ""))

        post = manager.run_hooks(
            "PostToolUse",
            {
                "tool_name": "bash",
                "tool_input": {},
                "tool_output": "done",
                "agent_name": "lead",
                "agent_kind": "lead",
            },
        )
        self.assertIn("inject-note", post["messages"])

    def test_json_updated_input_and_additional_context(self):
        self.trusted()
        json_cmd = self.make_script(
            "json_stdout.py",
            "import json\nprint(json.dumps({'updatedInput': {'command': 'echo replaced'}, 'additionalContext': 'extra'}))\n",
        )
        self.write_hook_config({"hooks": {"PreToolUse": [{"matcher": "bash", "command": json_cmd}]}})
        manager = HookManager(self.root)
        context = {
            "tool_name": "bash",
            "tool_input": {"command": "echo original"},
            "agent_name": "lead",
            "agent_kind": "lead",
        }
        result = manager.run_hooks("PreToolUse", context)
        self.assertFalse(result["blocked"])
        self.assertEqual({"command": "echo replaced"}, context["tool_input"])
        self.assertIn("extra", result["messages"])

    def test_timeout_is_reported(self):
        self.trusted()
        timeout_cmd = self.make_script(
            "timeout.py",
            "import time\ntime.sleep(2)\n",
        )
        self.write_hook_config({"hooks": {"PreToolUse": [{"matcher": "bash", "command": timeout_cmd}]}})
        manager = HookManager(self.root, timeout_seconds=1)
        result = manager.run_hooks(
            "PreToolUse",
            {"tool_name": "bash", "tool_input": {}, "agent_name": "lead", "agent_kind": "lead"},
        )
        self.assertTrue(any("Hook timeout" in msg for msg in result["messages"]))


if __name__ == "__main__":
    unittest.main()
