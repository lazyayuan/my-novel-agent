"""Tests for MessageBus blocking send, reply_to, and guard mechanisms."""
import json
import threading
import time
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


class TestMessageBusMsgId(unittest.TestCase):
    """send() 自动注入 _msg_id 并返回新格式字符串。"""

    def test_send_returns_msg_id_in_result(self):
        from my_novel_agent.novel_agent import MessageBus
        bus = MessageBus()
        tmp = Path(tempfile.mkdtemp())
        with patch("my_novel_agent.novel_agent.INBOX_DIR", tmp):
            result = bus.send("lead", "writer_agent", "hello")
        self.assertIn("[msg_id=", result)
        self.assertTrue(result.startswith("Sent message to writer_agent"))

    def test_send_injects_msg_id_in_message(self):
        from my_novel_agent.novel_agent import MessageBus
        bus = MessageBus()
        tmp = Path(tempfile.mkdtemp())
        with patch("my_novel_agent.novel_agent.INBOX_DIR", tmp):
            bus.send("lead", "writer_agent", "hello")
        lines = (tmp / "writer_agent.jsonl").read_text().strip().splitlines()
        msg = json.loads(lines[-1])
        self.assertIn("_msg_id", msg)
        self.assertEqual(len(msg["_msg_id"]), 12)


class TestMessageBusReplyTo(unittest.TestCase):
    """send() 检测 reply_to 并唤醒等待方。"""

    def test_reply_to_wakes_waiting_event(self):
        from my_novel_agent.novel_agent import MessageBus
        bus = MessageBus()
        tmp = Path(tempfile.mkdtemp())
        with patch("my_novel_agent.novel_agent.INBOX_DIR", tmp):
            # 模拟 writer_agent 发送 blocking 消息
            result = bus.send("writer_agent", "graph_agent", "查询角色关系")
            msg_id = result.split("[msg_id=")[-1].rstrip("]")
            event = threading.Event()
            with bus._reply_lock:
                bus._pending_replies[msg_id] = event

            # 模拟 graph_agent 回复（带 reply_to）
            bus.send("graph_agent", "writer_agent", "查询结果",
                     extra={"reply_to": msg_id})

            # event 应该被唤醒
            self.assertTrue(event.wait(timeout=1))
            self.assertIn(msg_id, bus._reply_results)


class TestMessageBusSendBlocking(unittest.TestCase):
    """send_blocking() 阻塞等待回复。"""

    def test_send_blocking_returns_reply(self):
        from my_novel_agent.novel_agent import MessageBus
        bus = MessageBus()
        tmp = Path(tempfile.mkdtemp())
        results = {}

        def sender():
            with patch("my_novel_agent.novel_agent.INBOX_DIR", tmp):
                reply = bus.send_blocking("writer", "graph", "查询", timeout=5)
                results["reply"] = reply

        def replier():
            time.sleep(0.2)  # 等 sender 先发
            with patch("my_novel_agent.novel_agent.INBOX_DIR", tmp):
                # 读取 writer 发的消息获取 msg_id
                inbox = bus.peek_inbox("graph")
                if inbox:
                    msg_id = inbox[-1].get("_msg_id", "")
                    bus.send("graph", "writer", "结果", extra={"reply_to": msg_id})

        t1 = threading.Thread(target=sender)
        t2 = threading.Thread(target=replier)
        t1.start(); t2.start()
        t1.join(timeout=10); t2.join(timeout=10)

        self.assertIn("reply", results)
        self.assertIn("content", results["reply"])
        self.assertEqual(results["reply"]["content"], "结果")

    def test_send_blocking_timeout(self):
        from my_novel_agent.novel_agent import MessageBus
        bus = MessageBus()
        tmp = Path(tempfile.mkdtemp())
        with patch("my_novel_agent.novel_agent.INBOX_DIR", tmp):
            reply = bus.send_blocking("writer", "graph", "查询", timeout=0.5)
        self.assertIn("error", reply)
        self.assertIn("Timeout", reply["error"])
        self.assertIn("msg_id", reply)


