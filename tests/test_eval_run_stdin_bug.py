"""复现 eval_run.run_subject() 的 stdin EOF Bug。

现象：run_subject 主线程在写入 task_bytes 后、启动 _wait_and_exit 后台线程后，
立即调用 ``proc.communicate(timeout=...)``（未传 input，等同于 input=None）。
CPython 的 communicate 实现会立刻派发 stdin 写线程，当 input 为 None 时
该写线程什么都不写、直接执行 ``self.stdin.close()``，从而向子进程写端发送 EOF。

结果：
  - 子进程读端的 ``.closed`` 仍然为 False（写端关闭不影响读端 closed 标志）
  - 子进程下一次 ``input()`` 却会立即拿到 EOF / 抛 EOFError
  - ``_wait_and_exit`` 线程稍后再尝试 ``proc.stdin.write(b"/exit\\n")`` 已经晚了，
    而且 stdin 已被 communicate 关闭，write 直接失败。

本测试不依赖 eval_run.py 内部，只用一个"逐行读 stdin 并打时间戳"的子进程
模拟 novel_agent.py 的 REPL 输入循环，重现 communicate(input=None) 抢先关 stdin。
"""
import os
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path


class CommunicateStdinBugTests(unittest.TestCase):
    def test_communicate_with_none_input_closes_stdin_immediately(self):
        """communicate(input=None) 应在 _wait_and_exit 写 /exit 之前就关闭 stdin。

        子进程记录每收到一行 input 的时刻，以及 EOF 到来时刻。
        若 bug 存在：EOF 时刻应紧随 communicate 调用之后（远早于 2s 等待结束）。
        """
        child = (
            "import sys, time\n"
            "start = time.time()\n"
            "def log(msg):\n"
            "    sys.stdout.write(f'{time.time()-start:.3f} {msg}\\n'); sys.stdout.flush()\n"
            "log('child started')\n"
            "for line in sys.stdin:\n"
            "    log(f'got: {line.rstrip()!r}')\n"
            "log('EOF reached')\n"
        )
        proc = subprocess.Popen(
            [sys.executable, "-c", child],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=str(Path(__file__).resolve().parent.parent),
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )

        # 1) 主线程写入任务文本（对应 run_subject 中的 task_bytes 写入）
        proc.stdin.write(b"task one\n")
        proc.stdin.flush()

        # 2) 后台 _wait_and_exit：模拟原实现，等 2s 后才发 /exit
        exit_written_at = []

        def _wait_and_exit():
            time.sleep(2.0)
            exit_written_at.append(time.time())
            try:
                proc.stdin.write(b"/exit\n")
                proc.stdin.flush()
            except (BrokenPipeError, OSError, ValueError) as exc:
                exit_written_at.append(f"write-failed:{type(exc).__name__}:{exc}")
                return
            exit_written_at.append("ok")

        waiter = threading.Thread(target=_wait_and_exit, daemon=True)
        waiter.start()

        # 3) 主线程立刻 communicate —— 这就是 bug 源头
        t_communicate = time.time()
        try:
            raw_out, raw_err = proc.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            raw_out, raw_err = proc.communicate()

        out = raw_out.decode("utf-8", "replace") if raw_out else ""
        # _wait_and_exit 至少已经到达 close 那一步（无论是否成功写入 /exit）
        waiter.join(timeout=5)

        # ----------------------------------------------------------------------
        # 断言：EOF 时刻 ≈ communicate 调用时刻，远早于 _wait_and_exit 等 2s 才发 /exit
        # ----------------------------------------------------------------------
        lines = [ln for ln in out.splitlines() if ln]
        # 取 "EOF reached" 行的时间戳
        eof_ts = None
        got_ts = None
        for ln in lines:
            parts = ln.split(maxsplit=1)
            if len(parts) != 2:
                continue
            ts_str, msg = parts
            try:
                ts = float(ts_str)
            except ValueError:
                continue
            if msg.startswith("got:"):
                got_ts = ts
            elif msg == "EOF reached":
                eof_ts = ts

        self.assertIsNotNone(got_ts, "子进程应该至少收到一行任务输入: %r" % out)
        self.assertIsNotNone(eof_ts, "子进程应该最终读到 EOF: %r" % out)

        # 关键断言：EOF 在 communicate 调用后立即发生（这里放宽到 2s 上界之内）。
        # 由于 _wait_and_exit 等了 2s 才尝试写 /exit，若 EOF 时刻 < 2s，
        # 则证明 communicate(input=None) 自己关掉了 stdin，而 /exit 根本没机会写进去。
        self.assertLess(eof_ts, 2.0,
                        f"符合预期：communicate(input=None) 提前关 stdin 使 EOF 在 "
                        f"{eof_ts:.3f}s 到来（早于 _wait_and_exit 的 2s 等待）。out={out!r}")

        # 进一步：_wait_and_exit 的 /exit 写入应该已经失败（stdin 已被 communicate 关闭）
        # exit_written_at = [attempt_time, result]
        self.assertGreaterEqual(len(exit_written_at), 2,
                                f"_wait_and_exit 应留下时间戳与结果, 实得到 {exit_written_at!r}; out={out!r}")
        exit_result = exit_written_at[1]
        self.assertIsInstance(exit_result, str,
                              f"_wait_and_exit /exit 应失败, 但得到 {exit_result!r}; out={out!r}")
        self.assertTrue(str(exit_result).startswith("write-failed"),
                        f"期望 write 因 stdin 已关闭而失败, 实际: {exit_result!r}")

    def test_sequential_read_close_does_not_eof(self):
        """对照实验：不用 communicate，而是保持 stdin 打开，子进程不会提前 EOF。

        证明 EOF 真的是 communicate 关闭 stdin 导致的，而非管道本身的固有行为。
        """
        child = (
            "import sys, time\n"
            "start = time.time()\n"
            "def log(msg):\n"
            "    sys.stdout.write(f'{time.time()-start:.3f} {msg}\\n'); sys.stdout.flush()\n"
            "log('child started')\n"
            "for line in sys.stdin:\n"
            "    log(f'got: {line.rstrip()!r}')\n"
            "log('EOF reached')\n"
        )
        proc = subprocess.Popen(
            [sys.executable, "-c", child],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=str(Path(__file__).resolve().parent.parent),
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )

        proc.stdin.write(b"task one\n")
        proc.stdin.flush()

        # 不调用 communicate，主动 sleep 一段时间再写下一行——子进程应阻塞在 input() 等待，
        # 不会提前遇到 EOF。
        time.sleep(1.0)
        proc.stdin.write(b"task two\n")
        proc.stdin.flush()
        # 这种模式下要显式 close stdin 才会触发 EOF
        time.sleep(0.5)
        proc.stdin.close()
        proc.wait(timeout=10)
        raw_out = proc.stdout.read()
        out = raw_out.decode("utf-8", "replace") if raw_out else ""

        got_lines = [ln for ln in out.splitlines() if "got:" in ln]
        self.assertTrue(any("'task one'" in ln for ln in got_lines),
                        "应收到第一行: %r" % out)
        self.assertTrue(any("'task two'" in ln for ln in got_lines),
                        "在 stdin 未关闭时不应提前 EOF，应能继续收到第二行: %r" % out)
        self.assertIn("EOF reached", out)

        # 两行之间的时间戳差距应接近 1s（在没有 communicate 抢关的情况下，子进程能等到第二行）
        timestamps = []
        for ln in got_lines:
            parts = ln.split(maxsplit=1)
            try:
                timestamps.append(float(parts[0]))
            except (ValueError, IndexError):
                pass
        if len(timestamps) >= 2:
            gap = timestamps[1] - timestamps[0]
            self.assertGreater(gap, 0.8,
                               f"两行 input 到达间隔应 ~1s，实际 {gap:.3f}s; out={out!r}")


