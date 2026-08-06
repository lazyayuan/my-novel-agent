"""REPL 视角切换（/focus）+ token 节省回归测试。

覆盖 spec issue #10 的 5 个测试接缝：
1. ProgressReporter.set_focus / set_focus_all
2. _handle_repl_focus_command 行为
3. TodoWrite 不再向 lead 发送进度播报
4. auto-drain 循环已删除
5. 用户输入路由：focus=teammate 时走 BUS.send
"""
import inspect
import types
import unittest
from unittest import mock

from my_novel_agent import novel_agent
from my_novel_agent.repl_commands import REPL_COMMANDS


class ProgressReporterFocusTests(unittest.TestCase):
    """接缝 1：ProgressReporter.set_focus / set_focus_all。"""

    def _make_reporter(self):
        lines = []
        reporter = novel_agent.ProgressReporter(emit_fn=lines.append)
        return reporter, lines

    def test_set_focus_restricts_output_to_single_agent(self):
        reporter, lines = self._make_reporter()
        reporter.set_focus("writer_agent")

        self.assertTrue(reporter.is_agent_enabled("writer_agent"))
        self.assertFalse(reporter.is_agent_enabled("lead"))
        self.assertFalse(reporter.is_agent_enabled("plan_agent"))

        reporter.emit("writer_agent", "执行中", "写章节", "继续")
        reporter.emit("lead", "执行中", "协调", "继续")
        self.assertEqual(1, len(lines))
        self.assertIn("writer_agent", lines[0])

    def test_set_focus_all_restores_all_agents(self):
        reporter, lines = self._make_reporter()
        reporter.set_focus("graph_agent")
        reporter.set_focus_all()

        self.assertTrue(reporter.is_agent_enabled("lead"))
        self.assertTrue(reporter.is_agent_enabled("plan_agent"))
        self.assertTrue(reporter.is_agent_enabled("writer_agent"))
        self.assertTrue(reporter.is_agent_enabled("graph_agent"))

    def test_emit_tool_start_respects_focus(self):
        reporter, lines = self._make_reporter()
        reporter.set_focus("plan_agent")

        reporter.emit_tool_start("plan_agent", "bash", {"command": "ls"})
        reporter.emit_tool_start("lead", "bash", {"command": "ls"})
        self.assertEqual(1, len(lines))
        self.assertIn("plan_agent", lines[0])


class FocusCommandTests(unittest.TestCase):
    """接缝 2：_handle_repl_focus_command 行为。"""

    def setUp(self):
        self._orig_focus = novel_agent._current_focus

    def tearDown(self):
        novel_agent._current_focus = self._orig_focus

    def test_focus_no_args_shows_current(self):
        novel_agent._current_focus = "lead"
        with mock.patch.object(novel_agent, "safe_print_text") as prt:
            result = novel_agent._handle_repl_focus_command("/focus", "/focus", [])
        self.assertEqual("continue", result)
        prt.assert_called_once()
        self.assertIn("lead", prt.call_args[0][0])

    def test_focus_invalid_target(self):
        novel_agent._current_focus = "lead"
        with mock.patch.object(novel_agent, "safe_print_text") as prt:
            result = novel_agent._handle_repl_focus_command("/focus bad_agent", "/focus bad_agent", [])
        self.assertEqual("continue", result)
        self.assertIn("无效目标", prt.call_args[0][0])
        self.assertEqual("lead", novel_agent._current_focus)

    def test_focus_switch_to_teammate(self):
        novel_agent._current_focus = "lead"
        fake_team = types.SimpleNamespace(_load_member_history=lambda name: [])
        with mock.patch.object(novel_agent, "TEAM", fake_team), \
             mock.patch.object(novel_agent, "PROGRESS") as prog, \
             mock.patch.object(novel_agent, "safe_print_text"), \
             mock.patch.object(novel_agent, "os") as os_mod, \
             mock.patch.object(novel_agent, "print_formatted_text"), \
             mock.patch.object(novel_agent, "log_event"):
            os_mod.path = novel_agent.os.path
            os_mod.system = mock.Mock()
            result = novel_agent._handle_repl_focus_command("/focus writer_agent", "/focus writer_agent", [])
        self.assertEqual("continue", result)
        self.assertEqual("writer_agent", novel_agent._current_focus)
        prog.set_focus.assert_called_once_with("writer_agent")

    def test_focus_switch_back_to_lead(self):
        novel_agent._current_focus = "writer_agent"
        with mock.patch.object(novel_agent, "PROGRESS") as prog, \
             mock.patch.object(novel_agent, "safe_print_text"), \
             mock.patch.object(novel_agent, "log_event"):
            result = novel_agent._handle_repl_focus_command("/focus lead", "/focus lead", [])
        self.assertEqual("continue", result)
        self.assertEqual("lead", novel_agent._current_focus)
        prog.set_focus_all.assert_called_once()

    def test_focus_same_target_noop(self):
        novel_agent._current_focus = "plan_agent"
        with mock.patch.object(novel_agent, "safe_print_text") as prt:
            result = novel_agent._handle_repl_focus_command("/focus plan_agent", "/focus plan_agent", [])
        self.assertEqual("continue", result)
        self.assertIn("已在", prt.call_args[0][0])

    def test_focus_replays_last_10_assistant_messages(self):
        novel_agent._current_focus = "lead"
        history = [{"role": "user", "content": "hello"}]
        history += [
            {"role": "assistant", "content": [{"type": "text", "text": f"msg-{i}"}]}
            for i in range(15)
        ]
        fake_team = types.SimpleNamespace(_load_member_history=lambda name: history)
        printed = []
        with mock.patch.object(novel_agent, "TEAM", fake_team), \
             mock.patch.object(novel_agent, "PROGRESS"), \
             mock.patch.object(novel_agent, "safe_print_text"), \
             mock.patch.object(novel_agent, "os") as os_mod, \
             mock.patch.object(novel_agent, "print_formatted_text", side_effect=lambda x: printed.append(str(x))), \
             mock.patch.object(novel_agent, "log_event"):
            os_mod.system = mock.Mock()
            novel_agent._handle_repl_focus_command("/focus graph_agent", "/focus graph_agent", [])
        # 只回放最后 10 条 assistant 消息
        self.assertEqual(10, len(printed))
        self.assertIn("msg-5", printed[0])
        self.assertIn("msg-14", printed[-1])