class TestReplyTarget(unittest.TestCase):
    """set_reply_target / get_reply_target / clear_reply_target 上下文管理。"""

    def test_set_and_get_reply_target(self):
        from my_novel_agent.novel_agent import MessageBus
        bus = MessageBus()
        bus.set_reply_target("graph_agent", "abc123")
        self.assertEqual(bus.get_reply_target("graph_agent"), "abc123")

    def test_get_reply_target_returns_none_if_not_set(self):
        from my_novel_agent.novel_agent import MessageBus
        bus = MessageBus()
        self.assertIsNone(bus.get_reply_target("nonexistent"))

    def test_clear_reply_target(self):
        from my_novel_agent.novel_agent import MessageBus
        bus = MessageBus()
        bus.set_reply_target("graph_agent", "abc123")
        bus.clear_reply_target("graph_agent")
        self.assertIsNone(bus.get_reply_target("graph_agent"))


class TestSendMessageToolSchema(unittest.TestCase):
    def test_send_message_schema_has_blocking(self):
        from my_novel_agent.novel_agent import TOOLS
        sm = next(t for t in TOOLS if t["name"] == "send_message")
        props = sm["input_schema"]["properties"]
        self.assertIn("blocking", props)
        self.assertEqual(props["blocking"]["type"], "boolean")
        self.assertNotIn("timeout", props)


class TestPendingIncomingTracking(unittest.TestCase):
    """MessageBus 追踪未回复的 incoming 消息。"""

    def test_add_pending_incoming(self):
        from my_novel_agent.novel_agent import MessageBus
        bus = MessageBus()
        bus.add_pending_incoming("writer_agent", "msg001", "graph_agent")
        unreplied = bus.get_unreplied("writer_agent")
        self.assertEqual(len(unreplied), 1)
        self.assertEqual(unreplied[0][:2], ("msg001", "graph_agent"))

    def test_add_multiple_pending(self):
        from my_novel_agent.novel_agent import MessageBus
        bus = MessageBus()
        bus.add_pending_incoming("writer_agent", "msg001", "graph_agent")
        bus.add_pending_incoming("writer_agent", "msg002", "lead_agent")
        unreplied = bus.get_unreplied("writer_agent")
        self.assertEqual(len(unreplied), 2)

    def test_mark_replied_from_send_removes_matching(self):
        from my_novel_agent.novel_agent import MessageBus
        bus = MessageBus()
        bus.add_pending_incoming("writer_agent", "msg001", "graph_agent")
        bus.mark_replied_from_send("writer_agent", "graph_agent")
        unreplied = bus.get_unreplied("writer_agent")
        self.assertEqual(len(unreplied), 0)

    def test_mark_replied_removes_first_match_only(self):
        from my_novel_agent.novel_agent import MessageBus
        bus = MessageBus()
        bus.add_pending_incoming("writer_agent", "msg001", "graph_agent")
        bus.add_pending_incoming("writer_agent", "msg002", "graph_agent")
        bus.mark_replied_from_send("writer_agent", "graph_agent")
        unreplied = bus.get_unreplied("writer_agent")
        self.assertEqual(len(unreplied), 1)
        self.assertEqual(unreplied[0][0], "msg002")

    def test_mark_replied_no_match_does_nothing(self):
        from my_novel_agent.novel_agent import MessageBus
        bus = MessageBus()
        bus.add_pending_incoming("writer_agent", "msg001", "graph_agent")
        bus.mark_replied_from_send("writer_agent", "lead_agent")
        unreplied = bus.get_unreplied("writer_agent")
        self.assertEqual(len(unreplied), 1)

    def test_mark_replied_empty_pending(self):
        from my_novel_agent.novel_agent import MessageBus
        bus = MessageBus()
        bus.mark_replied_from_send("writer_agent", "graph_agent")
        unreplied = bus.get_unreplied("writer_agent")
        self.assertEqual(len(unreplied), 0)

    def test_get_unreplied_empty(self):
        from my_novel_agent.novel_agent import MessageBus
        bus = MessageBus()
        self.assertEqual(bus.get_unreplied("nonexistent"), [])

    def test_clear_unreplied(self):
        from my_novel_agent.novel_agent import MessageBus
        bus = MessageBus()
        bus.add_pending_incoming("writer_agent", "msg001", "graph_agent")
        bus.add_pending_incoming("writer_agent", "msg002", "lead_agent")
        bus.clear_unreplied("writer_agent")
        self.assertEqual(bus.get_unreplied("writer_agent"), [])

    def test_different_teammates_independent(self):
        from my_novel_agent.novel_agent import MessageBus
        bus = MessageBus()
        bus.add_pending_incoming("writer_agent", "msg001", "graph_agent")
        bus.add_pending_incoming("plan_agent", "msg002", "lead_agent")
        self.assertEqual(len(bus.get_unreplied("writer_agent")), 1)
        self.assertEqual(len(bus.get_unreplied("plan_agent")), 1)
        bus.mark_replied_from_send("writer_agent", "graph_agent")
        self.assertEqual(len(bus.get_unreplied("writer_agent")), 0)
        self.assertEqual(len(bus.get_unreplied("plan_agent")), 1)


