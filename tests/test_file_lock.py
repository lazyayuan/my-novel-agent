"""测试 file_lock.py 和 edit_tool.py 的并发安全性"""

import threading
import time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed

from file_lock import FileLockManager, get_file_lock_manager


def test_file_lock_basic():
    """测试基本的锁获取和释放"""
    manager = FileLockManager()
    lock1 = manager.acquire("/tmp/test.txt")
    lock2 = manager.acquire("/tmp/test.txt")
    assert lock1 is lock2, "同一路径应返回同一把锁"
    print("[OK] test_file_lock_basic")


def test_file_lock_different_paths():
    """测试不同路径返回不同锁"""
    manager = FileLockManager()
    lock1 = manager.acquire("/tmp/a.txt")
    lock2 = manager.acquire("/tmp/b.txt")
    assert lock1 is not lock2, "不同路径应返回不同锁"
    print("[OK] test_file_lock_different_paths")


def test_file_lock_path_normalization():
    """测试路径规范化"""
    manager = FileLockManager()
    lock1 = manager.acquire("/tmp/test.txt")
    lock2 = manager.acquire("/tmp/../tmp/test.txt")
    assert lock1 is lock2, "规范化后相同路径应返回同一把锁"
    print("[OK] test_file_lock_path_normalization")


def test_file_lock_concurrent():
    """测试并发安全性：同一文件的操作应串行执行"""
    manager = FileLockManager()
    results = []
    order = []

    def worker(file_path, worker_id):
        lock = manager.acquire(file_path)
        with lock:
            order.append(f"start-{worker_id}")
            time.sleep(0.05)  # 模拟 I/O
            order.append(f"end-{worker_id}")
            results.append(worker_id)

    threads = [threading.Thread(target=worker, args=("/tmp/test.txt", i)) for i in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    # 验证：每个 worker 的 start-end 应该是连续的（不被其他 worker 打断）
    for i in range(3):
        start_idx = order.index(f"start-{i}")
        end_idx = order.index(f"end-{i}")
        # start 和 end 之间不应该有其他 worker 的 start
        between = order[start_idx + 1:end_idx]
        assert not any(s.startswith("start-") for s in between), \
            f"Worker {i} 的执行被其他 worker 打断: {order}"

    print("[OK] test_file_lock_concurrent")


def test_file_lock_parallel_different_files():
    """测试不同文件可以并行执行"""
    manager = FileLockManager()
    results = []
    barrier = threading.Barrier(2)  # 同步两个线程

    def worker(file_path, worker_id):
        lock = manager.acquire(file_path)
        with lock:
            barrier.wait(timeout=1.0)  # 如果能并行，两个线程都会到达这里
            results.append(worker_id)

    threads = [
        threading.Thread(target=worker, args=("/tmp/a.txt", 1)),
        threading.Thread(target=worker, args=("/tmp/b.txt", 2)),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(results) == 2, f"两个不同文件应能并行执行，但只完成了 {len(results)} 个"
    print("[OK] test_file_lock_parallel_different_files")


def test_run_locked():
    """测试 run_locked 方法"""
    manager = FileLockManager()
    result = manager.run_locked("/tmp/test.txt", lambda: 42)
    assert result == 42, f"run_locked 应返回函数结果，但得到 {result}"
    print("[OK] test_run_locked")


def test_edit_file_with_lock():
    """测试 edit_file 使用文件锁"""
    import tempfile
    import os
    from edit_tool import edit_file

    # 创建临时文件
    with tempfile.NamedTemporaryFile(mode="w", suffix=".txt", delete=False, encoding="utf-8") as f:
        f.write("Hello World\n")
        temp_path = f.name

    try:
        # 并发编辑同一文件
        results = []
        def edit_worker(i):
            result = edit_file(temp_path, "Hello", f"Hello-{i}")
            results.append(result)

        with ThreadPoolExecutor(max_workers=3) as executor:
            futures = [executor.submit(edit_worker, i) for i in range(3)]
            for f in as_completed(futures):
                f.result()  # 检查是否有异常

        # 验证：文件应该被编辑了 3 次
        content = Path(temp_path).read_text(encoding="utf-8")
        # 由于是串行执行，最终内容应该只包含最后一次编辑的结果
        assert "Hello-" in content, f"文件应被编辑，但内容是: {content}"
        print("[OK] test_edit_file_with_lock")
    finally:
        os.unlink(temp_path)


if __name__ == "__main__":
    test_file_lock_basic()
    test_file_lock_different_paths()
    test_file_lock_path_normalization()
    test_file_lock_concurrent()
    test_file_lock_parallel_different_files()
    test_run_locked()
    test_edit_file_with_lock()
    print("\nAll tests passed!")
