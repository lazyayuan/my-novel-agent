"""基于纯文件系统的默认记忆组件。

未配置 OpenViking 时的记忆实现：每条记忆一个 Markdown 文件（YAML
frontmatter），MEMORY.md 作紧凑索引；召回与提取各用写作模型做一次
结构化 JSON 调用（经构造注入的 model_call）。
"""

from __future__ import annotations

import datetime
import json
import re
import threading
import time
from pathlib import Path
from typing import Any
from typing import Optional

import yaml


MEMORY_TYPES = ("user", "feedback", "project", "reference")
MEMORY_OWNER_FIELD = "memory_owner"
MEMORY_OWNERS = ("lead_agent", "plan_agent", "writer_agent", "graph_agent")
INDEX_FILENAME = "MEMORY.md"
MAX_SELECTED_MEMORIES = 5
# 召回候选上限：按 mtime 最新截断，防止清单过长挤占上下文
RECALL_CANDIDATE_LIMIT = 200
# 节流门阈值：与 Claude Code extractMemories.ts 同构保留门结构，恒为 1（每轮通过）
EXTRACTION_THROTTLE_TURNS = 1

RECALL_SYSTEM_PROMPT = (
    "你是小说写作 agent 的记忆检索模块。"
    "根据当前查询，从记忆清单中选出真正相关的记忆文件；没有相关的就不选。"
    "只输出 JSON，不要输出任何其他内容。"
)

_STALENESS_NOTE = (
    "来源：本地文件记忆。以下记忆是过去会话的时间点观察，不是当前事实权威；"
    "与章节、账本、图谱等现状冲突时，以现状为准。"
)

EXTRACTION_INSTRUCTION_TEMPLATE = """[记忆提取指令]
请只分析以上对话中最近的 {window} 条新消息；你只能使用这些新消息的内容来更新记忆，
更早的对话仅可用于理解新消息中的指代与上下文。
请从中提取值得跨会话长期保留的信息。

规则：
1. 只记录以下四类：
   - user：用户的稳定偏好、习惯或身份信息。
   - feedback：用户对 agent 行为的纠正或肯定；正文必须包含 **Why:** 与 **How to apply:** 两部分。
   - project：小说项目的决策、方向或里程碑；相对日期必须换算为绝对日期（今天是 {today}）；正文必须包含 **Why:** 与 **How to apply:** 两部分。
   - reference：外部系统或资源的指针。
2. 禁止记录：图谱事实、账本内容、章节正文与大纲（这些以图谱和文件系统为权威），以及可从日志或会话历史恢复的临时状态。
3. 对话中 <novel_memory> 与 </novel_memory> 标签内是已注入的上下文记忆块，只用于理解指代，不要将其内容提取为新记忆。
4. 对照已有记忆清单：同一主题已存在时，复用其 filename 更新该文件，不要新建重复文件。
5. 删除过时记忆：仅当新消息**明确推翻**某条已有记忆（用户撤回/纠正，或新事实与之直接矛盾）时，把它列入 removals 输出；拿不准时用更新而不是删除。
6. 没有值得记录的内容时输出 {{"memories": []}}。
7. 可选的 memory_owner 表示记忆归属，只能填写 lead_agent、plan_agent、writer_agent 或 graph_agent；
   省略 memory_owner 或填写空值表示共享记忆。不要填写其他归属值。

已有记忆清单：
{manifest}

只输出 JSON，格式：
{{"memories": [{{"filename": "xxx.md", "type": "user|feedback|project|reference", "name": "简短名称", "description": "一行描述", "content": "记忆正文", "memory_owner": "lead_agent|plan_agent|writer_agent|graph_agent（可选，省略表示共享）"}}], "removals": ["被推翻的已有记忆文件名.md"]}}"""


def sanitize_project_key(workdir_text: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "-", str(workdir_text)).strip("-")


def default_memory_root(workdir, home=None) -> Path:
    home_path = Path(home) if home else Path.home()
    key = sanitize_project_key(str(Path(workdir)))
    return home_path / ".novel-agent" / "projects" / key / "memory"


