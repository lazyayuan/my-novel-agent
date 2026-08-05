import ast
import threading
import time
import unittest
from pathlib import Path


def _load_question_manager_class():
    root = Path(__file__).resolve().parents[1]
    source = (root / "src" / "my_novel_agent" / "s_full.py").read_text(encoding="utf-8")
    module = ast.parse(source, filename="s_full.py")
    cls_node = next(
        node for node in module.body if isinstance(node, ast.ClassDef) and node.name == "UserQuestionManager"
    )
    fragment = ast.Module(body=[cls_node], type_ignores=[])
    code = compile(fragment, filename="s_full.py", mode="exec")
    namespace = {
        "threading": threading,
        "time": time,
    }
    exec(code, namespace)
    return namespace["UserQuestionManager"]


class UserQuestionManagerTests(unittest.TestCase):
    def test_direct_prompt_returns_structured_answer(self):
        manager_cls = _load_question_manager_class()
        manager = manager_cls(emit_fn=lambda *_args, **_kwargs: None, now_fn=lambda: 100.0)

        result = manager.ask_direct(
            "lead",
            "请确认章节编号",
            context="CH-002",
            options=["CH-001", "CH-002"],
            input_fn=lambda _prompt: "CH-002",
        )

        self.assertTrue(result["ok"])
        self.assertEqual("CH-002", result["answer"])
        self.assertEqual("interactive_prompt", result["source"])
        self.assertEqual("lead", result["agent"])
        self.assertIsNone(result["question_id"])

    def test_background_question_waits_and_resumes_after_submit(self):
        manager_cls = _load_question_manager_class()
        manager = manager_cls(emit_fn=lambda *_args, **_kwargs: None, now_fn=lambda: 200.0)
        holder = {}

        def worker():
            holder["result"] = manager.ask_and_wait("writer_agent", "这个角色是否出场？")

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()

        for _ in range(200):
            snapshot = manager.pending_snapshot()
            if snapshot:
                break
            time.sleep(0.005)
        else:
            self.fail("background question was not registered")

        question_id = snapshot[0]["id"]
        submit = manager.submit_answer("出场", question_id=question_id, source="slash_answer")
        thread.join(timeout=2.0)

        self.assertTrue(submit["ok"])
        self.assertEqual(question_id, submit["question_id"])
        self.assertIn("result", holder)
        self.assertEqual("出场", holder["result"]["answer"])
        self.assertEqual("slash_answer", holder["result"]["source"])

    def test_direct_answer_requires_question_id_when_multiple_pending(self):
        manager_cls = _load_question_manager_class()
        manager = manager_cls(emit_fn=lambda *_args, **_kwargs: None, now_fn=lambda: 300.0)
        holders = []

        def worker(prompt: str):
            holders.append(manager.ask_and_wait("plan_agent", prompt))

        t1 = threading.Thread(target=worker, args=("问题1",), daemon=True)
        t2 = threading.Thread(target=worker, args=("问题2",), daemon=True)
        t1.start()
        t2.start()

        ids = []
        for _ in range(200):
            snapshot = manager.pending_snapshot()
            if len(snapshot) == 2:
                ids = [item["id"] for item in snapshot]
                break
            time.sleep(0.005)
        else:
            self.fail("expected two pending questions")

        submit = manager.submit_answer("任意答案", source="direct_input")
        self.assertFalse(submit["ok"])
        self.assertEqual("multiple_pending_questions", submit["error"])
        self.assertEqual(2, len(submit.get("pending_ids", [])))

        manager.submit_answer("A1", question_id=ids[0], source="slash_answer")
        manager.submit_answer("A2", question_id=ids[1], source="slash_answer")
        t1.join(timeout=2.0)
        t2.join(timeout=2.0)
        self.assertEqual(2, len(holders))


if __name__ == "__main__":
    unittest.main()
