import sys

from repl_commands import REPL_COMMANDS

try:
    from prompt_toolkit import PromptSession
    from prompt_toolkit.completion import Completer
    from prompt_toolkit.completion import Completion
    from prompt_toolkit.formatted_text import ANSI
    from prompt_toolkit.key_binding import KeyBindings
    from prompt_toolkit.patch_stdout import patch_stdout
    from prompt_toolkit.shortcuts import CompleteStyle
except ImportError:
    PromptSession = None
    Completer = object
    Completion = None
    ANSI = None
    KeyBindings = None
    patch_stdout = None
    CompleteStyle = None

# patch_stdout needs a TTY output to create StdoutProxy;
# when stdin is piped (eval mode), disable it so s_full.py falls back to _dummy_context().
if patch_stdout is not None and not sys.stdin.isatty():
    patch_stdout = None


class SlashCommandCompleter(Completer):
    def __init__(self, commands=None):
        self.commands = list(commands or REPL_COMMANDS)

    def get_completions(self, document, complete_event):
        if Completion is None:
            return
        text = document.text_before_cursor
        if not text.startswith("/"):
            return
        for command in self.commands:
            if command.usage.startswith(text) or command.insert_text.startswith(text):
                yield Completion(
                    command.insert_text,
                    start_position=-len(text),
                    display=command.usage,
                    display_meta=command.description,
                )


def accept_selected_completion_or_submit(event):
    buffer = event.current_buffer
    complete_state = getattr(buffer, "complete_state", None)
    completion = getattr(complete_state, "current_completion", None)
    if completion is None:
        buffer.validate_and_handle()
        return

    buffer.apply_completion(completion)
    if not completion.text.endswith(" "):
        buffer.validate_and_handle()


def create_repl_key_bindings():
    if KeyBindings is None:
        return None
    bindings = KeyBindings()

    @bindings.add("enter")
    def _(event):
        accept_selected_completion_or_submit(event)

    return bindings


def create_repl_prompt(stdin=None):
    stdin = stdin or sys.stdin
    if PromptSession is None or not stdin.isatty():
        return None
    try:
        return PromptSession(
            completer=SlashCommandCompleter(),
            complete_while_typing=True,
            complete_style=CompleteStyle.COLUMN,
            enable_history_search=False,
            key_bindings=create_repl_key_bindings(),
            reserve_space_for_menu=8,
        )
    except Exception:
        return None


def read_repl_input(session, prompt_text, inbox_event=None):
    if session is None:
        import os
        _fd = sys.stdin.fileno() if not sys.stdin.closed else -1
        _fd_status = ""
        if _fd >= 0:
            try:
                os.fstat(_fd)
                _fd_status = f"fd={_fd} alive"
            except OSError:
                _fd_status = f"fd={_fd} INVALID"
        print(f"[eval-diag] read_repl_input: session=None, stdin.closed={sys.stdin.closed}, "
              f"stdin.isatty={sys.stdin.isatty()}, {_fd_status}", flush=True)
        try:
            result = input(prompt_text)
            print("[eval-diag] read_repl_input: input() returned:", repr(result[:80]) if result else repr(result), flush=True)
            return result
        except EOFError:
            _fd2 = sys.stdin.fileno() if not sys.stdin.closed else -1
            _fd2_status = ""
            if _fd2 >= 0:
                try:
                    os.fstat(_fd2)
                    _fd2_status = f"fd={_fd2} alive"
                except OSError:
                    _fd2_status = f"fd={_fd2} INVALID"
            print(f"[eval-diag] read_repl_input: EOFError, stdin.closed={sys.stdin.closed}, {_fd2_status}", flush=True)
            raise
    try:
        if ANSI is not None:
            return session.prompt(ANSI(prompt_text))
        return session.prompt(prompt_text)
    except EOFError:
        if inbox_event is not None and inbox_event.is_set():
            return None  # Inbox wakeup, not real EOF
        raise  # Real EOF, propagate to caller
    except RuntimeError:
        return input(prompt_text)