def _memory_agent_name(agent: str) -> str:
    """将记忆运行时的 lead 别名归一化为消息总线使用的 agent 名。"""
    normalized = str(agent or "").strip()
    return "lead_agent" if normalized == "lead" else normalized


def parse_memory_file(text: str) -> tuple[dict, str]:
    """解析记忆文件，返回 (frontmatter dict, body)。无 frontmatter 时 meta 为空。"""
    lines = str(text or "").splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, str(text or "")
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            meta_text = "\n".join(lines[1:idx])
            body = "\n".join(lines[idx + 1:])
            try:
                meta = yaml.safe_load(meta_text) or {}
            except yaml.YAMLError:
                meta = {}
            if not isinstance(meta, dict):
                meta = {}
            return meta, body.strip()
    return {}, str(text or "")


def _parse_json_object(text: str) -> dict:
    candidate = str(text or "").strip()
    if candidate.startswith("```"):
        candidate = re.sub(r"^```[a-zA-Z0-9]*\s*", "", candidate)
        candidate = re.sub(r"\s*```$", "", candidate)
    start = candidate.find("{")
    end = candidate.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("no JSON object found")
    parsed = json.loads(candidate[start:end + 1])
    if not isinstance(parsed, dict):
        raise ValueError("JSON root is not an object")
    return parsed


