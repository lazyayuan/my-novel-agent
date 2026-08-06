import unittest
from pathlib import Path

from prompt_toolkit.completion import Completion
from prompt_toolkit.document import Document

from my_novel_agent.repl_commands import REPL_COMMANDS
from my_novel_agent.repl_input import SlashCommandCompleter
from my_novel_agent.repl_input import accept_selected_completion_or_submit
from my_novel_agent.repl_input import create_repl_prompt


class ReplInputTests(unittest.TestCase):
    def test_slash_completer_lists_all_commands_with_descriptions(self):
        completer = SlashCommandCompleter(REPL_COMMANDS)

        completions = list(completer.get_completions(Document("/", cursor_position=1), None))

        self.assertEqual([command.insert_text for command in REPL_COMMANDS], [item.text for item in completions])
        self.assertEqual([command.usage for command in REPL_COMMANDS], [item.display_text for item in completions])
        self.assertEqual([command.description for command in REPL_COMMANDS], [item.display_meta_text for item in completions])

    def test_slash_completer_filters_partial_input(self):
        completer = SlashCommandCompleter(REPL_COMMANDS)

        completions = list(completer.get_completions(Document("/mem", cursor_position=4), None))

        self.assertEqual(
            ["/memory status", "/memory commit", "/memory on", "/memory off"],
            [item.display_text for item in completions],
        )

    def test_enter_applies_selected_complete_command_and_submits(self):
        event = _FakeEvent(Completion("/tasks", start_position=-1))

        accept_selected_completion_or_submit(event)

        self.assertEqual("/tasks", event.current_buffer.applied_completion.text)
        self.assertTrue(event.current_buffer.submitted)

    def test_enter_applies_selected_argument_command_without_submitting(self):
        event = _FakeEvent(Completion("/answer ", start_position=-1))

        accept_selected_completion_or_submit(event)

        self.assertEqual("/answer ", event.current_buffer.applied_completion.text)
        self.assertFalse(event.current_buffer.submitted)

    def test_enter_submits_when_no_completion_is_selected(self):
        event = _FakeEvent(None)

        accept_selected_completion_or_submit(event)

        self.assertIsNone(event.current_buffer.applied_completion)
        self.assertTrue(event.current_buffer.submitted)

    def test_repl_uses_prompt_toolkit_input_wrapper(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "src" / "my_novel_agent" / "novel_agent.py").read_text(encoding="utf-8")

        self.assertIn("create_repl_prompt()", source)
        self.assertIn("read_repl_input(repl_prompt", source)

    def test_repl_prompt_uses_novel_agent_label(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "src" / "my_novel_agent" / "novel_agent.py").read_text(encoding="utf-8")

        self.assertIn("novel-agent >>", source)
        self.assertNotIn("novel_agent >>", source)

    def test_prompt_creation_falls_back_when_prompt_toolkit_cannot_attach_console(self):
        import my_novel_agent.repl_input as repl_input

        original_prompt_session = repl_input.PromptSession
        repl_input.PromptSession = _RaisingPromptSession
        try:
            self.assertIsNone(create_repl_prompt(stdin=_FakeTty()))
        finally:
            repl_input.PromptSession = original_prompt_session


class _FakeCompletionState:
    def __init__(self, completion):
        self.current_completion = completion


class _FakeBuffer:
    def __init__(self, completion):
        self.complete_state = _FakeCompletionState(completion) if completion is not None else None
        self.applied_completion = None
        self.submitted = False

    def apply_completion(self, completion):
        self.applied_completion = completion

    def validate_and_handle(self):
        self.submitted = True


class _FakeEvent:
    def __init__(self, completion):
        self.current_buffer = _FakeBuffer(completion)


class _FakeTty:
    def isatty(self):
        return True


class _RaisingPromptSession:
    def __init__(self, *args, **kwargs):
        raise RuntimeError("no console")


if __name__ == "__main__":
    unittest.main()
