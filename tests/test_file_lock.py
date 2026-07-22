"""测试 file_lock.py 的读写锁并发安全性"""

import threading
import time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed

from my_novel_agent.file_lock import FileLockManager, get_file_lock_manager


def test_file_lock_path_normalization():
    """测试路径规范化：同一物理路径的 read/write 共享同一个 _ReadWriteLock"""
    manager = FileLockManager()
    # 通过 _get_or_create 间接验证
    lock1 = manager._get_or_create("/tmp/test.txt")
    lock2 = manager._get_or_create("/tmp/../tmp/test.txt")
    assert lock1 is lock2, "规范化后相同路径应返回同一个 _ReadWriteLock"
    print("[OK] test_file_lock_path_normalization")


def test_readers_concurrent():
    """测试读读不互斥：多个 reader 可以同时执行"""
    manager = FileLockManager()
    barrier = threading.Barrier(3, timeout=2.0)
    started = []
    finished = []

    def reader(reader_id):
        def work():
            started.append(reader_id)
            barrier.wait()  # 如果读读不互斥，3 个 reader 都能到达这里
            time.sleep(0.05)
            finished.append(reader_id)
            return reader_id
        return manager.run_read_locked("/tmp/test.txt", work)

    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = [pool.submit(reader, i) for i in range(3)]
        for f in as_completed(futures):
            f.result()

    assert len(finished) == 3, f"3 个 reader 应该全部完成，实际完成 {len(finished)}"
    print("[OK] test_readers_concurrent")


def test_read_write_exclusive():
    """测试读写互斥：writer 持有写锁时 reader 被阻塞，writer 释放后 reader 才执行"""
    manager = FileLockManager()
    order = []
    lock = threading.Lock()

    def log(msg):
        with lock:
            order.append(msg)

    writer_done = threading.Event()

    def writer():
        def work():
            log("write-start")
            time.sleep(0.1)  # 持有写锁一段时间
            log("write-end")
        manager.run_write_locked("/tmp/test.txt", work)
        writer_done.set()

    def reader():
        writer_done.wait(timeout=2.0)  # 等 writer 拿到写锁并完成
        time.sleep(0.01)  # 给一点时间确保 writer 释放了锁
        def work():
            log("read-start")
            time.sleep(0.01)
            log("read-end")
        manager.run_read_locked("/tmp/test.txt", work)

    t_write = threading.Thread(target=writer)
    t_read = threading.Thread(target=reader)
    t_write.start()
    t_read.start()
    t_write.join(timeout=3.0)
    t_read.join(timeout=3.0)

    ws = order.index("write-start")
    we = order.index("write-end")
    rs = order.index("read-start")
    re_idx = order.index("read-end")
    # writer 完全在 reader 之前
    assert we < rs, f"writer 应在 reader 之前完成，执行顺序: {order}"
    print("[OK] test_read_write_exclusive")


def test_writers_exclusive():
    """测试写写互斥：两个 writer 不能同时执行"""
    manager = FileLockManager()
    order = []
    lock = threading.Lock()

    def log(msg):
        with lock:
            order.append(msg)

    def writer(writer_id):
        def work():
            log(f"start-{writer_id}")
            time.sleep(0.05)
            log(f"end-{writer_id}")
        manager.run_write_locked("/tmp/test.txt", work)

    threads = [threading.Thread(target=writer, args=(i,)) for i in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    for i in range(3):
        s = order.index(f"start-{i}")
        e = order.index(f"end-{i}")
        between = order[s + 1:e]
        assert not any(x.startswith("start-") for x in between), \
            f"Writer {i} 被其他 writer 打断: {order}"
    print("[OK] test_writers_exclusive")


def test_different_files_parallel():
    """测试不同路径可以完全并行"""
    manager = FileLockManager()
    results = []
    barrier = threading.Barrier(2, timeout=1.0)

    def worker(file_path, worker_id):
        def work():
            barrier.wait(timeout=1.0)
            results.append(worker_id)
        manager.run_write_locked(file_path, work)

    threads = [
        threading.Thread(target=worker, args=("/tmp/a.txt", 1)),
        threading.Thread(target=worker, args=("/tmp/b.txt", 2)),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(results) == 2, f"不同文件应能并行，但只完成了 {len(results)} 个"
    print("[OK] test_different_files_parallel")


def test_run_read_locked():
    """测试 run_read_locked 返回函数结果"""
    manager = FileLockManager()
    result = manager.run_read_locked("/tmp/test.txt", lambda: 42)
    assert result == 42, f"应返回 42，得到 {result}"
    print("[OK] test_run_read_locked")


def test_run_write_locked():
    """测试 run_write_locked 返回函数结果"""
    manager = FileLockManager()
    result = manager.run_write_locked("/tmp/test.txt", lambda: 99)
    assert result == 99, f"应返回 99，得到 {result}"
    print("[OK] test_run_write_locked")


def test_write_lock_on_exception():
    """测试写锁在异常后仍能正确释放"""
    manager = FileLockManager()

    def bad_work():
        raise ValueError("boom")

    try:
        manager.run_write_locked("/tmp/test.txt", bad_work)
    except ValueError:
        pass

    # 锁应该已释放，可以再次获取
    result = manager.run_write_locked("/tmp/test.txt", lambda: "ok")
    assert result == "ok", "写锁在异常后应已释放"
    print("[OK] test_write_lock_on_exception")


def test_edit_file_with_lock():
    """测试 edit_file 使用文件锁"""
    import tempfile
    import os
    from my_novel_agent.edit_tool import edit_file

    with tempfile.NamedTemporaryFile(mode="w", suffix=".txt", delete=False, encoding="utf-8") as f:
        f.write("Hello World\n")
        temp_path = f.name

    try:
        results = []
        def edit_worker(i):
            result = edit_file(temp_path, "Hello", f"Hello-{i}")
            results.append(result)

        with ThreadPoolExecutor(max_workers=3) as executor:
            futures = [executor.submit(edit_worker, i) for i in range(3)]
            for f in as_completed(futures):
                f.result()

        content = Path(temp_path).read_text(encoding="utf-8")
        assert "Hello-" in content, f"文件应被编辑，但内容是: {content}"
        print("[OK] test_edit_file_with_lock")
    finally:
        os.unlink(temp_path)


if __name__ == "__main__":
    test_file_lock_path_normalization()
    test_readers_concurrent()
    test_read_write_exclusive()
    test_writers_exclusive()
    test_different_files_parallel()
    test_run_read_locked()
    test_run_write_locked()
    test_write_lock_on_exception()
    test_edit_file_with_lock()
    print("\nAll tests passed!")
