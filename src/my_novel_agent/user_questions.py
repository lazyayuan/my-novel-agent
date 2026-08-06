import threading
import time


def _default_emit(text: str):
    print(text)


class UserQuestionManager:
    def __init__(self, *, emit_fn=None, now_fn=None):
        self._emit_fn = emit_fn or _default_emit
        self._now_fn = now_fn or time.time
        self._lock = threading.RLock()
        self._cond = threading.Condition(self._lock)
        self._pending = {}
        self._pending_order = []
        self._seq = 0

    def _next_id_locked(self) -> str:
        self._seq += 1
        return f"Q{self._seq:04d}"

    def _normalize_options(self, options) -> list:
        if not isinstance(options, list):
            return []
        normalized = []
        for item in options:
            text = str(item or "").strip()
            if text:
                normalized.append(text)
        return normalized

    def _build_entry_locked(self, agent: str, question: str, context: str = "", options: list = None) -> dict:
        now = float(self._now_fn())
        entry = {
            "id": self._next_id_locked(),
            "agent": str(agent or "").strip() or "unknown",
            "question": str(question or "").strip(),
            "context": str(context or "").strip(),
            "options": self._normalize_options(options),
            "created_at": now,
            "status": "pending",
            "answered_at": None,
            "answer": "",
            "source": "",
        }
        self._pending[entry["id"]] = entry
        self._pending_order.append(entry["id"])
        return entry

    def _emit_pending_question(self, entry: dict):
        lines = [
            f"[ask_user] {entry['id']} @{entry['agent']}: {entry['question']}",
        ]
        if entry.get("context"):
            lines.append(f"[ask_user] context: {entry['context']}")
        options = list(entry.get("options") or [])
        if options:
            lines.append(f"[ask_user] 选项：")
            for i, opt in enumerate(options, 1):
                lines.append(f"  {i}. {opt}")
        lines.append(
            f"[ask_user] 回答方式：直接输入可答复唯一待答问题，或使用 /answer {entry['id']} <内容>"
        )
        for line in lines:
            self._emit_fn(line)

    def ask_direct(
        self,
        agent: str,
        question: str,
        context: str = "",
        options: list = None,
        input_fn=input,
    ) -> dict:
        question_text = str(question or "").strip()
        if not question_text:
            return {"ok": False, "error": "question_required"}
        context_text = str(context or "").strip()
        option_list = self._normalize_options(options)
        prompt_lines = [f"[ask_user] @{str(agent or '').strip() or 'lead'}: {question_text}"]
        if context_text:
            prompt_lines.append(f"context: {context_text}")
        if option_list:
            prompt_lines.append("选项：")
            for i, opt in enumerate(options, 1):
                prompt_lines.append(f"  {i}. {opt}")
        prompt_lines.append("answer> ")
        answer = str(input_fn("\n".join(prompt_lines)))
        return {
            "ok": True,
            "question_id": None,
            "agent": str(agent or "").strip() or "lead",
            "question": question_text,
            "answer": answer,
            "source": "interactive_prompt",
        }

    def ask_and_wait(
        self,
        agent: str,
        question: str,
        context: str = "",
        options: list = None,
    ) -> dict:
        question_text = str(question or "").strip()
        if not question_text:
            return {"ok": False, "error": "question_required"}
        with self._cond:
            entry = self._build_entry_locked(agent, question_text, context=context, options=options)
        self._emit_pending_question(entry)
        with self._cond:
            while entry.get("status") == "pending":
                self._cond.wait()
            return {
                "ok": True,
                "question_id": entry.get("id"),
                "agent": entry.get("agent"),
                "question": entry.get("question"),
                "answer": entry.get("answer", ""),
                "source": entry.get("source", ""),
            }

    def submit_answer(self, answer: str, question_id: str = "", source: str = "manual") -> dict:
        answer_text = str(answer or "")
        if not answer_text.strip():
            return {"ok": False, "error": "answer_required"}
        qid = str(question_id or "").strip()
        src = str(source or "").strip() or "manual"
        with self._cond:
            if qid:
                entry = self._pending.get(qid)
                if not entry:
                    return {"ok": False, "error": "question_not_found", "question_id": qid}
            else:
                pending_ids = [item for item in self._pending_order if item in self._pending]
                if not pending_ids:
                    return {"ok": False, "error": "no_pending_questions"}
                if len(pending_ids) > 1:
                    return {
                        "ok": False,
                        "error": "multiple_pending_questions",
                        "pending_ids": pending_ids,
                    }
                qid = pending_ids[0]
                entry = self._pending[qid]
            entry["answer"] = answer_text
            entry["source"] = src
            entry["status"] = "answered"
            entry["answered_at"] = float(self._now_fn())
            self._pending.pop(qid, None)
            self._pending_order = [item for item in self._pending_order if item != qid]
            self._cond.notify_all()
            return {
                "ok": True,
                "question_id": qid,
                "agent": entry.get("agent"),
                "question": entry.get("question"),
                "answer": answer_text,
                "source": src,
            }

    def pending_snapshot(self) -> list:
        with self._lock:
            items = []
            for qid in self._pending_order:
                entry = self._pending.get(qid)
                if not entry:
                    continue
                items.append(
                    {
                        "id": entry.get("id"),
                        "agent": entry.get("agent"),
                        "question": entry.get("question"),
                        "context": entry.get("context"),
                        "options": list(entry.get("options") or []),
                        "created_at": entry.get("created_at"),
                    }
                )
            return items

    def render_pending(self) -> str:
        pending = self.pending_snapshot()
        if not pending:
            return "(no pending user questions)"
        lines = []
        for item in pending:
            line = f"{item['id']} @{item['agent']}: {item['question']}"
            if item.get("context"):
                line = line + f" | context={item['context']}"
            options = list(item.get("options") or [])
            if options:
                line = line + f" | options={' | '.join(options)}"
            lines.append(line)
        return "\n".join(lines)