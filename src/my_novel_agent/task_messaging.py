"""任务板/后台任务/消息总线深模块（从 novel_agent.py 抽取）。

包含任务板（TaskManager）、后台命令（BackgroundManager）、teammate 消息总线
（MessageBus）与提醒/格式化辅助函数。这些类与 novel_agent 的编排逻辑无耦合，
仅依赖少量运行时上下文。

依赖注入：_ctx 指向 novel_agent 的模块命名空间（globals() 字典本身，由
init_task_messaging 接入）。各类在调用时从 _ctx 读取
TASKS_DIR / INBOX_DIR / WORKDIR，语义与抽取前的模块级全局变量查找完全一致
（运行时对 novel_agent 模块属性的替换——包括测试 monkey-patch——仍然生效），
同时避免 task_messaging 反向 import novel_agent 造成循环导入。
"""

import json
import subprocess
import threading
import time
import uuid
from pathlib import Path
from queue import Queue

from my_novel_agent.file_lock import get_file_lock_manager

_ctx: dict = {}


def init_task_messaging(module_globals: dict):
    """在 novel_agent.py 完成 TASKS_DIR/INBOX_DIR 定义后调用。

    传入 novel_agent 的模块命名空间（globals()），_ctx 直接指向该字典。
    """
    global _ctx
    _ctx = module_globals


