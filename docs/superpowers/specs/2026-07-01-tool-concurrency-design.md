# Tool Concurrency & File-Level Locking Design

Date: 2026-07-01

## Problem

NovelAgent's tool execution is currently sequential. When the LLM returns multiple `tool_use` blocks in one response, they execute one by one in a `for` loop (`s_full.py:1856`). This is wasteful when tools are independent (e.g., reading different files, calling different APIs).

Additionally, there is no protection against concurrent writes to the same file. If the model were to issue two `edit_file` calls targeting the same file, they would race.

## Goals

1. **Parallel tool execution**: Multiple `tool_use` blocks in a single response should execute concurrently via `ThreadPoolExecutor`.
2. **File-level mutex**: `edit_file` and `write_file` should acquire a per-file lock before reading-modifying-writing, preventing race conditions on the same file.
3. **Minimal changes**: Existing synchronous tool functions remain unchanged; concurrency is layered on top.

## Non-Goals

- Async/await migration (the codebase is synchronous).
- Cross-process locking (single-process only).
- CPU-parallelism (tools are I/O-bound; threads suffice).

## Design

### Component 1: FileLockManager

A global singleton that maintains a `dict[str, threading.Lock]` keyed by resolved file path.

```python
# file_lock.py

import threading
from pathlib import Path

class FileLockManager:
    def __init__(self):
        self._locks: dict[str, threading.Lock] = {}
        self._meta_lock = threading.Lock()

    def acquire(self, file_path: str) -> threading.Lock:
        resolved = str(Path(file_path).resolve())
        with self._meta_lock:
            if resolved not in self._locks:
                self._locks[resolved] = threading.Lock()
            return self._locks[resolved]

    def run_locked(self, file_path: str, fn, *args, **kwargs):
        lock = self.acquire(file_path)
        with lock:
            return fn(*args, **kwargs)

_file_lock_manager = FileLockManager()

def get_file_lock_manager() -> FileLockManager:
    return _file_lock_manager
```

**Key decisions:**
- `_meta_lock` protects the dictionary itself from concurrent mutation.
- `Path.resolve()` normalizes paths so `./a.py` and `a.py` map to the same lock.
- Locks are never removed (acceptable for a long-running process; avoids complexity).
- Global singleton shared by all tools.

### Component 2: Parallel Tool Execution

Replace the sequential `for b in resp.content` loop with `ThreadPoolExecutor`.

```python
from concurrent.futures import ThreadPoolExecutor, as_completed

def execute_tool_parallel(tool_blocks, handlers, max_workers=4):
    if len(tool_blocks) <= 1:
        return [execute_single_tool(b, handlers) for b in tool_blocks]

    results = {}
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        future_to_block = {
            executor.submit(execute_single_tool, b, handlers): b
            for b in tool_blocks
        }
        for future in as_completed(future_to_block):
            block = future_to_block[future]
            results[block.id] = future.result()

    return [results[b.id] for b in tool_blocks]
```

**Key decisions:**
- Single tool calls bypass the thread pool (no overhead).
- Results are collected by `block.id` and returned in original order.
- `max_workers=4` is a sensible default; can be tuned.
- Errors in individual tools are caught per-future (same as current behavior).

### Component 3: Tool-Level Locking

`edit_file` and `write_file` wrap their implementation with the file lock.

```python
from file_lock import get_file_lock_manager

def edit_file(path, old_string, new_string, replace_all=False, workdir=None):
    manager = get_file_lock_manager()
    return manager.run_locked(path, _edit_file_impl, path, old_string, new_string, replace_all, workdir)

def _edit_file_impl(path, old_string, new_string, replace_all, workdir):
    # Original edit_file logic moved here
    ...
```

Read-only tools (`read_file`, `list_files`, `grep`, etc.) do NOT need locks.

## Affected Files

| File | Change |
|------|--------|
| `file_lock.py` | **New** — FileLockManager singleton |
| `edit_tool.py` | Wrap `edit_file` with `run_locked` |
| `s_full.py` | Replace sequential loop with `execute_tool_parallel` |
| `edit_tool_integration.py` | Update if needed |

## Concurrency Matrix

| Tool A | Tool B | Concurrent? |
|--------|--------|-------------|
| read file_a | read file_a | ✅ Yes |
| edit file_a | edit file_a | ❌ Serialized by lock |
| edit file_a | edit file_b | ✅ Yes |
| edit file_a | read file_a | ⚠️ Read runs unlocked (same as current) |
| bash | bash | ✅ Yes (independent processes) |

## Risks and Mitigations

| Risk | Mitigation |
|------|------------|
| Deadlock (tool A waits for B, B waits for A) | Not possible: locks are per-file, non-nested. Each tool acquires exactly one lock. |
| Thread-safety of existing tool functions | Tool functions are already stateless (read file → process → write file). No shared mutable state. |
| Performance regression for single-tool calls | Single-tool calls bypass ThreadPoolExecutor entirely. |
| Lock contention on hot files | Acceptable: file edits are fast (ms), contention window is tiny. |