class TestBuildReplyReminder(unittest.TestCase):
    """build_reply_reminder 构造提醒文本和自动兜底文本。"""

    def test_reminder_text(self):
        from my_novel_agent.novel_agent import build_reply_reminder
        pending = [("msg001", "graph_agent")]
        text = build_reply_reminder(pending, is_final=False)
        self.assertIn("graph_agent", text)
        self.assertIn("msg001", text)
        self.assertNotIn("auto_reply", text.lower())

    def test_reminder_text_multiple(self):
        from my_novel_agent.novel_agent import build_reply_reminder
        pending = [("msg001", "graph_agent"), ("msg002", "lead_agent")]
        text = build_reply_reminder(pending, is_final=False)
        self.assertIn("graph_agent", text)
        self.assertIn("lead_agent", text)

    def test_final_reminder_is_auto_reply(self):
        from my_novel_agent.novel_agent import build_reply_reminder
        pending = [("msg001", "graph_agent")]
        text = build_reply_reminder(pending, is_final=True)
        self.assertIn("graph_agent", text)

    def test_auto_reply_content_format(self):
        from my_novel_agent.novel_agent import build_auto_reply_content
        content = build_auto_reply_content("查询角色关系")
        self.assertIn("查询角色关系", content)


class TestTaskGuard(unittest.TestCase):
    """TaskGuard: 检测 teammate 拥有的 in_progress 任务并提醒完成。"""

    def _make_task(self, task_dir, task_id, subject, status, owner="", blocked_by=None):
        task = {"id": task_id, "subject": subject, "context": "ctx",
                "status": status, "owner": owner, "blockedBy": blocked_by or []}
        (task_dir / f"task_{task_id}.json").write_text(
            json.dumps(task, ensure_ascii=False, indent=2), encoding="utf-8")
        return task

    def test_find_in_progress_by_owner(self):
        from my_novel_agent.novel_agent import TaskManager
        tmp = Path(tempfile.mkdtemp())
        mgr = TaskManager()
        self._make_task(tmp, 1, "写大纲", "in_progress", owner="writer_agent")
        self._make_task(tmp, 2, "查图谱", "pending", owner="writer_agent")
        self._make_task(tmp, 3, "别的任务", "in_progress", owner="plan_agent")
        with patch("my_novel_agent.novel_agent.TASKS_DIR", tmp):
            result = mgr.find_in_progress_by_owner("writer_agent")
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["id"], 1)

    def test_find_in_progress_by_owner_empty(self):
        from my_novel_agent.novel_agent import TaskManager
        tmp = Path(tempfile.mkdtemp())
        mgr = TaskManager()
        self._make_task(tmp, 1, "写大纲", "pending", owner="writer_agent")
        with patch("my_novel_agent.novel_agent.TASKS_DIR", tmp):
            result = mgr.find_in_progress_by_owner("writer_agent")
        self.assertEqual(len(result), 0)

    def test_find_in_progress_no_owner_match(self):
        from my_novel_agent.novel_agent import TaskManager
        tmp = Path(tempfile.mkdtemp())
        mgr = TaskManager()
        self._make_task(tmp, 1, "写大纲", "in_progress", owner="plan_agent")
        with patch("my_novel_agent.novel_agent.TASKS_DIR", tmp):
            result = mgr.find_in_progress_by_owner("writer_agent")
        self.assertEqual(len(result), 0)

    def test_find_in_progress_skips_corrupt_task_files(self):
        from my_novel_agent.novel_agent import TaskManager
        tmp = Path(tempfile.mkdtemp())
        mgr = TaskManager()
        self._make_task(tmp, 1, "写大纲", "in_progress", owner="writer_agent")
        (tmp / "task_2.json").write_text("", encoding="utf-8")
        with patch("my_novel_agent.novel_agent.TASKS_DIR", tmp):
            result = mgr.find_in_progress_by_owner("writer_agent")
        self.assertEqual(1, len(result))
        self.assertEqual(1, result[0]["id"])

    def test_build_task_completion_reminder(self):
        from my_novel_agent.novel_agent import build_task_completion_reminder
        tasks = [{"id": 1, "subject": "写 CH-001"}]
        text = build_task_completion_reminder(tasks)
        self.assertIn("CH-001", text)
        self.assertIn("task_update", text)
        self.assertIn("#1", text)

    def test_build_task_completion_reminder_multiple(self):
        from my_novel_agent.novel_agent import build_task_completion_reminder
        tasks = [{"id": 1, "subject": "写 CH-001"}, {"id": 3, "subject": "查图谱"}]
        text = build_task_completion_reminder(tasks)
        self.assertIn("CH-001", text)
        self.assertIn("查图谱", text)

    def test_build_task_auto_complete_content(self):
        from my_novel_agent.novel_agent import build_task_auto_complete_content
        text = build_task_auto_complete_content(1, "写 CH-001")
        self.assertIn("#1", text)
        self.assertIn("CH-001", text)