# === SECTION: file_tasks (s07) ===
class TaskManager:
    def __init__(self):
        _ctx["TASKS_DIR"].mkdir(exist_ok=True)

    def _task_read_locked(self, fn, *args, **kwargs):
        return get_file_lock_manager().run_read_locked(str(_ctx["TASKS_DIR"]), fn, *args, **kwargs)

    def _task_write_locked(self, fn, *args, **kwargs):
        return get_file_lock_manager().run_write_locked(str(_ctx["TASKS_DIR"]), fn, *args, **kwargs)

    def _load_task_data(self, path: Path):
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            return None
        if not text.strip():
            return None
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return None

    def _next_id(self) -> int:
        ids = [int(f.stem.split("_")[1]) for f in _ctx["TASKS_DIR"].glob("task_*.json")]
        return max(ids, default=0) + 1

    def _load(self, tid: int) -> dict:
        p = _ctx["TASKS_DIR"] / f"task_{tid}.json"
        if not p.exists(): raise ValueError(f"Task {tid} not found")
        return json.loads(p.read_text(encoding="utf-8"))

    def _save(self, task: dict):
        (_ctx["TASKS_DIR"] / f"task_{task['id']}.json").write_text(json.dumps(task, ensure_ascii=False, indent=2), encoding="utf-8")

    def load_task(self, tid: int) -> dict:
        return self._load(tid)

    def create(self, subject: str, context: str, owner: str = None, blocked_by: list = None) -> str:
        def _create():
            if not context or not context.strip():
                raise ValueError("context is required and must not be empty")
            owner_name = str(owner or "").strip() or None
            # 验证 blocked_by 中的任务 ID 都存在
            if blocked_by:
                for tid in blocked_by:
                    self._load(tid)  # 如果不存在会抛出异常
            task = {"id": self._next_id(), "subject": subject, "context": context,
                    "status": "pending", "owner": owner_name, "blockedBy": blocked_by or []}
            self._save(task)
            return json.dumps(task, ensure_ascii=False, indent=2)

        return self._task_write_locked(_create)

    def get(self, tid: int) -> str:
        return self._task_read_locked(lambda: json.dumps(self._load(tid), ensure_ascii=False, indent=2))

    def update(self, tid: int, status: str = None,
               add_blocked_by: list = None, remove_blocked_by: list = None) -> str:
        def _update():
            task = self._load(tid)
            if status:
                task["status"] = status
                if status == "completed":
                    # 解除依赖此任务的其他任务的阻塞
                    for f in _ctx["TASKS_DIR"].glob("task_*.json"):
                        t = self._load_task_data(f)
                        if not t:
                            continue
                        if tid in t.get("blockedBy", []):
                            t["blockedBy"].remove(tid)
                            self._save(t)
                    # 自动删除已完成的任务文件
                    (_ctx["TASKS_DIR"] / f"task_{tid}.json").unlink(missing_ok=True)
                    return f"Task {tid} completed and cleaned up"
                if status == "deleted":
                    (_ctx["TASKS_DIR"] / f"task_{tid}.json").unlink(missing_ok=True)
                    return f"Task {tid} deleted"
            if add_blocked_by:
                for dep_id in add_blocked_by:
                    self._load(dep_id)  # 不存在会抛 ValueError（含已完成被删除的）
                task["blockedBy"] = list(set(task["blockedBy"] + add_blocked_by))
            if remove_blocked_by:
                task["blockedBy"] = [x for x in task["blockedBy"] if x not in remove_blocked_by]
            self._save(task)
            return json.dumps(task, ensure_ascii=False, indent=2)

        return self._task_write_locked(_update)

    def find_in_progress_by_owner(self, owner: str) -> list:
        result = []
        def _scan():
            for f in _ctx["TASKS_DIR"].glob("task_*.json"):
                task = self._load_task_data(f)
                if not task:
                    continue
                if task.get("status") == "in_progress" and task.get("owner") == owner:
                    result.append(task)
        self._task_read_locked(_scan)
        return result

    def list_all(self) -> str:
        tasks = []
        def _scan():
            nonlocal tasks
            tasks = [task for f in sorted(_ctx["TASKS_DIR"].glob("task_*.json")) if (task := self._load_task_data(f))]
        self._task_read_locked(_scan)
        if not tasks: return "No tasks."
        lines = []
        for t in tasks:
            m = {"pending": "[ ]", "in_progress": "[>]", "completed": "[x]"}.get(t["status"], "[?]")
            owner = f" @{t['owner']}" if t.get("owner") else ""
            blocked = f" (blocked by: {t['blockedBy']})" if t.get("blockedBy") else ""
            lines.append(f"{m} #{t['id']}: {t['subject']}{owner}{blocked}")
        return "\n".join(lines)

    def claim(self, tid: int, owner: str) -> str:
        def _claim():
            task = self._load(tid)
            # 检查是否有未完成的依赖
            blocked_by = task.get("blockedBy", [])
            if blocked_by:
                pending_deps = []
                for dep_id in blocked_by:
                    try:
                        dep_task = self._load(dep_id)
                        if dep_task.get("status") != "completed":
                            pending_deps.append(dep_id)
                    except ValueError:
                        pass  # 依赖任务已删除，视为完成
                if pending_deps:
                    return f"Task #{tid} is blocked by: {pending_deps}"
            task["owner"] = owner
            task["status"] = "in_progress"
            self._save(task)
            return f"Claimed task #{tid} for {owner}"

        return self._task_write_locked(_claim)

    def has_pending_tasks(self) -> bool:
        """返回任务板上是否有未完成的任务（pending 或 in_progress）。"""
        found = [False]
        def _check():
            found[0] = any(_ctx["TASKS_DIR"].glob("task_*.json"))
        self._task_read_locked(_check)
        return found[0]

    def reset_stale_tasks(self) -> list:
        reset_ids = []
        def _reset():
            for path in sorted(_ctx["TASKS_DIR"].glob("task_*.json")):
                task = self._load_task_data(path)
                if not task:
                    continue
                if task.get("status") == "in_progress":
                    task["status"] = "pending"
                    self._save(task)
                    reset_ids.append(str(task["id"]))
        self._task_write_locked(_reset)
        return reset_ids