class TodoWriteNoLeadBroadcastTests(unittest.TestCase):
    """接缝 3：TodoWrite 不再向 lead 发送进度播报。"""

    def test_todowrite_does_not_send_to_lead(self):
        sent_messages = []

        fake_bus = types.SimpleNamespace(
            send=lambda *a, **k: sent_messages.append(a),
            send_blocking=lambda *a, **k: "",
            get_reply_target=lambda name: None,
        )
        fake_todo = types.SimpleNamespace(
            update=lambda todos, agent_name="": "ok",
            render=lambda agent_name="": "[x] task",
        )
        team = novel_agent.TeammateManager.__new__(novel_agent.TeammateManager)
        team.bus = fake_bus

        with mock.patch.object(novel_agent, "TODO", fake_todo), \
             mock.patch.object(novel_agent, "TOOLS", []):
            result = team._dispatch_tool("writer_agent", "TodoWrite", {"todos": []})

        self.assertEqual("ok", result)
        lead_msgs = [m for m in sent_messages if len(m) >= 2 and m[1] == "lead_agent"]
        self.assertEqual(0, len(lead_msgs), "TodoWrite 不应向 lead 发送消息")


class AutoDrainRemovedTests(unittest.TestCase):
    """接缝 4：auto-drain 和 eval-fallback 循环已从 main() 中删除（LeadSession 替代）。"""

    def test_no_drain_max_wait_in_source(self):
        source = inspect.getsource(novel_agent)
        self.assertNotIn("_drain_max_wait", source)

    def test_eval_fallback_removed(self):
        source = inspect.getsource(novel_agent)
        self.assertNotIn("_eval_wait_max", source)

    def test_lead_session_class_exists(self):
        self.assertTrue(hasattr(novel_agent, "LeadSession"))


class FocusInputRoutingTests(unittest.TestCase):
    """接缝 5：focus=teammate 时用户输入走 BUS.send。"""

    def setUp(self):
        self._orig_focus = novel_agent._current_focus

    def tearDown(self):
        novel_agent._current_focus = self._orig_focus

    def test_dispatch_blocks_non_focus_commands_in_teammate_view(self):
        novel_agent._current_focus = "writer_agent"
        with mock.patch.object(novel_agent, "safe_print_text") as prt:
            result = novel_agent._dispatch_repl_command("/tasks", [])
        self.assertEqual("continue", result)
        self.assertIn("切回 lead", prt.call_args[0][0])

    def test_dispatch_allows_focus_command_in_teammate_view(self):
        novel_agent._current_focus = "writer_agent"
        with mock.patch.object(novel_agent, "safe_print_text"), \
             mock.patch.object(novel_agent, "log_event"):
            result = novel_agent._dispatch_repl_command("/focus lead", [])
        self.assertEqual("continue", result)
        self.assertEqual("lead", novel_agent._current_focus)


class FocusCommandRegistrationTests(unittest.TestCase):
    """/focus 命令已注册到 REPL_COMMANDS。"""

    def test_focus_command_exists(self):
        focus_cmds = [cmd for cmd in REPL_COMMANDS if cmd.usage.startswith("/focus")]
        self.assertEqual(1, len(focus_cmds))
        self.assertIn("视角", focus_cmds[0].description)

    def test_focus_command_has_insert_text(self):
        focus_cmd = next(cmd for cmd in REPL_COMMANDS if cmd.usage.startswith("/focus"))
        self.assertEqual("/focus ", focus_cmd.insert_text)


class ResolveStreamEnabledFocusTests(unittest.TestCase):
    """_resolve_stream_enabled 对 focused agent 返回 True。"""

    def setUp(self):
        self._orig_focus = novel_agent._current_focus

    def tearDown(self):
        novel_agent._current_focus = self._orig_focus

    def test_focused_teammate_gets_stream(self):
        novel_agent._current_focus = "writer_agent"
        with mock.patch.dict("os.environ", {}, clear=True):
            self.assertTrue(novel_agent._resolve_stream_enabled("writer_agent"))
            self.assertFalse(novel_agent._resolve_stream_enabled("lead"))
            self.assertFalse(novel_agent._resolve_stream_enabled("graph_agent"))


class FormatInboxMessageTests(unittest.TestCase):
    """user_input 消息注入为直接对话格式，引导文本回复。"""

    def test_user_input_formatted_as_direct_message(self):
        msg = {"type": "user_input", "from": "user", "content": "[from: user]\nhi"}
        text = novel_agent.format_inbox_message(msg)
        self.assertIn("<user_direct_message>", text)
        self.assertIn("hi", text)
        self.assertIn("文本输出会实时显示给用户", text)

    def test_other_messages_stay_json(self):
        msg = {"type": "message", "from": "lead_agent", "content": "do task"}
        text = novel_agent.format_inbox_message(msg)
        self.assertIn('"from": "lead_agent"', text)
        self.assertNotIn("<user_direct_message>", text)


if __name__ == "__main__":
    unittest.main()
