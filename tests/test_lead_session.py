"""LeadSession 常驻 daemon 线程测试。

覆盖 issue #13 的测试接缝：
- 接缝 3：idle→work 转换（submit_input / inbox 唤醒）
- 接缝 4：协作式停止（stop_event 后跑完当前轮退出）
- 接缝 6：history_snapshot 只读快照
"""
import json
import queue
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock
from unittest.mock import MagicMock, patch

from my_novel_agent.lead_session import LeadSession
from my_novel_agent.task_messaging import MessageBus


class TestLeadSessionIdleWork(unittest.TestCase):
    """接缝 3：idle→work 转换。"""

    def _make_session(self, tmp_inbox, agent_loop_fn=None):
        bus = MessageBus.__new__(MessageBus)
        bus._wake_events = {}
        bus._reply_lock = threading.Lock()
        bus._pending_replies = {}
        bus._reply_results = {}
        bus._reply_targets = {}
        bus._incoming_pending = {}
        session = LeadSession(bus, history=[])
        if agent_loop_fn:
            session._agent_loop_fn = agent_loop_fn
        return session, bus

    def test_submit_input_triggers_agent_loop(self):
        calls = []
        def fake_loop(history, turn_query=""):
            calls.append(turn_query)
        session, bus = self._make_session(None, fake_loop)
        session.start()
        session.submit_input("写第三章")
        time.sleep(0.3)
        session.stop(timeout=5)
        self.assertEqual(1, len(calls))
        self.assertEqual("写第三章", calls[0])

    def test_submit_input_appends_to_history(self):
        def fake_loop(history, turn_query=""):
            pass
        session, bus = self._make_session(None, fake_loop)
        session.start()
        session.submit_input("hello")
        time.sleep(0.3)
        session.stop(timeout=5)
        user_msgs = [m for m in session._history if m.get("role") == "user"]
        self.assertTrue(any("hello" in str(m.get("content", "")) for m in user_msgs))

    def test_inbox_wakeup_triggers_agent_loop(self):
        calls = []
        def fake_loop(history, turn_query=""):
            calls.append(turn_query)
        session, bus = self._make_session(None, fake_loop)
        tmp = Path(tempfile.mkdtemp())
        with patch("my_novel_agent.novel_agent.INBOX_DIR", tmp):
            session.start()
            bus.send("writer_agent", "lead_agent", "任务完成")
            time.sleep(0.5)
            session.stop(timeout=5)
        self.assertTrue(len(calls) >= 1)

    def test_no_input_stays_idle(self):
        calls = []
        def fake_loop(history, turn_query=""):
            calls.append(turn_query)
        session, bus = self._make_session(None, fake_loop)
        session.start()
        time.sleep(0.3)
        session.stop(timeout=5)
        self.assertEqual(0, len(calls))


class TestLeadSessionCooperativeStop(unittest.TestCase):
    """接缝 4：协作式停止。"""

    def test_stop_during_idle_exits_promptly(self):
        session = LeadSession.__new__(LeadSession)
        bus = MessageBus.__new__(MessageBus)
        bus._wake_events = {}
        bus._reply_lock = threading.Lock()
        bus._pending_replies = {}
        bus._reply_results = {}
        bus._reply_targets = {}
        bus._incoming_pending = {}
        session._bus = bus
        session._input_queue = queue.Queue()
        session._stop_event = threading.Event()
        session._wake_event = bus.get_wake_event("lead_agent")
        session._history = []
        session._history_snapshot = []
        session._agent_loop_fn = lambda h, turn_query="": None
        session._thread = threading.Thread(target=session._run, daemon=True)
        session._thread.start()
        time.sleep(0.1)
        session.stop(timeout=5)
        self.assertFalse(session._thread.is_alive())

    def test_stop_during_work_finishes_current_round(self):
        round_finished = threading.Event()
        def slow_loop(history, turn_query=""):
            time.sleep(0.3)
            round_finished.set()
        bus = MessageBus.__new__(MessageBus)
        bus._wake_events = {}
        bus._reply_lock = threading.Lock()
        bus._pending_replies = {}
        bus._reply_results = {}
        bus._reply_targets = {}
        bus._incoming_pending = {}
        session = LeadSession(bus, history=[])
        session._agent_loop_fn = slow_loop
        session.start()
        session.submit_input("trigger")
        time.sleep(0.1)  # let work phase start
        session.stop(timeout=5)
        self.assertTrue(round_finished.is_set())
        self.assertFalse(session._thread.is_alive())


class TestLeadSessionHistorySnapshot(unittest.TestCase):
    """接缝 6：history_snapshot 只读快照。"""

    def test_snapshot_updated_after_round(self):
        def fake_loop(history, turn_query=""):
            history.append({"role": "assistant", "content": "response"})
        bus = MessageBus.__new__(MessageBus)
        bus._wake_events = {}
        bus._reply_lock = threading.Lock()
        bus._pending_replies = {}
        bus._reply_results = {}
        bus._reply_targets = {}
        bus._incoming_pending = {}
        session = LeadSession(bus, history=[])
        session._agent_loop_fn = fake_loop
        session.start()
        session.submit_input("hello")
        time.sleep(0.3)
        session.stop(timeout=5)
        snap = session.history_snapshot
        self.assertTrue(len(snap) >= 1)
        self.assertEqual("response", snap[-1].get("content"))

    def test_snapshot_is_copy_not_reference(self):
        bus = MessageBus.__new__(MessageBus)
        bus._wake_events = {}
        bus._reply_lock = threading.Lock()
        bus._pending_replies = {}
        bus._reply_results = {}
        bus._reply_targets = {}
        bus._incoming_pending = {}
        session = LeadSession(bus, history=[{"role": "user", "content": "x"}])
        session._history_snapshot = list(session._history)
        snap = session.history_snapshot
        snap.append({"role": "assistant", "content": "injected"})
        self.assertEqual(1, len(session._history_snapshot))

    def test_snapshot_capped_at_20(self):
        def fake_loop(history, turn_query=""):
            for i in range(25):
                history.append({"role": "assistant", "content": f"msg-{i}"})
        bus = MessageBus.__new__(MessageBus)
        bus._wake_events = {}
        bus._reply_lock = threading.Lock()
        bus._pending_replies = {}
        bus._reply_results = {}
        bus._reply_targets = {}
        bus._incoming_pending = {}
        session = LeadSession(bus, history=[])
        session._agent_loop_fn = fake_loop
        session.start()
        session.submit_input("go")
        time.sleep(0.3)
        session.stop(timeout=5)
        self.assertLessEqual(len(session.history_snapshot), 20)


if __name__ == "__main__":
    unittest.main()