# === SECTION: background (s08) ===
class BackgroundManager:
    def __init__(self):
        self.tasks = {}
        self.notifications = Queue()

    def run(self, command: str, timeout: int = 120) -> str:
        tid = str(uuid.uuid4())[:8]
        self.tasks[tid] = {"status": "running", "command": command, "result": None}
        threading.Thread(target=self._exec, args=(tid, command, timeout), daemon=True).start()
        return f"Background task {tid} started: {command[:80]}"

    def _exec(self, tid: str, command: str, timeout: int):
        try:
            r = subprocess.run(command, shell=True, cwd=_ctx["WORKDIR"],
                               capture_output=True, timeout=timeout)
            out_bytes = r.stdout + r.stderr
            try:
                output = out_bytes.decode("utf-8")
            except UnicodeDecodeError:
                output = out_bytes.decode("mbcs", errors="replace")
            output = output.strip()[:50000]
            self.tasks[tid].update({"status": "completed", "result": output or "(no output)"})
        except Exception as e:
            self.tasks[tid].update({"status": "error", "result": str(e)})
        self.notifications.put({"task_id": tid, "status": self.tasks[tid]["status"],
                                "result": self.tasks[tid]["result"][:500]})

    def check(self, tid: str = None) -> str:
        if tid:
            t = self.tasks.get(tid)
            return f"[{t['status']}] {t.get('result') or '(running)'}" if t else f"Unknown: {tid}"
        return "\n".join(f"{k}: [{v['status']}] {v['command'][:60]}" for k, v in self.tasks.items()) or "No bg tasks."

    def drain(self) -> list:
        notifs = []
        while not self.notifications.empty():
            notifs.append(self.notifications.get_nowait())
        return notifs


# === SECTION: messaging (s09) ===

