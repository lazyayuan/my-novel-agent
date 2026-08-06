"""记忆运行时 Protocol 与工厂选择。

novel_agent.py 只依赖 MemoryRuntime 方法面；工厂按 OPENVIKING_PATH 是否
配置在 OpenViking 与默认文件记忆之间选择。
"""

from __future__ import annotations

import os
from typing import Any
from typing import Optional
from typing import Protocol


class MemoryRuntime(Protocol):
    def is_configured(self) -> bool: ...

    def set_enabled(self, enabled: bool) -> None: ...

    def start_session(self, session_id: str) -> dict: ...

    def prepare_turn(self, query: str, agent: str = "lead") -> dict: ...

    def record_used(self, contexts: list) -> dict: ...

    def sync_message(self, role: str, content: Any) -> dict: ...

    def on_round_end(self, *, messages: Optional[list] = None, system: str = "",
                     tools: Optional[list] = None, agent: str = "lead") -> dict: ...

    def reset_cursor(self, messages: Optional[list], agent: str = "lead") -> None: ...

    def note_compaction(self, agent: str = "lead") -> None: ...

    def commit(self, *, allow_disabled: bool = True,
               messages: Optional[list] = None, system: str = "",
               tools: Optional[list] = None, agent: str = "lead") -> dict: ...

    def status_snapshot(self) -> dict: ...

    def render_status(self) -> str: ...


_FALSE_VALUES = {"0", "false", "off", "no"}


def _env_truthy(value: Optional[str], *, default: bool) -> bool:
    if value is None:
        return bool(default)
    return value.strip().lower() not in _FALSE_VALUES


def create_memory_runtime(workdir, env=None, *, model_call=None, log_event=None) -> MemoryRuntime:
    env_map = os.environ if env is None else env
    if str(env_map.get("OPENVIKING_PATH") or "").strip() and _env_truthy(
        env_map.get("OPENVIKING_ENABLED"), default=True
    ):
        from my_novel_agent.openviking_memory import OpenVikingMemoryRuntime
        return OpenVikingMemoryRuntime.from_env(env=env_map)
    from my_novel_agent.file_memory import FileMemoryRuntime
    return FileMemoryRuntime(workdir=workdir, model_call=model_call, log_event=log_event)
