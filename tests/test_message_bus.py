"""Tests for MessageBus blocking send and reply_to mechanism."""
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
        from s_full import MessageBus
        bus = MessageBus()
        tmp = Path(tempfile.mkdtemp())
        with patch("s_full.INBOX_DIR", tmp):
            result = bus.send("lead", "writer_agent", "hello")
        self.assertIn("[msg_id=", result)
        self.assertTrue(result.startswith("Sent message to writer_agent"))

    def test_send_injects_msg_id_in_message(self):
        from s_full import MessageBus
        bus = MessageBus()
        tmp = Path(tempfile.mkdtemp())
        with patch("s_full.INBOX_DIR", tmp):
            bus.send("lead", "writer_agent", "hello")
        lines = (tmp / "writer_agent.jsonl").read_text().strip().splitlines()
        msg = json.loads(lines[-1])
        self.assertIn("_msg_id", msg)
        self.assertEqual(len(msg["_msg_id"]), 12)


class TestMessageBusReplyTo(unittest.TestCase):
    """send() 检测 reply_to 并唤醒等待方。"""

    def test_reply_to_wakes_waiting_event(self):
        from s_full import MessageBus
        bus = MessageBus()
        tmp = Path(tempfile.mkdtemp())
        with patch("s_full.INBOX_DIR", tmp):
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
        from s_full import MessageBus
        bus = MessageBus()
        tmp = Path(tempfile.mkdtemp())
        results = {}

        def sender():
            with patch("s_full.INBOX_DIR", tmp):
                reply = bus.send_blocking("writer", "graph", "查询", timeout=5)
                results["reply"] = reply

        def replier():
            time.sleep(0.2)  # 等 sender 先发
            with patch("s_full.INBOX_DIR", tmp):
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
        from s_full import MessageBus
        bus = MessageBus()
        tmp = Path(tempfile.mkdtemp())
        with patch("s_full.INBOX_DIR", tmp):
            reply = bus.send_blocking("writer", "graph", "查询", timeout=0.5)
        self.assertIn("error", reply)
        self.assertIn("Timeout", reply["error"])
        self.assertIn("msg_id", reply)


class TestReplyTarget(unittest.TestCase):
    """set_reply_target / get_reply_target / clear_reply_target 上下文管理。"""

    def test_set_and_get_reply_target(self):
        from s_full import MessageBus
        bus = MessageBus()
        bus.set_reply_target("graph_agent", "abc123")
        self.assertEqual(bus.get_reply_target("graph_agent"), "abc123")

    def test_get_reply_target_returns_none_if_not_set(self):
        from s_full import MessageBus
        bus = MessageBus()
        self.assertIsNone(bus.get_reply_target("nonexistent"))

    def test_clear_reply_target(self):
        from s_full import MessageBus
        bus = MessageBus()
        bus.set_reply_target("graph_agent", "abc123")
        bus.clear_reply_target("graph_agent")
        self.assertIsNone(bus.get_reply_target("graph_agent"))


class TestSendMessageToolSchema(unittest.TestCase):
    def test_send_message_schema_has_blocking(self):
        from s_full import TOOLS
        sm = next(t for t in TOOLS if t["name"] == "send_message")
        props = sm["input_schema"]["properties"]
        self.assertIn("blocking", props)
        self.assertEqual(props["blocking"]["type"], "boolean")
        self.assertIn("timeout", props)
        self.assertEqual(props["timeout"]["type"], "integer")


if __name__ == "__main__":
    unittest.main()