class MessageBus:
    def __init__(self):
        _ctx["INBOX_DIR"].mkdir(parents=True, exist_ok=True)
        self._wake_events: dict = {}  # agent_name -> threading.Event
        self._reply_lock = threading.Lock()
        self._pending_replies = {}   # msg_id -> threading.Event
        self._reply_results = {}     # msg_id -> reply_msg dict
        self._reply_targets = {}     # teammate_name -> [msg_id, ...] (queue)
        self._incoming_pending = {}  # teammate_name -> [(msg_id, sender), ...]

    def get_wake_event(self, name: str) -> threading.Event:
        """Return the per-agent wake event, creating it if needed."""
        return self._wake_events.setdefault(name, threading.Event())

    def wake(self, name: str):
        """Set the per-agent wake event for the target agent."""
        self.get_wake_event(name).set()

    def send(self, sender: str, to: str, content: str,
             msg_type: str = "message", extra: dict = None, msg_id: str = None) -> str:
        if msg_id is None:
            msg_id = uuid.uuid4().hex[:12]
        msg = {"_msg_id": msg_id, "type": msg_type, "from": sender,
               "content": content, "timestamp": time.time()}
        if extra: msg.update(extra)
        with open(_ctx["INBOX_DIR"] / f"{to}.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(msg, ensure_ascii=False) + "\n")
        reply_to = msg.get("reply_to")
        if reply_to:
            with self._reply_lock:
                if reply_to in self._pending_replies:
                    self._reply_results[reply_to] = msg
                    self._pending_replies[reply_to].set()
        self.wake(to)
        return f"Sent {msg_type} to {to} [msg_id={msg_id}]"

    def send_blocking(self, sender: str, to: str, content: str,
                      timeout: float = 360) -> dict:
        msg_id = uuid.uuid4().hex[:12]
        event = threading.Event()
        with self._reply_lock:
            self._pending_replies[msg_id] = event
        try:
            self.send(sender, to, content, msg_id=msg_id)
            if event.wait(timeout=timeout):
                with self._reply_lock:
                    return self._reply_results.pop(msg_id)
            else:
                return {"error": f"Timeout waiting for reply from {to}", "msg_id": msg_id}
        finally:
            with self._reply_lock:
                self._pending_replies.pop(msg_id, None)
                self._reply_results.pop(msg_id, None)

    def set_reply_target(self, name: str, msg_id: str):
        """Add msg_id to reply queue for the teammate."""
        self._reply_targets.setdefault(name, []).append(msg_id)

    def get_reply_target(self, name: str) -> str:
        """Pop next reply target from queue (FIFO)."""
        targets = self._reply_targets.get(name, [])
        return targets.pop(0) if targets else None

    def clear_reply_target(self, name: str):
        self._reply_targets.pop(name, None)

    def add_pending_incoming(self, name: str, msg_id: str, sender: str, content: str = "", msg_type: str = "message"):
        """Record pending message. Only non-reply, non-user_input messages are tracked."""
        if msg_type not in ("reply", "user_input"):
            self._incoming_pending.setdefault(name, []).append((msg_id, sender, content))

    def mark_replied_from_send(self, sender: str, to: str):
        pending = self._incoming_pending.get(sender)
        if not pending:
            return
        for i, (_, frm, *_) in enumerate(pending):
            if frm == to:
                pending.pop(i)
                return

    def get_unreplied(self, name: str) -> list:
        return list(self._incoming_pending.get(name, []))

    def clear_unreplied(self, name: str):
        self._incoming_pending.pop(name, None)

    def read_inbox(self, name: str) -> list:
        path = _ctx["INBOX_DIR"] / f"{name}.jsonl"
        if not path.exists(): return []
        msgs = [json.loads(line) for line in path.read_text(encoding='utf-8', errors='replace').strip().splitlines() if line.strip()]
        path.write_text("", encoding='utf-8')
        return msgs

    def peek_inbox(self, name: str) -> list:
        """Non-destructive read: returns messages without clearing the file."""
        path = _ctx["INBOX_DIR"] / f"{name}.jsonl"
        if not path.exists():
            return []
        text = path.read_text(encoding='utf-8', errors='replace').strip()
        if not text:
            return []
        return [json.loads(line) for line in text.splitlines() if line.strip()]

    def broadcast(self, sender: str, content: str, names: list) -> str:
        count = 0
        for n in names:
            if n != sender:
                self.send(sender, n, content, "broadcast")
                count += 1
        return f"Broadcast to {count} teammates"


def build_reply_reminder(unreplied: list, is_final: bool = False) -> str:
    lines = []
    for item in unreplied:
        msg_id, sender = item[0], item[1]
        lines.append(f"  - 来自 {sender} 的消息 (msg_id={msg_id}) 未回复")
    detail = "\n".join(lines)
    if is_final:
        return (
            f"<reply_guard>你有 {len(unreplied)} 条消息仍未回复，系统将自动发送兜底回复：\n"
            f"{detail}\n请在后续工作中注意及时回复消息。</reply_guard>"
        )
    return (
        f"<reply_guard>你有 {len(unreplied)} 条消息未回复，请调用 send_message 回复后再结束：\n"
        f"{detail}</reply_guard>"
    )


def build_auto_reply_content(original_content: str) -> str:
    return json.dumps({
        "auto_reply": True,
        "original_content": original_content,
        "note": "Teammate did not reply",
    }, ensure_ascii=False)


def build_task_completion_reminder(tasks: list) -> str:
    lines = []
    for t in tasks:
        lines.append(f"  - 任务 #{t['id']}: {t['subject']}")
    detail = "\n".join(lines)
    return (
        f"<task_guard>你有 {len(tasks)} 个任务处于 in_progress 但未标记完成，"
        f"请调用 task_update(task_id, status='completed') 标记完成后结束：\n"
        f"{detail}</task_guard>"
    )


def build_task_auto_complete_content(task_id: int, subject: str) -> str:
    return f"Task #{task_id} ({subject}) auto-completed by system: teammate did not mark it completed within expected turns."


def format_inbox_message(msg: dict) -> str:
    """把 inbox 消息格式化为注入对话的文本。user_input 视为用户直接对话，引导文本回复。"""
    if msg.get("type") == "user_input":
        content = str(msg.get("content", ""))
        return (
            "<user_direct_message>\n"
            f"{content}\n"
            "（用户在 REPL 直接对你说话，你的文本输出会实时显示给用户。"
            "</user_direct_message>"
        )
    return json.dumps(msg, ensure_ascii=False)
