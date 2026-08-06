import sys

from my_novel_agent.repl_commands import REPL_COMMANDS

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
# when stdin is piped (eval mode), disable it so novel_agent.py falls back to _dummy_context().
if patch_stdout is not None and not sys.stdin.isatty():
    patch_stdout = None


class SlashCommandCompleter(Completer):
    def __init__(self, commands=None):
        # 直接引用 REPL_COMMANDS，而不是创建副本，以便动态添加的命令能被识别
        self.commands = commands if commands is not None else REPL_COMMANDS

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

    # 当 inbox_event 可用时，注册 inputhook 让 prompt_toolkit 事件循环
    # 在空闲时检测 inbox 信号并主动退出，避免依赖后台线程调 app.exit()。
    _inputhook = None
    if inbox_event is not None:
        import time as _time

        def _inbox_check_hook(context):
            """prompt_toolkit inputhook：每轮事件循环空闲时检查 inbox。"""
            if inbox_event.is_set():
                context.app.exit(result=None)
                return
            # 短暂 sleep 避免 busy loop，同时保持响应性
            _time.sleep(0.1)

        _inputhook = _inbox_check_hook

    try:
        if ANSI is not None:
            return session.prompt(ANSI(prompt_text), inputhook=_inputhook)
        return session.prompt(prompt_text, inputhook=_inputhook)
    except EOFError:
        if inbox_event is not None and inbox_event.is_set():
            return None  # Inbox wakeup, not real EOF
        raise  # Real EOF, propagate to caller
    except RuntimeError:
        return input(prompt_text)