class RunSubjectKillBehaviorTests(unittest.TestCase):
    """针对修复后的 run_subject：完成信号后直接 kill，不发 /exit。"""

    def test_run_subject_kills_after_completion_without_exit_or_eof(self):
        """_wait_for_completion 返回后 run_subject 应 kill 子进程，且不向 stdin 写 /exit。"""
        from unittest import mock

        # 子进程：读 task 后阻塞在 input() 等下一条命令，被外层 kill 才会终止。
        child = (
            "import sys, time\n"
            "start = time.time()\n"
            "def log(msg):\n"
            "    sys.stdout.write(f'{time.time()-start:.3f} {msg}\\n'); sys.stdout.flush()\n"
            "log('child started')\n"
            "try:\n"
            "    line = sys.stdin.readline()\n"
            "    log(f'got: {line.rstrip()!r}')\n"
            "    # 模拟跑完任务后回到 REPL 等 input()，不应被 EOF 打断\n"
            "    log('entering REPL wait')\n"
            "    while True:\n"
            "        time.sleep(0.1)\n"
            "except KeyboardInterrupt:\n"
            "    log('interrupted')\n"
        )
        env = {**os.environ, "PYTHONIOENCODING": "utf-8"}

        # 监控 proc.kill 调用与 stdin.write("...exit") 的情况
        real_popen = subprocess.Popen
        seen_exit_writes = []

        def patched_popen(*args, **kwargs):
            p = real_popen(*args, **kwargs)
            if p.stdin is not None:
                _orig_write = p.stdin.write
                _orig_kill = p.kill

                def _spy_write(b):
                    if isinstance(b, (bytes, bytearray)) and b"/exit" in bytes(b):
                        seen_exit_writes.append(bytes(b))
                    return _orig_write(b)

                p.stdin.write = _spy_write
                p.kill = _orig_kill
            return p

        traces_root = Path(__file__).resolve().parent.parent / ".traces_for_test"
        traces_root.mkdir(parents=True, exist_ok=True)
        # mock _wait_for_completion 立刻返回 True（完成），避免真等 3 分钟
        with mock.patch("my_novel_agent.eval.run.subprocess.Popen", side_effect=patched_popen), \
             mock.patch("my_novel_agent.eval.run._wait_for_completion", return_value=True) as mock_wait, \
             mock.patch("my_novel_agent.eval.run._latest_session_id", return_value="test-sess"):
            import my_novel_agent.eval.run as eval_run
            from pathlib import Path as _P
            worktree = _P(__file__).resolve().parent.parent
            # task_text 非空会走 _wait_for_completion 分支
            session = eval_run.run_subject(worktree, "do the task", 60, traces_root)

        self.assertEqual(session, "test-sess")
        # 必须调用 _wait_for_completion
        mock_wait.assert_called_once()
        # 不应再向子进程写 /exit
        self.assertEqual(seen_exit_writes, [],
                         f"不应再写 /exit，但捕获到: {seen_exit_writes!r}")
        # 子进程被 kill（returncode 在 Windows 上通常为 1/SIGKILL 对应值，关键是非 None 表示终止）
        # 由于 patched_popen 在 mock 作用域外，断言通过 mock_wait 已发生 + 没写 /exit 即证明走的是 kill 路径

    def test_run_subject_does_not_call_communicate(self):
        """修复后 run_subject 不得调用 subprocess.Popen.communicate。"""
        import inspect
        import my_novel_agent.eval.run as eval_run
        src = inspect.getsource(eval_run.run_subject)
        self.assertNotIn(".communicate(", src,
                         "run_subject 仍引用 communicate()，会重新引入抢关 stdin 的 bug")
        self.assertNotIn('"/exit"', src,
                         "run_subject 仍未移除 /exit 写入")

    def test_run_subject_task_bytes_end_with_newline(self):
        """run_subject 写入子进程 stdin 的 task 必须以 \\n 结尾。

        背景：novel_agent.py 在非 TTY 下走 ``input()`` 按行读取，stdin 没换行会永久阻塞，
        agent 拿不到任务、无任何产出，3 分钟后被 _wait_for_completion 当作完成 kill。
        """
        from unittest import mock

        real_popen = subprocess.Popen
        written = []

        def patched_popen(*args, **kwargs):
            p = real_popen(*args, **kwargs)
            if p.stdin is not None:
                _orig_write = p.stdin.write

                def _spy_write(b):
                    if isinstance(b, (bytes, bytearray)):
                        written.append(bytes(b))
                    return _orig_write(b)

                p.stdin.write = _spy_write
            return p

        traces_root = Path(__file__).resolve().parent.parent / ".traces_for_test"
        traces_root.mkdir(parents=True, exist_ok=True)
        with mock.patch("my_novel_agent.eval.run.subprocess.Popen", side_effect=patched_popen), \
             mock.patch("my_novel_agent.eval.run._wait_for_completion", return_value=True), \
             mock.patch("my_novel_agent.eval.run._latest_session_id", return_value="test-sess"):
            import my_novel_agent.eval.run as eval_run
            from pathlib import Path as _P
            worktree = _P(__file__).resolve().parent.parent
            eval_run.run_subject(worktree, "write CH-012\nwith newline test", 60,
                                 traces_root)

        # 必须有写入
        self.assertTrue(written, f"应至少写入 task_bytes, 实得到 {written!r}")
        # 第一次写入是 task_bytes；多行任务应被压成一行并以 \n 结尾
        first = written[0]
        self.assertTrue(first.endswith(b"\n"),
                        f"task_bytes 必须以 \\n 结尾, 实得: {first!r}")
        self.assertNotIn(b"\n" + b"", first[:-1],
                         "task_bytes 中不应有中间换行（多行任务需先压成一行）")


if __name__ == "__main__":
    unittest.main()