# eval_run.py
"""评测执行引擎编排：隔离 → 跑 s_full.py → 收 trace → 确定性评分 → Judge → 归档。"""

import argparse
import json
import os
import sys
import subprocess
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv
load_dotenv()

from eval_isolation import WorktreeIsolation, Neo4jIsolation
from eval_trace import parse_trace_session, aggregate_metrics, render_for_judge, render_for_judge_by_agent
from eval_scorers import ArtifactScorer, MetricDeltaScorer
from eval_judge import judge_run

DEFAULT_THRESHOLDS = {
    "missing_artifact": 33,
    "token_overage": 10,
    "duration_overage": 10,
    "toolcall_overage": 10,
    "errorrate_overage": 10,
    "cachehit_overage": 10,
    "graphquery_overage": 10,
    "dryrun_missing": 10,
}

PASS_THRESHOLD = 80


def compose_score(artifact_score: int, metric_score: int, metric_skipped: bool, judge_overall: int,
                  judge_skipped: bool = False) -> Dict[str, Any]:
    """合分（暂定最简）：trial = 0.5*artifact + 0.5*judge。metric 只记录不进 trial。

    用户明确"分数暂时不重要，先把指标算对并记录"，故 metric_delta 不参与 trial 计算，
    待指标稳定后再接入权重（见 spec §5.2 TODO）。
    judge_skipped=True 时 trial_score 直接用 artifact_score。
    """
    if judge_skipped:
        trial_score = artifact_score
    else:
        trial_score = round(0.5 * artifact_score + 0.5 * judge_overall)
    return {
        "result": "pass" if trial_score >= PASS_THRESHOLD else "fail",
        "trial_score": trial_score,
        "deterministic": {
            "artifact": artifact_score,
            "metric_delta": metric_score,
            "metric_delta_skipped": metric_skipped,
            "metric_delta_skip_reason": "",  # 由 run_case 填入
        },
        "judge": {
            "overall": judge_overall,
            "skipped": judge_skipped,
        },
    }


