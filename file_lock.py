"""
文件级互斥锁管理器

参考 opencode 的 Map<string, Semaphore> 模式：
- 按文件路径粒度加锁
- 同一路径的并发操作串行化
- 不同路径可以并行
"""

from __future__ import annotations

import threading
from pathlib import Path


class FileLockManager:
    """文件级互斥锁管理器。同一文件的操作串行，不同文件可并行。"""

    def __init__(self):
        self._locks: dict[str, threading.Lock] = {}
        self._meta_lock = threading.Lock()  # 保护 _locks 字典本身

    def acquire(self, file_path: str) -> threading.Lock:
        """获取文件锁。同一路径返回同一把锁。"""
        resolved = str(Path(file_path).resolve())
        with self._meta_lock:
            if resolved not in self._locks:
                self._locks[resolved] = threading.Lock()
            return self._locks[resolved]

    def run_locked(self, file_path: str, fn, *args, **kwargs):
        """在文件锁内执行函数。"""
        lock = self.acquire(file_path)
        with lock:
            return fn(*args, **kwargs)


# 全局单例
_file_lock_manager = FileLockManager()


def get_file_lock_manager() -> FileLockManager:
    """获取全局 FileLockManager 实例。"""
    return _file_lock_manager
