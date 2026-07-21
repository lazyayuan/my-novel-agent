import json
import tempfile
import unittest
from pathlib import Path

from my_novel_agent.eval.baseline_capture import capture_baseline, _load_session_from_transcript, _infer_session_id


def _write_transcript(path: Path, session_id: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        json.dumps({"session_id": session_id, "event": "trace_session_start", "data": {"model": "m"}}, ensure_ascii=False),
        json.dumps({"session_id": session_id, "agent": "lead", "event": "trace_request", "data": {"request_id": "r1", "model": "m", "system_prompt": "", "tools": [], "messages": [], "metadata": {}}}, ensure_ascii=False),
        json.dumps({"session_id": session_id, "agent": "lead", "event": "trace_response", "data": {"request_id": "r1", "stop_reason": "end_turn", "usage": {"input_tokens": 100, "output_tokens": 50, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 80}, "content_summary": {"tool_use_blocks": 1}, "duration_ms": 1000}}, ensure_ascii=False),
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


class TestLoadSessionFromTranscript(unittest.TestCase):
    def test_rebuilds_session_from_transcript_jsonl(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            sid = "202606231200-abcd"
            tpath = tmp / "run" / "transcript.jsonl"
            _write_transcript(tpath, sid)
            session = _load_session_from_transcript(tpath, sid)
            self.assertEqual(len(session.requests), 1)
            self.assertEqual(session.requests[0].agent, "lead")
            self.assertEqual(session.requests[0].response.input_tokens, 100)


class TestInferSessionId(unittest.TestCase):
    def test_infers_from_first_event(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            sid = "202606231200-abcd"
            tpath = tmp / "transcript.jsonl"
            _write_transcript(tpath, sid)
            self.assertEqual(_infer_session_id(tmp), sid)


class TestCaptureBaseline(unittest.TestCase):
    def _make_run(self, root: Path, result: str, sid: str):
        run_dir = root / "run-1"
        run_dir.mkdir(parents=True)
        (run_dir / "meta.json").write_text(json.dumps({"case_id": "write-ch-012", "workflow_rev": "abc", "started_at": "s", "ended_at": "e"}, ensure_ascii=False), encoding="utf-8")
        (run_dir / "score.yaml").write_text(f"result: {result}\ntrial_score: 90\n", encoding="utf-8")
        _write_transcript(run_dir / "transcript.jsonl", sid)
        return run_dir

    def test_pass_run_writes_metrics_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            run_dir = self._make_run(tmp, "pass", "202606231200-abcd")
            baselines = tmp / "baselines"
            out = capture_baseline(run_dir, "write-ch-012", baselines)
            self.assertTrue(out.exists())
            data = json.loads(out.read_text(encoding="utf-8"))
            self.assertIn("session", data)
            self.assertIn("by_agent", data)
            self.assertEqual(data["session"]["total_output_tokens"], 50)
            self.assertEqual(data["by_agent"]["lead"]["total_output_tokens"], 50)
            self.assertEqual(out.name, "metrics.json")
            self.assertIn("write-ch-012", str(out))

    def test_fail_run_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            run_dir = self._make_run(tmp, "fail", "202606231200-abcd")
            baselines = tmp / "baselines"
            with self.assertRaises(ValueError):
                capture_baseline(run_dir, "write-ch-012", baselines)
            self.assertFalse((baselines / "write-ch-012" / "metrics.json").exists())

    def test_idempotent_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            run_dir = self._make_run(tmp, "pass", "202606231200-abcd")
            baselines = tmp / "baselines"
            p1 = capture_baseline(run_dir, "write-ch-012", baselines)
            p2 = capture_baseline(run_dir, "write-ch-012", baselines)
            self.assertEqual(p1, p2)
            self.assertTrue(p2.exists())


if __name__ == "__main__":
    unittest.main()