class TestReplyMessageType(unittest.TestCase):
    """reply 类型消息不记录 pending，避免死循环。"""

    def test_reply_type_not_recorded_as_pending(self):
        from my_novel_agent.novel_agent import MessageBus
        bus = MessageBus()
        # 普通消息记录 pending
        bus.add_pending_incoming("writer_agent", "msg001", "graph_agent", "query", "message")
        self.assertEqual(len(bus.get_unreplied("writer_agent")), 1)
        # reply 类型不记录 pending
        bus.add_pending_incoming("writer_agent", "msg002", "graph_agent", "response", "reply")
        self.assertEqual(len(bus.get_unreplied("writer_agent")), 1)  # 仍然是 1

    def test_reply_type_with_reply_to_not_recorded(self):
        from my_novel_agent.novel_agent import MessageBus
        bus = MessageBus()
        # 带 reply_to 的消息不记录 pending
        bus.add_pending_incoming("writer_agent", "msg002", "graph_agent", "response", "reply")
        self.assertEqual(len(bus.get_unreplied("writer_agent")), 0)

    def test_message_type_recorded_as_pending(self):
        from my_novel_agent.novel_agent import MessageBus
        bus = MessageBus()
        # 默认 msg_type="message" 记录 pending
        bus.add_pending_incoming("writer_agent", "msg001", "graph_agent", "query")
        self.assertEqual(len(bus.get_unreplied("writer_agent")), 1)

    def test_multiple_messages_only_non_reply_pending(self):
        from my_novel_agent.novel_agent import MessageBus
        bus = MessageBus()
        bus.add_pending_incoming("writer_agent", "msg001", "graph_agent", "query1", "message")
        bus.add_pending_incoming("writer_agent", "msg002", "lead_agent", "reply1", "reply")
        bus.add_pending_incoming("writer_agent", "msg003", "graph_agent", "query2", "message")
        unreplied = bus.get_unreplied("writer_agent")
        self.assertEqual(len(unreplied), 2)
        self.assertEqual(unreplied[0][0], "msg001")
        self.assertEqual(unreplied[1][0], "msg003")