@dataclass
class RunArtifact:
    run_dir: Path
    case_id: str
    meta: Dict[str, Any] = field(default_factory=dict)

    def ensure_dirs(self):
        self.run_dir.mkdir(parents=True, exist_ok=True)
        (self.run_dir / "artifacts").mkdir(parents=True, exist_ok=True)

    def write_meta(self, workflow_rev: str, started_at: str, ended_at: str):
        self.meta = {
            "case_id": self.case_id,
            "workflow_rev": workflow_rev,
            "started_at": started_at,
            "ended_at": ended_at,
        }
        (self.run_dir / "meta.json").write_text(
            json.dumps(self.meta, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def write_score(self, score: Dict[str, Any]):
        (self.run_dir / "score.yaml").write_text(_to_yaml(score), encoding="utf-8")

    def write_review(self, review_text: str):
        (self.run_dir / "review.md").write_text(review_text, encoding="utf-8")

    def write_transcript(self, transcript_jsonl: str, for_judge_text: str):
        (self.run_dir / "transcript.jsonl").write_text(transcript_jsonl, encoding="utf-8")
        (self.run_dir / "transcript.for-judge.txt").write_text(for_judge_text, encoding="utf-8")


def _to_yaml(data: Dict[str, Any], indent: int = 0) -> str:
    """极简 YAML 序列化（避免引入 PyYAML 依赖）。"""
    lines = []
    pad = "  " * indent
    for k, v in data.items():
        if isinstance(v, dict):
            lines.append(f"{pad}{k}:")
            lines.append(_to_yaml(v, indent + 1))
        elif isinstance(v, list):
            lines.append(f"{pad}{k}:")
            for item in v:
                lines.append(f"{pad}  - {item}")
        else:
            lines.append(f"{pad}{k}: {v}")
    return "\n".join(lines) + "\n"


def _load_case(case_dir: Path) -> Dict[str, Any]:
    """读取题目录的 4 个文件。meta.yaml 用极简解析（key: value 行）。"""
    meta = {}
    meta_text = (case_dir / "meta.yaml").read_text(encoding="utf-8")
    for line in meta_text.splitlines():
        line = line.strip()
        if ":" in line and not line.startswith("#"):
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip()
    env = {}
    env_text = (case_dir / "env.yaml").read_text(encoding="utf-8")
    for line in env_text.splitlines():
        line = line.strip()
        if ":" in line and not line.startswith("#"):
            k, v = line.split(":", 1)
            env[k.strip()] = v.strip()
    return {
        "meta": meta,
        "task": (case_dir / "task.md").read_text(encoding="utf-8"),
        "rubric": (case_dir / "rubric.md").read_text(encoding="utf-8"),
        "env": env,
    }


def run_subject(worktree: Path, task_text: str, timeout_s: int, traces_root: Path,
                chapter_id: str = "", out_dir: Path = None) -> str:
    """在 worktree 启动 s_full.py，stdin 注入写章指令，等完成后再退出。

    out_dir 若提供，则将 s_full.py 的完整 stdout/stderr/returncode 落盘到该目录，
    便于事后诊断进程退出原因（崩溃 traceback、lead 端诊断文字等不随控制台滚动丢失）。
    """
    import threading

    env = {
        **os.environ,
        "NOVEL_AGENT_TRACE": "1",
        "NOVEL_AGENT_TRACE_DIR": str(traces_root.resolve()),
        "TERM": "dumb",
        "PYTHONIOENCODING": "utf-8",
    }
    proc = subprocess.Popen(
        [sys.executable, "s_full.py"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=str(worktree),
        env=env,
    )

    # 只发任务文本，不再发 /exit：s_full.py 的 REPL 在跑完任务后会回到 input()
    # 阻塞等待下一条命令，此时我们用 .logs 静默 3 分钟作为完成信号直接 kill 子进程，
    # 不依赖 stdin EOF 或 /exit，规避 communicate(input=None) 抢关 stdin 等 race。
    # ⚠️ 必须追加换行符：s_full.py 非 TTY 走 input() 读行，没 \n 会永久阻塞，
    # agent 拿不到任务，故把多行任务压成一行后追加 "\n" 让 input() 返回。
    task_bytes = (task_text.replace("\n", " ").strip() + "\n").encode("utf-8")
    _t_start = time.time()
    print(f"[eval]   subject started at {datetime.now().strftime('%H:%M:%S')}")
    try:
        proc.stdin.write(task_bytes)
        proc.stdin.flush()
        print(f"[eval-diag] after task_bytes: proc.stdin.closed={proc.stdin.closed}", flush=True)
    except (BrokenPipeError, OSError) as exc:
        print(f"[eval-diag] task_bytes write failed: {exc}", flush=True)

    # 读取线程持续收集 stdout/stderr（避免 pipe buffer 被填满导致子进程阻塞写）
    stdout_chunks = []
    stderr_chunks = []
    stdout_closed = threading.Event()
    stderr_closed = threading.Event()

    def _reader(stream, sink, done_evt):
        try:
            while True:
                chunk = stream.read(8192)
                if not chunk:
                    break
                sink.append(chunk)
        except (OSError, ValueError):
            pass
        finally:
            done_evt.set()

    stdout_t = threading.Thread(
        target=_reader, args=(proc.stdout, stdout_chunks, stdout_closed), daemon=True
    )
    stderr_t = threading.Thread(
        target=_reader, args=(proc.stderr, stderr_chunks, stderr_closed), daemon=True
    )
    stdout_t.start()
    stderr_t.start()

    # 等完成信号：有 chapter_id 走 .logs 静默检测；无则固定等待兜底。
    if chapter_id:
        completed = _wait_for_completion(worktree, timeout_s)
        if not completed:
            print(f"[eval]   [WARN] timeout waiting for {chapter_id}")
    else:
        time.sleep(min(timeout_s, 600))
    elapsed = time.time() - _t_start
    print(f"[eval-diag] completion signal at elapsed={elapsed:.0f}s, killing subject", flush=True)

    # 直接 kill 子进程结束（不写 /exit，不依赖 stdin EOF）
    proc.kill()
    try:
        proc.wait(timeout=60)
    except subprocess.TimeoutExpired:
        pass

    # 关闭 stdin（仅为回收 fd，不再写任何内容）
    if not proc.stdin.closed:
        try:
            proc.stdin.close()
        except (BrokenPipeError, OSError, ValueError):
            pass
    stdout_closed.wait(timeout=10)
    stderr_closed.wait(timeout=10)

    stdout = b"".join(stdout_chunks).decode("utf-8", errors="replace")
    stderr = b"".join(stderr_chunks).decode("utf-8", errors="replace")
    print(f"[eval-diag] subject killed at {datetime.now().strftime('%H:%M:%S')}, "
          f"returncode={proc.returncode}, proc.stdin.closed={proc.stdin.closed}", flush=True)

    # 记录 s_full.py 输出用于诊断
    if proc.returncode != 0:
        print(f"[eval]   [WARN] s_full.py exit code: {proc.returncode}")
        if stderr:
            print(f"[eval]   stderr ({len(stderr.splitlines())} lines):")
            for line in stderr.splitlines()[-30:]:
                print(f"     | {line}")

    # 完整 stdout/stderr/returncode 落盘归档，不随控制台滚动丢失
    # （盲区 A：returncode=0 时原本整段丢弃，崩溃时只 print 末 30 行且无归档）
    if out_dir is not None:
        try:
            out_dir.mkdir(parents=True, exist_ok=True)
            (out_dir / "subject_returncode.txt").write_text(
                f"{proc.returncode}\n", encoding="utf-8"
            )
            (out_dir / "subject_stdout.txt").write_text(stdout, encoding="utf-8")
            (out_dir / "subject_stderr.txt").write_text(stderr, encoding="utf-8")
        except OSError as exc:
            print(f"[eval]   [WARN] 落盘 subject 输出失败: {exc}")

    # 找本次 session（取最新）
    session_id = _latest_session_id(traces_root)
    return session_id


def _latest_session_id(traces_root: Path) -> str:
    """从 traces_root 找最新的 session_<id>.jsonl，返回 session_id。"""
    candidates = sorted(traces_root.rglob("session_*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not candidates:
        raise FileNotFoundError(f"no trace session under {traces_root}")
    name = candidates[0].name  # session_<id>.jsonl
    return name[len("session_"):-len(".jsonl")]


def _chapter_num(chapter_id: str) -> int:
    return int(chapter_id.replace("CH-", ""))


def _wait_for_completion(worktree: Path, timeout_s: int):
    """轮询 .logs/ 目录，3 分钟无新日志写入视为 agent 运行结束。"""
    logs_dir = worktree / ".logs"
    idle_limit = 300  # 秒
    deadline = time.time() + timeout_s
    last_mtime = 0.0
    _tick = 0
    while time.time() < deadline:
        newest = 0.0
        if logs_dir.exists():
            for f in logs_dir.rglob("*.jsonl"):
                try:
                    mt = f.stat().st_mtime
                    if mt > newest:
                        newest = mt
                except OSError:
                    pass
        if newest > last_mtime:
            last_mtime = newest
            _tick = 0  # 有新日志，重置 tick
        elif last_mtime > 0 and (time.time() - last_mtime) >= idle_limit:
            print(f"[eval-diag] _wait_for_completion: idle {time.time() - last_mtime:.0f}s >= {idle_limit}s, returning True", flush=True)
            return True
        _tick += 1
        if _tick % 15 == 1:  # 每 ~30s 打印一次状态
            idle = (time.time() - last_mtime) if last_mtime > 0 else -1
            print(f"[eval-diag] _wait_for_completion: tick={_tick} idle={idle:.0f}s logs_dir_exists={logs_dir.exists()}", flush=True)
        time.sleep(2)
    print(f"[eval-diag] _wait_for_completion: deadline reached, returning False", flush=True)
    return False


def _copy_artifacts(worktree: Path, dest: Path, chapter_id: str):
    """复制本次产物到归档。"""
    import shutil
    num = _chapter_num(chapter_id)
    chapter_src = worktree / "chapters" / f"chapter_{num}.md"
    if chapter_src.exists():
        (dest / "chapters").mkdir(parents=True, exist_ok=True)
        shutil.copy(chapter_src, dest / "chapters" / chapter_src.name)
    ledger_src = worktree / "ledgers"
    if ledger_src.exists():
        shutil.copytree(ledger_src, dest / "ledgers", dirs_exist_ok=True)
    fin_src = worktree / "planning" / "finalizations"
    if fin_src.exists():
        (dest / "planning").mkdir(parents=True, exist_ok=True)
        shutil.copytree(fin_src, dest / "planning" / "finalizations", dirs_exist_ok=True)
    outline_src = worktree / "planning" / "outlines"
    if outline_src.exists():
        (dest / "planning").mkdir(parents=True, exist_ok=True)
        shutil.copytree(outline_src, dest / "planning" / "outlines", dirs_exist_ok=True)
    # .logs/ 走相对 worktree 路径，worktree teardown 会被删，这里抢救到归档用于诊断崩溃
    logs_src = worktree / ".logs"
    if logs_src.exists():
        shutil.copytree(logs_src, dest / ".logs", dirs_exist_ok=True)


def _format_review(judge_result) -> str:
    lines = [
        "---",
        f"result: {judge_result.result}",
        f"process_quality: {judge_result.process_quality}",
        f"overall: {judge_result.overall}",
        "---",
        "",
        "## reason",
        judge_result.reason,
        "",
        "## evidence",
    ]
    for ev in judge_result.evidence:
        lines.append(f"- {ev}")
    lines.append("")
    lines.append("## improvements")
    for imp in judge_result.improvements:
        lines.append(f"- {imp}")
    return "\n".join(lines) + "\n"


def _format_review_new(judge_result: Dict[str, Any]) -> str:
    """格式化新的 judge 结果（按 agent 分批发放）。"""
    lines = [
        "---",
        f"overall: {judge_result['overall']}",
        "---",
        "",
        "## by_agent",
    ]
    for agent, score in judge_result['by_agent'].items():
        lines.append(f"- {agent}: {score}分")
    lines.append("")
    lines.append("## reason")
    lines.append(judge_result['reason'])
    lines.append("")
    lines.append("## evidence")
    for ev in judge_result['evidence']:
        lines.append(f"- {ev}")
    lines.append("")
    lines.append("## improvements")
    for imp in judge_result['improvements']:
        lines.append(f"- {imp}")
    return "\n".join(lines) + "\n"


def run_case(case_dir: Path, run_root: Path, traces_root: Path, repo_root: Path,
             worktree_root: Path, judge_model: str, judge_client,
             baseline_metrics: Dict[str, Any],
             thresholds: Dict[str, int] = None,
             skip_judge: bool = False) -> Dict[str, Any]:
    """端到端跑一道题。"""
    thresholds = thresholds or DEFAULT_THRESHOLDS
    case = _load_case(case_dir)
    chapter_id = case["env"].get("chapter_id", "CH-011")
    timeout_s = int(case["meta"].get("timeout_s", 600))

    started_at = datetime.now().isoformat()
    run_id = f"{datetime.now().strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"
    run_dir = run_root / run_id
    artifact = RunArtifact(run_dir=run_dir, case_id=case["meta"].get("id", case_dir.name))
    artifact.ensure_dirs()

    wt_iso = WorktreeIsolation(repo_root=repo_root, worktree_root=worktree_root)
    n4j_iso = Neo4jIsolation(
        prod_database=os.environ.get("NEO4J_DATABASE", "neo4j"),
        neo4j_admin_bin=os.environ.get("NEO4J_ADMIN_BIN", "neo4j-admin"),
        neo4j_bin=os.environ.get("NEO4J_BIN", "neo4j"),
        prod_uri=os.environ.get("NEO4J_URI", "bolt://localhost:7687"),
        prod_password=os.environ.get("NEO4J_PASSWORD", ""),
        docker_container=os.environ.get("NEO4J_DOCKER_CONTAINER", ""),
    )

    try:
        print(f"[eval] 题目: {case_dir.name}  章节: {chapter_id}  超时: {timeout_s}s")
        print(f"[eval] 产物目录: {run_dir}")

        print("[eval] [1/7] 隔离环境: Neo4j dump ...")
        n4j_creds = n4j_iso.setup()
        wt_iso.neo4j_overrides = n4j_creds
        print("[eval] [2/7] 隔离环境: git worktree ...")
        worktree = wt_iso.setup()
        print(f"[eval]   worktree: {worktree}")

        print(f"[eval] [3/7] 跑被测程序 (timeout={timeout_s}s) ...")
        session_id = run_subject(worktree, case["task"], timeout_s, traces_root, chapter_id,
                                out_dir=run_dir / "artifacts")
        print(f"[eval]   session: {session_id}")
        session = parse_trace_session(traces_root, session_id)

        for_judge_text = render_for_judge(session)
        for_judge_by_agent = render_for_judge_by_agent(session)
        transcript_jsonl = ""
        session_file = session.find_session_file(traces_root)
        if session_file:
            transcript_jsonl = session_file.read_text(encoding="utf-8")
        artifact.write_transcript(transcript_jsonl, for_judge_text)

        # 复制产物
        _copy_artifacts(worktree, run_dir / "artifacts", chapter_id)

        print("[eval] [4/7] 确定性评分 ...")
        art_report = ArtifactScorer(chapter_id=chapter_id, thresholds=thresholds).score(run_dir / "artifacts")
        metric_report = MetricDeltaScorer(baseline_metrics=baseline_metrics, thresholds=thresholds).score(
            session, artifact_complete=art_report.complete
        )
        print(f"[eval]   artifact={art_report.score} (complete={art_report.complete})  metric={metric_report.score} (skipped={metric_report.skipped}/{metric_report.skip_reason})")

        if skip_judge:
            print("[eval] [5/7] Judge 评分已跳过")
            judge_result = {"overall": 0, "by_agent": {}, "reason": "skipped", "evidence": [], "improvements": []}
        else:
            print(f"[eval] [5/7] Judge 评分 (model={judge_model}) ...")
            judge_result = judge_run(
                rubric_text=case["rubric"],
                for_judge_by_agent=for_judge_by_agent,
                model=judge_model,
                client=judge_client,
            )
            print(f"[eval]   judge.overall={judge_result['overall']}  by_agent={judge_result['by_agent']}")

        print("[eval] [6/7] 合成分数 ...")
        score = compose_score(art_report.score, metric_report.score, metric_report.skipped, judge_result['overall'], judge_skipped=skip_judge)
        score["deterministic"]["artifact_checks"] = art_report.checks
        score["deterministic"]["metric_delta_skip_reason"] = metric_report.skip_reason
        score["metric_delta"] = {
            "score": metric_report.score,
            "skipped": metric_report.skipped,
            "skip_reason": metric_report.skip_reason,
            "session": metric_report.session,
            "checks": metric_report.checks,
            "dryrun_check": metric_report.dryrun_check,
            "by_agent": metric_report.by_agent,
            "deductions": metric_report.deductions,
        }
        score["judge"]["by_agent"] = judge_result['by_agent']
        score["summary"] = judge_result['reason']

        print("[eval] [7/7] 归档产物 ...")
        artifact.write_score(score)
        if not skip_judge:
            artifact.write_review(_format_review_new(judge_result))
        workflow_rev = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo_root, capture_output=True, text=True).stdout.strip()
        artifact.write_meta(workflow_rev, started_at, datetime.now().isoformat())

        print(f"[eval] 完成: {score['result'].upper()} (score={score['trial_score']})")
        return score
    finally:
        print("[eval] 清理: teardown worktree + Neo4j ...")
        wt_iso.teardown()
        n4j_iso.teardown()
        print("[eval] 清理完成")


def load_baseline(case_id: str, baselines_root: Path):
    """从 baselines/<case_id>/metrics.json 读基线执行指标。无文件返回空 dict。"""
    metrics_path = baselines_root / case_id / "metrics.json"
    if metrics_path.exists():
        return json.loads(metrics_path.read_text(encoding="utf-8"))
    return {}


def build_judge_client():
    """构造 Anthropic client，复用项目现有 model_runtime 的配置。"""
    from anthropic import Anthropic
    base_url = os.environ.get("ANTHROPIC_BASE_URL")
    kwargs = {"api_key": os.environ.get("ANTHROPIC_API_KEY", "")}
    if base_url:
        kwargs["base_url"] = base_url
    return Anthropic(**kwargs)


def resume_case(case_dir: Path, run_dir: Path, traces_root: Path,
                judge_model: str, judge_client,
                baseline_metrics: Dict[str, Any],
                thresholds: Optional[Dict[str, int]] = None,
                skip_judge: bool = False) -> Dict[str, Any]:
    """从已有 run 目录重跑评分（跳过隔离和被测程序）。"""
    thresholds = thresholds or DEFAULT_THRESHOLDS
    case = _load_case(case_dir)
    chapter_id = case["env"].get("chapter_id", "CH-011")

    artifact = RunArtifact(run_dir=run_dir, case_id=case["meta"].get("id", case_dir.name))

    # 找 session（取 traces 最新）
    session_id = _latest_session_id(traces_root)
    session = parse_trace_session(traces_root, session_id)

    # 生成按 agent 拆分的 transcript
    for_judge_by_agent = render_for_judge_by_agent(session)

    print(f"[resume] 题目: {case_dir.name}  章节: {chapter_id}  run: {run_dir.name}")
    print(f"[resume] session: {session_id}")

    print("[resume] [1/3] 确定性评分 ...")
    art_report = ArtifactScorer(chapter_id=chapter_id, thresholds=thresholds).score(run_dir / "artifacts")
    metric_report = MetricDeltaScorer(baseline_metrics=baseline_metrics, thresholds=thresholds).score(
        session, artifact_complete=art_report.complete
    )
    print(f"[resume]   artifact={art_report.score} (complete={art_report.complete})  metric={metric_report.score} (skipped={metric_report.skipped}/{metric_report.skip_reason})")

    if skip_judge:
        print("[resume] [2/3] Judge 评分已跳过")
        judge_result = {"overall": 0, "by_agent": {}, "reason": "skipped", "evidence": [], "improvements": []}
    else:
        print(f"[resume] [2/3] Judge 评分 (model={judge_model}) ...")
        judge_result = judge_run(
            rubric_text=case["rubric"],
            for_judge_by_agent=for_judge_by_agent,
            model=judge_model,
            client=judge_client,
        )
        print(f"[resume]   judge.overall={judge_result['overall']}  by_agent={judge_result['by_agent']}")

    print("[resume] [3/3] 合成分数 ...")
    score = compose_score(art_report.score, metric_report.score, metric_report.skipped, judge_result['overall'], judge_skipped=skip_judge)
    score["deterministic"]["artifact_checks"] = art_report.checks
    score["deterministic"]["metric_delta_skip_reason"] = metric_report.skip_reason
    score["metric_delta"] = {
        "score": metric_report.score,
        "skipped": metric_report.skipped,
        "skip_reason": metric_report.skip_reason,
        "session": metric_report.session,
        "checks": metric_report.checks,
        "dryrun_check": metric_report.dryrun_check,
        "by_agent": metric_report.by_agent,
        "deductions": metric_report.deductions,
    }
    score["judge"]["by_agent"] = judge_result['by_agent']
    score["summary"] = judge_result['reason']

    # 归档（覆盖 score 和 review）
    artifact.write_score(score)
    if not skip_judge:
        artifact.write_review(_format_review_new(judge_result))

    print(f"[resume] 完成: {score['result'].upper()} (score={score['trial_score']})")
    return score


def main() -> int:
    parser = argparse.ArgumentParser(description="评测执行引擎")
    parser.add_argument("case_dir", help="题目录路径，如 evals/cases/write-ch-012")
    parser.add_argument("--run-root", default="evals/runs")
    parser.add_argument("--traces-root", default=".traces")
    parser.add_argument("--repo-root", default=".")
    parser.add_argument("--worktree-root", default=".eval-worktrees")
    parser.add_argument("--baselines-root", default="evals/baselines")
    parser.add_argument("--judge-model", default=os.environ.get("MODEL_ID", "claude-haiku-4-5"))
    parser.add_argument("--resume", metavar="RUN_DIR", help="从已有 run 目录重跑评分（跳过隔离和被测程序）")
    parser.add_argument("--skip-judge", action="store_true", help="跳过 Judge 评分，只跑确定性评分")
    args = parser.parse_args()

    case_dir = Path(args.case_dir)
    case_id = case_dir.name
    baseline_metrics = load_baseline(case_id, Path(args.baselines_root))
    client = build_judge_client() if not args.skip_judge else None

    if args.resume:
        run_dir = Path(args.resume)
        if not run_dir.is_absolute():
            run_dir = Path(args.run_root) / run_dir
        score = resume_case(
            case_dir=case_dir,
            run_dir=run_dir,
            traces_root=Path(args.traces_root),
            judge_model=args.judge_model,
            judge_client=client,
            baseline_metrics=baseline_metrics,
            skip_judge=args.skip_judge,
        )
    else:
        score = run_case(
            case_dir=case_dir,
            run_root=Path(args.run_root),
            traces_root=Path(args.traces_root),
            repo_root=Path(args.repo_root),
            worktree_root=Path(args.worktree_root),
            judge_model=args.judge_model,
            judge_client=client,
            baseline_metrics=baseline_metrics,
            skip_judge=args.skip_judge,
        )
    print(json.dumps(score, ensure_ascii=False, indent=2))
    return 0 if score["result"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