class FileMemoryRuntime:
    """默认文件记忆运行时：Markdown 记忆文件 + 模型召回/提取。"""

    def __init__(
        self,
        *,
        workdir,
        model_call=None,
        log_event=None,
        home=None,
        enabled: bool = True,
    ):
        self.workdir = Path(workdir)
        self.memory_dir = default_memory_root(self.workdir, home=home)
        self.path = str(self.memory_dir)
        self._model_call = model_call
        self._log_event = log_event
        self.enabled = bool(enabled)
        self.ready = False
        self.session_id = ""
        self.last_error = ""
        self.last_search = {}
        self.last_commit = {}
        self._state_lock = threading.Lock()
        # per-agent 增量提取状态：游标/压缩标志/trailing/worker/节流/代数/已注入排除集
        self._slots: dict = {}
        self._slot("lead")

    def _slot(self, agent: str) -> dict:
        """按 agent 槽位返回提取状态；不存在时创建（默认游标 0、空排除集）。"""
        slot = self._slots.get(agent)
        if slot is None:
            slot = {
                "cursor": 0,
                "compacted": False,
                "trailing_requested": False,
                "worker": None,
                "turns_since_last_extraction": 0,
                "generation": 0,
                "injected": set(),
            }
            self._slots[agent] = slot
        return slot

    @property
    def _cursor(self) -> int:
        return self._slot("lead")["cursor"]

    @_cursor.setter
    def _cursor(self, value: int) -> None:
        self._slot("lead")["cursor"] = int(value)

    @property
    def _compacted(self) -> bool:
        return self._slot("lead")["compacted"]

    @_compacted.setter
    def _compacted(self, value: bool) -> None:
        self._slot("lead")["compacted"] = bool(value)

    # === Protocol 基础面 ===

    def is_configured(self) -> bool:
        return True

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = bool(enabled)

    def start_session(self, session_id: str) -> dict:
        self.session_id = str(session_id or "").strip()
        self.ready = True
        self.last_error = ""
        self.last_search = {}
        self.last_commit = {}
        return {"ok": True, "memory_dir": str(self.memory_dir)}

    def sync_message(self, role: str, content: Any) -> dict:
        return {"ok": False, "skipped": "noop"}

    def record_used(self, contexts: list) -> dict:
        return {"ok": False, "skipped": "noop"}

    # === 召回 ===

    def prepare_turn(self, query: str, agent: str = "lead") -> dict:
        if not self.enabled:
            return {"ok": False, "skipped": "disabled"}
        try:
            entries = [
                entry for entry in self._load_manifest()
                if self._entry_visible_to_agent(entry, agent)
            ]
        except Exception as exc:
            self.last_error = str(exc)
            return {"ok": False, "error": str(exc)}
        if not entries:
            self.last_search = {"query": str(query or ""), "memory_count": 0, "injected_count": 0}
            return {"ok": True, "memory_block": "", "used_contexts": [], "result": {"memories": []}}
        known = {entry["file"] for entry in entries}
        slot = self._slot(agent)
        excluded = set(slot.get("injected", set()))
        try:
            selected = self._select_memories(str(query or ""), entries, known, excluded)
        except Exception as exc:
            self.last_error = str(exc)
            return {"ok": False, "error": str(exc)}
        used_entries = [entry for entry in entries if entry["file"] in selected]
        # 注入后记入该 agent 槽位的排除集：同会话不重复注入同一记忆文件
        slot["injected"].update(selected)
        memory_block = self._render_memory_block(used_entries)
        self.last_error = ""
        self.last_search = {
            "query": str(query or ""),
            "memory_count": len(entries),
            "injected_count": len(used_entries),
        }
        return {
            "ok": True,
            "memory_block": memory_block,
            "used_contexts": [entry["file"] for entry in used_entries],
            "result": {"memories": [dict(entry) for entry in used_entries]},
        }

    def _select_memories(self, query: str, entries: list, known: set, excluded: set = None) -> list:
        if self._model_call is None:
            return []
        excluded = set(excluded or ())
        # 按 mtime 最新截断候选清单，只让模型在最近 RECALL_CANDIDATE_LIMIT 条内选择
        recent = sorted(
            entries, key=lambda e: self._mtime_of(e["file"]), reverse=True
        )[:RECALL_CANDIDATE_LIMIT]
        manifest_text = "\n".join(
            f"{idx}. {entry['file']} — {entry['name']}：{entry['description']}"
            f"（{entry['type']}）（{self._relative_age(entry['file'])}）"
            for idx, entry in enumerate(recent, 1)
        )
        prompt = (
            f"当前查询：{query}\n\n"
            f"记忆清单：\n{manifest_text}\n\n"
            f"选出与当前查询相关的记忆文件（最多 {MAX_SELECTED_MEMORIES} 个），"
            '输出 JSON：{"selected_memories": ["文件名.md", ...]}。'
        )
        if excluded:
            excluded_text = "、".join(sorted(excluded))
            prompt += (
                "\n\n以下记忆已在当前上下文中（最近注入过），不要重复选择：\n"
                f"{excluded_text}"
            )
        raw = self._model_call(
            system=RECALL_SYSTEM_PROMPT,
            messages=[{"role": "user", "content": prompt}],
            trace_meta={"purpose": "recall"},
        )
        try:
            parsed = _parse_json_object(raw)
        except (ValueError, json.JSONDecodeError):
            return []
        picked = []
        for item in parsed.get("selected_memories") or []:
            name = str(item or "").strip()
            if name in known and name not in excluded and name not in picked:
                picked.append(name)
            if len(picked) >= MAX_SELECTED_MEMORIES:
                break
        return picked

    def _render_memory_block(self, entries: list) -> str:
        if not entries:
            return ""
        lines = ["<novel_memory>", _STALENESS_NOTE, ""]
        for entry in entries:
            meta, body = self._read_memory_file(entry["file"])
            if not body:
                continue
            name = str(meta.get("name") or entry["name"] or entry["file"])
            mtype = str(meta.get("type") or entry["type"] or "memory")
            lines.append(f"### {name}（{mtype}）（{self._relative_age(entry['file'])}）")
            lines.append(body.strip())
            lines.append("")
        if len(lines) <= 3:
            return ""
        lines.append("</novel_memory>")
        return "\n".join(lines)

    def _mtime_of(self, filename: str) -> float:
        try:
            return (self.memory_dir / filename).stat().st_mtime
        except OSError:
            return 0.0

    def _relative_age(self, filename: str) -> str:
        """文件最后写入距今的粗略天数描述（纯天粒度）。"""
        days = int((time.time() - self._mtime_of(filename)) // 86400)
        if days <= 0:
            return "today"
        return f"{days} days ago"

    def _read_memory_file(self, filename: str) -> tuple[dict, str]:
        path = self.memory_dir / filename
        if not path.is_file():
            return {}, ""
        return parse_memory_file(path.read_text(encoding="utf-8"))

    # === manifest ===

    def _load_manifest(self) -> list:
        if not self.memory_dir.is_dir():
            return []
        entries = self._load_index_entries()
        if entries:
            return entries
        return self._scan_memory_files()

    def _entry_visible_to_agent(self, entry: dict, agent: str) -> bool:
        owner = str(entry.get(MEMORY_OWNER_FIELD) or "").strip()
        if not owner:
            return True
        return owner in MEMORY_OWNERS and owner == _memory_agent_name(agent)

    def _load_index_entries(self) -> list:
        index_path = self.memory_dir / INDEX_FILENAME
        if not index_path.is_file():
            return []
        entries = []
        pattern = re.compile(r"^\s*-\s*\[(?P<name>[^\]]+)\]\((?P<file>[^)]+)\)\s*(?:—|--)?\s*(?P<desc>.*)$")
        for line in index_path.read_text(encoding="utf-8").splitlines():
            match = pattern.match(line)
            if not match:
                continue
            filename = match.group("file").strip()
            if not filename or filename == INDEX_FILENAME:
                continue
            if not (self.memory_dir / filename).is_file():
                continue
            meta, _ = self._read_memory_file(filename)
            entries.append({
                "file": filename,
                "name": str(meta.get("name") or match.group("name").strip()),
                "description": str(meta.get("description") or match.group("desc").strip()),
                "type": str(meta.get("type") or "memory"),
                MEMORY_OWNER_FIELD: str(meta.get(MEMORY_OWNER_FIELD) or "").strip(),
            })
        return entries

    def _scan_memory_files(self) -> list:
        entries = []
        for path in sorted(self.memory_dir.glob("*.md")):
            if path.name == INDEX_FILENAME:
                continue
            meta, _ = parse_memory_file(path.read_text(encoding="utf-8"))
            entries.append({
                "file": path.name,
                "name": str(meta.get("name") or path.stem),
                "description": str(meta.get("description") or ""),
                "type": str(meta.get("type") or "memory"),
                MEMORY_OWNER_FIELD: str(meta.get(MEMORY_OWNER_FIELD) or "").strip(),
            })
        return entries

    # === 增量提取：游标与触发判断 ===

    def note_compaction(self, agent: str = "lead") -> None:
        """history 被压缩流水线原地删改后调用：下次提取窗口从 0 兜底。"""
        self._slot(agent)["compacted"] = True

    def reset_cursor(self, messages: Optional[list], agent: str = "lead") -> None:
        """history 被替换（novel_new/restore、session_new/切换）时把游标置到新列表末尾。

        被替换的消息上一进程/阶段已见过，不重新提取；不触发提取。
        会话替换同时清空该 agent 槽位的已注入排除集（上下文已重置，记忆可重新注入）。
        """
        slot = self._slot(agent)
        transcript = [m for m in (messages or []) if isinstance(m, dict)]
        slot["cursor"] = len(transcript)
        slot["compacted"] = False
        slot["generation"] += 1
        slot["injected"].clear()
        with self._state_lock:
            slot["trailing_requested"] = False

    def count_new_messages(self, messages: Optional[list], agent: str = "lead") -> int:
        """游标之后新增的 user/assistant 消息数（跳过 tool 等其他角色）。

        压缩标志在此消费：压缩原地删改 history 会使长度游标失效，兜底把
        游标重置为 0，窗口覆盖压缩后的完整列表（摘要 + 保护尾部 + 新增）。
        """
        slot = self._slot(agent)
        if slot["compacted"]:
            slot["cursor"] = 0
            slot["compacted"] = False
        transcript = [m for m in (messages or []) if isinstance(m, dict)]
        return sum(
            1 for m in transcript[slot["cursor"]:]
            if m.get("role") in ("user", "assistant")
        )

    def _window_has_user_direct(self, messages: Optional[list], agent: str) -> bool:
        """游标后窗口内是否存在用户直发消息（user_input 渲染为 <user_direct_message>）。"""
        slot = self._slot(agent)
        transcript = [m for m in (messages or []) if isinstance(m, dict)]
        for m in transcript[slot["cursor"]:]:
            if m.get("role") != "user":
                continue
            content = m.get("content")
            text = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)
            if "<user_direct_message>" in str(text):
                return True
        return False

    def on_round_end(self, *, messages: Optional[list] = None, system: str = "",
                     tools: Optional[list] = None, agent: str = "lead") -> dict:
        """每轮回复结束的自动判断：游标后有新消息即触发提取。

        lead 槽位行为与之前一致（游标后新 user/assistant 消息即触发）。
        teammate 槽位仅当窗口内含用户直发消息（<user_direct_message>）时触发；
        无用户直发的轮（lead 任务、队友消息、写作过程）不触发也不推进游标。

        节流门结构与 Claude Code extractMemories.ts 同构，阈值恒为 1
        （每轮通过）；trailing 在 _extract_loop 内跳门直接执行。
        """
        if not self.enabled:
            return {"ok": False, "skipped": "disabled"}
        if self._model_call is None:
            return {"ok": False, "skipped": "no_model"}
        new_count = self.count_new_messages(messages, agent=agent)
        if new_count == 0:
            return {"ok": False, "skipped": "no_new_messages"}
        # teammate：仅用户直发消息触发提取
        if agent != "lead" and not self._window_has_user_direct(messages, agent):
            return {"ok": False, "skipped": "no_user_input"}
        slot = self._slot(agent)
        slot["turns_since_last_extraction"] += 1
        if slot["turns_since_last_extraction"] < EXTRACTION_THROTTLE_TURNS:
            return {"ok": False, "skipped": "throttled"}
        slot["turns_since_last_extraction"] = 0
        return self._request_extraction(messages, system, tools, agent=agent, reason="round")

    def _request_extraction(self, messages: Optional[list], system: str,
                            tools: Optional[list], *, agent: str, reason: str) -> dict:
        """并发合并入口：在跑则只暂存 trailing，任意时刻每 agent 最多 1 在跑 + 1 trailing。"""
        slot = self._slot(agent)
        with self._state_lock:
            if slot["worker"] is not None and slot["worker"].is_alive():
                slot["trailing_requested"] = True
                return {"ok": True, "async": True, "merged": "trailing"}
            worker = threading.Thread(
                target=self._extract_loop,
                args=(messages, str(system or ""), tools, agent, reason),
                daemon=True,
            )
            slot["worker"] = worker
            worker.start()
        return {"ok": True, "async": True}

    # === 提取 ===

    def commit(self, *, allow_disabled: bool = True, messages: Optional[list] = None,
               system: str = "", tools: Optional[list] = None, agent: str = "lead") -> dict:
        """手动强制增量提取（/memory commit）：游标到尾部，语义与自动触发一致。"""
        if not allow_disabled and not self.enabled:
            return {"ok": False, "skipped": "disabled"}
        transcript = [m for m in (messages or []) if isinstance(m, dict)]
        if not transcript:
            return {"ok": False, "skipped": "no_messages"}
        if self._model_call is None:
            return {"ok": False, "skipped": "no_model"}
        return self._request_extraction(messages, system, tools, agent=agent, reason="manual")

    def wait_pending(self, timeout: Optional[float] = None) -> None:
        for slot in self._slots.values():
            worker = slot.get("worker")
            if worker is not None:
                worker.join(timeout=timeout)

    def _extract_loop(self, messages: Optional[list], system: str,
                      tools: Optional[list], agent: str, reason: str) -> None:
        """单次提取 + trailing 合并：跑完后若有暂存触发，用最新 history 再跑一次。"""
        is_trailing = False
        current_reason = reason
        while True:
            self._run_one_extraction(messages, system, tools, agent=agent,
                                     reason=current_reason, is_trailing=is_trailing)
            slot = self._slot(agent)
            with self._state_lock:
                if slot["trailing_requested"]:
                    slot["trailing_requested"] = False
                    is_trailing = True
                    current_reason = "trailing"
                    continue
                break

    def _run_one_extraction(self, messages: Optional[list], system: str,
                            tools: Optional[list], *, agent: str,
                            reason: str, is_trailing: bool) -> None:
        """一次提取：快照 → 模型调用 → 落盘 → 成功才推进游标。"""
        slot = self._slot(agent)
        try:
            new_count = self.count_new_messages(messages, agent=agent)
            if new_count == 0:
                # trailing 与会话替换竞态、重复手动 commit 等场景：窗口为空则不发模型调用
                return
            generation = slot["generation"]
            snapshot = [m for m in (messages or []) if isinstance(m, dict)]
            entries = [
                entry for entry in self._load_manifest()
                if self._entry_visible_to_agent(entry, agent)
            ]
            manifest_text = "\n".join(
                f"- {entry['file']} — {entry['name']}：{entry['description']}"
                f"（归属：{entry.get(MEMORY_OWNER_FIELD) or 'shared'}）"
                for entry in entries
            ) or "（无）"
            instruction = EXTRACTION_INSTRUCTION_TEMPLATE.format(
                today=datetime.date.today().isoformat(),
                manifest=manifest_text,
                window=new_count,
            )
            call_kwargs = {
                "system": system,
                "messages": snapshot + [{"role": "user", "content": instruction}],
                "trace_meta": {
                    "purpose": "extraction",
                    "reason": reason,
                    "window": new_count,
                    "trailing": is_trailing,
                    "agent": agent,
                },
            }
            if tools is not None:
                call_kwargs["tools"] = tools
            raw = self._model_call(**call_kwargs)
            parsed = _parse_json_object(raw)
            owner_errors = self._memory_owner_errors(parsed.get("memories") or [])
            if owner_errors:
                correction_call = dict(call_kwargs)
                correction_call["messages"] = (
                    list(call_kwargs["messages"])
                    + [{"role": "assistant", "content": str(raw)}]
                    + [{
                        "role": "user",
                        "content": (
                            "你上一次输出包含非法的 memory_owner。请只修正这些归属值后重新输出完整 JSON，"
                            "不要输出解释文字。允许值只有 lead_agent、plan_agent、writer_agent、graph_agent；"
                            "省略或留空表示共享。校验错误：" + "; ".join(owner_errors)
                        ),
                    }]
                )
                correction_call["trace_meta"] = {
                    **call_kwargs["trace_meta"],
                    "correction": True,
                }
                raw = self._model_call(**correction_call)
                parsed = _parse_json_object(raw)
                owner_errors = self._memory_owner_errors(parsed.get("memories") or [])
            written, removed, skipped = self._apply_memory_actions(
                parsed.get("memories") or [], removals=parsed.get("removals") or [], agent=agent
            )
            # 提取期间会话被替换（generation 变化）则作废推进，避免游标越过新 history
            if generation == slot["generation"]:
                slot["cursor"] = len(snapshot)
            self.last_error = ""
            self.last_commit = {"written": written, "removed": removed, "skipped": skipped}
            self._emit("memory_commit_done", {
                "written": written, "removed": removed, "skipped": skipped,
                "reason": reason, "trailing": is_trailing, "window": new_count,
            })
            if owner_errors:
                self._emit("memory_warning", {
                    "phase": "owner_validation",
                    "errors": owner_errors,
                    "reason": reason,
                    "trailing": is_trailing,
                })
        except Exception as exc:
            self.last_error = str(exc)
            self.last_commit = {"error": str(exc)}
            self._emit("memory_error", {
                "phase": "extract", "error": str(exc),
                "reason": reason, "trailing": is_trailing,
            })

    def _memory_owner_errors(self, items: list) -> list[str]:
        errors = []
        for index, item in enumerate(items):
            if not isinstance(item, dict) or MEMORY_OWNER_FIELD not in item:
                continue
            owner = str(item.get(MEMORY_OWNER_FIELD) or "").strip()
            if owner and owner not in MEMORY_OWNERS:
                errors.append(
                    f"memories[{index}].{MEMORY_OWNER_FIELD}={owner!r}"
                )
        return errors

    def _apply_memory_actions(self, items: list, removals: list = None,
                              agent: str = "lead") -> tuple[list, list, int]:
        written = []
        removed = []
        skipped = 0
        all_entries = self._load_manifest()
        visible_files = {
            entry["file"] for entry in all_entries
            if self._entry_visible_to_agent(entry, agent)
        }
        existing_files = {entry["file"] for entry in all_entries}
        for item in items:
            if not isinstance(item, dict):
                skipped += 1
                continue
            filename = self._safe_filename(item.get("filename"))
            mtype = str(item.get("type") or "").strip()
            name = " ".join(str(item.get("name") or "").split())
            description = " ".join(str(item.get("description") or "").split())
            content = str(item.get("content") or "").strip()
            owner = str(item.get(MEMORY_OWNER_FIELD) or "").strip()
            if (
                not filename
                or mtype not in MEMORY_TYPES
                or not name
                or not content
                or (owner and owner not in MEMORY_OWNERS)
                or (filename in existing_files and filename not in visible_files)
            ):
                skipped += 1
                continue
            self._write_memory_file(
                filename, name=name, description=description, mtype=mtype,
                body=content, owner=owner,
            )
            written.append(filename)
        known = visible_files
        for name in removals or []:
            filename = self._safe_filename(name)
            if not filename or filename not in known:
                skipped += 1
                continue
            (self.memory_dir / filename).unlink(missing_ok=True)
            removed.append(filename)
        if written or removed:
            self._rebuild_index()
        return written, removed, skipped

    def _safe_filename(self, value) -> str:
        name = str(value or "").strip().replace("\\", "/")
        if not name or name != Path(name).name:
            return ""
        if not name.lower().endswith(".md"):
            name += ".md"
        if name.lower() == INDEX_FILENAME.lower():
            return ""
        return name

    def _write_memory_file(self, filename: str, *, name: str, description: str,
                           mtype: str, body: str, owner: str = "") -> None:
        self.memory_dir.mkdir(parents=True, exist_ok=True)
        owner_line = f"{MEMORY_OWNER_FIELD}: {owner}\n" if owner else ""
        text = (
            f"---\nname: {name}\ndescription: {description}\n"
            f"type: {mtype}\n{owner_line}---\n\n{body}\n"
        )
        (self.memory_dir / filename).write_text(text, encoding="utf-8")

    def _rebuild_index(self) -> None:
        entries = self._scan_memory_files()
        lines = ["# 记忆索引", ""]
        lines.extend(f"- [{entry['name']}]({entry['file']}) — {entry['description']}" for entry in entries)
        self.memory_dir.mkdir(parents=True, exist_ok=True)
        (self.memory_dir / INDEX_FILENAME).write_text("\n".join(lines) + "\n", encoding="utf-8")

    def _emit(self, event: str, payload: dict) -> None:
        if self._log_event is None:
            return
        try:
            self._log_event(event, "memory", payload)
        except Exception:
            pass

    # === 状态 ===

    def status_snapshot(self) -> dict:
        try:
            memory_count = len(self._load_manifest())
        except Exception:
            memory_count = 0
        return {
            "implementation": "file",
            "configured": True,
            "enabled": self.enabled,
            "ready": self.ready,
            "session_id": self.session_id,
            "memory_dir": str(self.memory_dir),
            "memory_count": memory_count,
            "last_error": self.last_error,
            "last_search": dict(self.last_search),
            "last_commit": dict(self.last_commit),
        }

    def render_status(self) -> str:
        state = self.status_snapshot()
        lines = [
            "implementation: file",
            f"enabled: {'on' if state['enabled'] else 'off'}",
            f"session_id: {state['session_id'] or '(none)'}",
            f"memory_dir: {state['memory_dir']}",
            f"memory_count: {state['memory_count']}",
        ]
        if state["last_search"]:
            lines.append(f"last_search: {json.dumps(state['last_search'], ensure_ascii=False)}")
        if state["last_commit"]:
            lines.append(f"last_commit: {json.dumps(state['last_commit'], ensure_ascii=False)}")
        if state["last_error"]:
            lines.append(f"last_error: {state['last_error']}")
        return "\n".join(lines)
