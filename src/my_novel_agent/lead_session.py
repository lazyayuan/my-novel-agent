import json
import queue
import threading


class LeadSession:
    """常驻 daemon 线程：idle/work 状态机，独占 history。"""

    def __init__(self, bus, history: list, *, agent_loop_fn=None, poll_interval: int = 5):
        self._bus = bus
        self._input_queue: queue.Queue = queue.Queue()
        self._stop_event = threading.Event()
        self._wake_event = bus.get_wake_event("lead_agent")
        self._history = history
        self._history_snapshot: list = list(history[-20:])
        self._poll_interval = poll_interval
        self._agent_loop_fn = agent_loop_fn
        self._on_round_end = None  # callback(history) for persistence
        self._thread: threading.Thread = None

    @property
    def history_snapshot(self) -> list:
        return list(self._history_snapshot)

    def start(self):
        self._thread = threading.Thread(target=self._run, daemon=True, name="lead-session")
        self._thread.start()

    def stop(self, timeout: float = 30):
        self._stop_event.set()
        self._wake_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=timeout)

    def submit_input(self, text: str):
        self._input_queue.put(text)
        self._wake_event.set()

    def _run(self):
        while not self._stop_event.is_set():
            # IDLE
            self._wake_event.wait(timeout=self._poll_interval)
            self._wake_event.clear()
            if self._stop_event.is_set():
                break
            # WORK
            self._do_work()

    def _do_work(self):
        while not self._stop_event.is_set():
            turn_query = None
            has_work = False
            # 用户输入优先
            try:
                item = self._input_queue.get_nowait()
                self._history.append({"role": "user", "content": item})
                turn_query = item
                has_work = True
            except queue.Empty:
                pass
            # inbox 消息
            if not has_work:
                inbox = self._bus.read_inbox("lead_agent")
                if inbox:
                    for msg in inbox:
                        self._history.append({"role": "user", "content": json.dumps(msg, ensure_ascii=False)})
                    has_work = True
            if not has_work:
                break
            self._agent_loop_fn(self._history, turn_query=turn_query)
            self._history_snapshot = list(self._history[-20:])
            if self._on_round_end:
                self._on_round_end(self._history)