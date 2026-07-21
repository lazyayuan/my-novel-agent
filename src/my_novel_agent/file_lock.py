"""
文件级读写锁管理器

按文件路径粒度管理读写锁：
- 读读不互斥：多个 reader 可以并发读同一文件
- 读写互斥：reader 和 writer 不能同时操作同一文件
- 写写互斥：同一时刻只有一个 writer 能操作同一文件
- 不同路径之间完全独立，可以任意并行
"""

from __future__ import annotations

import threading
from pathlib import Path


class _ReadWriteLock:
    """单个文件的读写锁。

    实现：经典 readers-writers（写优先）。
    - _readers_lock: 保护 _readers 计数
    - _write_lock: 写者独占
    - _readers: 当前活跃 reader 数
    """

    def __init__(self):
        self._readers_lock = threading.Lock()
        self._write_lock = threading.Lock()
        self._readers = 0

    def acquire_read(self):
        """获取读锁。多个 reader 可以并发持有。"""
        with self._readers_lock:
            self._readers += 1
            if self._readers == 1:
                self._write_lock.acquire()

    def release_read(self):
        """释放读锁。"""
        with self._readers_lock:
            self._readers -= 1
            if self._readers == 0:
                self._write_lock.release()

    def acquire_write(self):
        """获取写锁。独占——排斥所有 reader 和其他 writer。"""
        self._write_lock.acquire()

    def release_write(self):
        """释放写锁。"""
        self._write_lock.release()


class FileLockManager:
    """文件级读写锁管理器。同一文件的读操作可以并发，写操作独占。"""

    def __init__(self):
        self._locks: dict[str, _ReadWriteLock] = {}
        self._meta_lock = threading.Lock()  # 保护 _locks 字典本身

    def _get_or_create(self, file_path: str) -> _ReadWriteLock:
        resolved = str(Path(file_path).resolve())
        with self._meta_lock:
            if resolved not in self._locks:
                self._locks[resolved] = _ReadWriteLock()
            return self._locks[resolved]

    def run_read_locked(self, file_path: str, fn, *args, **kwargs):
        """在读锁内执行函数。同一文件的多个 reader 可以并发执行。"""
        lock = self._get_or_create(file_path)
        lock.acquire_read()
        try:
            return fn(*args, **kwargs)
        finally:
            lock.release_read()

    def run_write_locked(self, file_path: str, fn, *args, **kwargs):
        """在写锁内执行函数。独占——排斥同一文件的所有 reader 和 writer。"""
        lock = self._get_or_create(file_path)
        lock.acquire_write()
        try:
            return fn(*args, **kwargs)
        finally:
            lock.release_write()


# 全局单例
_file_lock_manager = FileLockManager()


def get_file_lock_manager() -> FileLockManager:
    """获取全局 FileLockManager 实例。"""
    return _file_lock_manager
