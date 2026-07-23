# eval_baseline_capture.py
"""从一次已 pass 的 run 抽取执行指标基线，写入 baselines/<case_id>/metrics.json。

用法：
    python eval_baseline_capture.py <run_dir> --case-id <case_id> [--baselines-root evals/baselines]
"""

import argparse
import json
from pathlib import Path

from my_novel_agent.eval.trace import TraceSession, TraceRequest, TraceResponse, aggregate_metrics


def _load_session_from_transcript(transcript_path: Path, session_id: str) -> TraceSession:
    """从 run_dir/transcript.jsonl 重建 TraceSession（不依赖外部 traces_root）。"""
    requests_by_id = {}
    model = ""
    with transcript_path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            if record.get("session_id") != session_id:
                continue
            event = record.get("event")
            data = record.get("data", {})
            if event == "trace_session_start":
                model = data.get("model", "")
            elif event == "trace_request":
                rid = data.get("request_id", "")
                requests_by_id[rid] = TraceRequest(
                    request_id=rid,
                    agent=record.get("agent", ""),
                    model=data.get("model", ""),
                    system_prompt=data.get("system_prompt", ""),
                    tools=data.get("tools", []),
                    messages=data.get("messages", []),
                    metadata=data.get("metadata", {}),
                )
            elif event == "trace_response":
                rid = data.get("request_id", "")
                req = requests_by_id.get(rid)
                if req is not None:
                    req.response = TraceResponse(
                        request_id=rid,
                        stop_reason=data.get("stop_reason", ""),
                        usage=data.get("usage", {}),
                        content_summary=data.get("content_summary", {}),
                        duration_ms=data.get("duration_ms", 0),
                    )
    session = TraceSession(session_id=session_id, model=model)
    session.requests = list(requests_by_id.values())
    return session


def _read_result(run_dir: Path) -> str:
    """从 score.yaml 读取 result 字段（极简解析）。"""
    text = (run_dir / "score.yaml").read_text(encoding="utf-8")
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("result:"):
            return line.split(":", 1)[1].strip()
    return ""


def _infer_session_id(run_dir: Path) -> str:
    """transcript.jsonl 里第一条事件的 session_id 即为本次 session。"""
    with (run_dir / "transcript.jsonl").open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            sid = record.get("session_id")
            if sid:
                return sid
    raise ValueError("transcript.jsonl 中未找到 session_id")


def capture_baseline(run_dir: Path, case_id: str, baselines_root: Path) -> Path:
    """从一次 pass run 抽指标基线，写入 baselines_root/<case_id>/metrics.json。"""
    result = _read_result(run_dir)
    if result != "pass":
        raise ValueError(f"拒绝抽取：run result={result!r}，仅 pass run 可作基线")
    transcript_path = run_dir / "transcript.jsonl"
    if not transcript_path.exists():
        raise FileNotFoundError(f"缺少 transcript.jsonl: {transcript_path}")
    session_id = _infer_session_id(run_dir)
    session = _load_session_from_transcript(transcript_path, session_id)
    metrics = aggregate_metrics(session)
    out_dir = baselines_root / case_id
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / "metrics.json"
    out.write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description="从一次 pass run 抽取基线指标")
    parser.add_argument("run_dir", help="已 pass 的 run 目录路径")
    parser.add_argument("--case-id", required=True, help="题目录 id，如 write-ch-013")
    parser.add_argument("--baselines-root", default="evals/baselines")
    args = parser.parse_args()
    out = capture_baseline(Path(args.run_dir), args.case_id, Path(args.baselines_root))
    print(f"基线已写入: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