class TestReplyTargetQueue(unittest.TestCase):
    """reply_targets 队列行为测试。"""

    def test_set_and_get_reply_target_fifo(self):
        from my_novel_agent.novel_agent import MessageBus
        bus = MessageBus()
        bus.set_reply_target("writer_agent", "msg001")
        bus.set_reply_target("writer_agent", "msg002")
        bus.set_reply_target("writer_agent", "msg003")
        # FIFO 顺序
        self.assertEqual(bus.get_reply_target("writer_agent"), "msg001")
        self.assertEqual(bus.get_reply_target("writer_agent"), "msg002")
        self.assertEqual(bus.get_reply_target("writer_agent"), "msg003")
        self.assertIsNone(bus.get_reply_target("writer_agent"))

    def test_get_reply_target_returns_none_when_empty(self):
        from my_novel_agent.novel_agent import MessageBus
        bus = MessageBus()
        self.assertIsNone(bus.get_reply_target("writer_agent"))

    def test_clear_reply_target_clears_queue(self):
        from my_novel_agent.novel_agent import MessageBus
        bus = MessageBus()
        bus.set_reply_target("writer_agent", "msg001")
        bus.set_reply_target("writer_agent", "msg002")
        bus.clear_reply_target("writer_agent")
        self.assertIsNone(bus.get_reply_target("writer_agent"))

    def test_different_teammates_have_separate_queues(self):
        from my_novel_agent.novel_agent import MessageBus
        bus = MessageBus()
        bus.set_reply_target("writer_agent", "msg001")
        bus.set_reply_target("plan_agent", "msg002")
        self.assertEqual(bus.get_reply_target("writer_agent"), "msg001")
        self.assertEqual(bus.get_reply_target("plan_agent"), "msg002")


class TestPerAgentWakeEvent(unittest.TestCase):
    """per-agent wake event：get_wake_event / wake / send 触发。"""

    def test_get_wake_event_returns_event(self):
        from my_novel_agent.novel_agent import MessageBus
        bus = MessageBus()
        evt = bus.get_wake_event("writer_agent")
        self.assertIsInstance(evt, threading.Event)

    def test_get_wake_event_same_instance(self):
        from my_novel_agent.novel_agent import MessageBus
        bus = MessageBus()
        evt1 = bus.get_wake_event("writer_agent")
        evt2 = bus.get_wake_event("writer_agent")
        self.assertIs(evt1, evt2)

    def test_get_wake_event_different_agents(self):
        from my_novel_agent.novel_agent import MessageBus
        bus = MessageBus()
        evt_w = bus.get_wake_event("writer_agent")
        evt_p = bus.get_wake_event("plan_agent")
        self.assertIsNot(evt_w, evt_p)

    def test_wake_sets_event(self):
        from my_novel_agent.novel_agent import MessageBus
        bus = MessageBus()
        evt = bus.get_wake_event("graph_agent")
        self.assertFalse(evt.is_set())
        bus.wake("graph_agent")
        self.assertTrue(evt.is_set())

    def test_send_wakes_target_agent(self):
        from my_novel_agent.novel_agent import MessageBus
        bus = MessageBus()
        tmp = Path(tempfile.mkdtemp())
        evt = bus.get_wake_event("writer_agent")
        with patch("my_novel_agent.novel_agent.INBOX_DIR", tmp):
            bus.send("lead", "writer_agent", "hello")
        self.assertTrue(evt.is_set())

    def test_send_does_not_wake_other_agents(self):
        from my_novel_agent.novel_agent import MessageBus
        bus = MessageBus()
        tmp = Path(tempfile.mkdtemp())
        evt_other = bus.get_wake_event("plan_agent")
        with patch("my_novel_agent.novel_agent.INBOX_DIR", tmp):
            bus.send("lead", "writer_agent", "hello")
        self.assertFalse(evt_other.is_set())


if __name__ == "__main__":
    unittest.main()
