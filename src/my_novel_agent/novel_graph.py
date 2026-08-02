from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from my_novel_agent.story_time import validate_timeline_order
from my_novel_agent.story_time import validate_timepoint_fields

try:
    from neo4j import GraphDatabase
except ImportError:  # pragma: no cover - exercised only when dependency is absent.
    GraphDatabase = None


NODE_KIND_DESCRIPTIONS = {
    "Novel": "作品根节点，承载全书范围上下文。",
    "Volume": "卷级结构节点，用于组织章节。",
    "Chapter": "章节节点，对应 CH-### 叙事单元。",
    "Scene": "场景节点，承载章节内局部事件上下文。",
    "Timeline": "时间线节点，主时间线通常为 TL-MAIN。",
    "TimePoint": "时间点节点，锚定事件与状态时间位置。",
    "TimeSpan": "时间段节点，表示持续区间。",
    "Event": "事件节点，记录剧情动作与发生事实。",
    "Character": "角色节点，表示人物主体。",
    "Faction": "组织节点，表示阵营或团体。",
    "Location": "地点节点，表示空间场所。",
    "Item": "物件节点，表示关键道具或资源。",
    "Concept": "概念节点，表示抽象设定或命题。",
    "WorldRule": "规则节点，表示世界观约束。",
    "State": "状态节点，表示主体在某时段的状态值。",
    "Truth": "真相节点，表示客观事实断言。",
    "Belief": "认知节点，表示角色主观信念。",
    "Secret": "秘密节点，表示尚未公开的信息。",
    "InfoGap": "信息缺口节点，表示待补齐的问题位。",
    "LedgerRef": "台账引用节点，连接图与三类台账条目。",
    "Hook": "钩子节点，表示伏笔触发点。",
    "Payoff": "回收节点，表示伏笔兑现点。",
}

NODE_KINDS = set(NODE_KIND_DESCRIPTIONS)

ENTITY_KINDS = {"Character", "Faction", "Location", "Item", "Concept", "WorldRule"}

RELATIONSHIP_TYPES = {
    "HAS_VOLUME",
    "HAS_CHAPTER",
    "HAS_SCENE",
    "HAS_TIMELINE",
    "HAS_TIMEPOINT",
    "HAS_EVENT",
    "AT_TIME",
    "DURING",
    "INVOLVES",
    "OCCURS_AT",
    "MENTIONS",
    "USES_RULE",
    "ESTABLISHES",
    "CHANGES",
    "VALID_FROM",
    "VALID_TO",
    "OF_CHARACTER",
    "OF_ITEM",
    "OF_FACTION",
    "OF_LOCATION",
    "OF_CONCEPT",
    "OF_WORLD_RULE",
    "OF_SUBJECT",
    "REPLACES",
    "BELIEVES",
    "FORMED_AT",
    "INVALIDATED_AT",
    "ABOUT",
    "SOURCE_EVENT",
    "CONTRADICTS",
    "MATCHES",
    "KNOWS_TRUTH",
    "DOES_NOT_KNOW",
    "KNOWN_BY",
    "HIDDEN_FROM",
    "HAS_TRUTH",
    "ESTABLISHED_AT",
    "HAS_BELIEF",
    "VISIBLE_TO",
    "VISIBLE_TO_READER",
    "CREATED_BY",
    "USED_BY",
    "REVEALED_BY",
    "REFS_LEDGER",
    "DIRECT_CAUSE",
    "ENABLES",
    "MOTIVATES",
    "ESCALATES",
    "PREVENTS",
    "MISLEADS",
    "REVEALS",
    "CREATES_LEDGER",
    "PAYS_OFF_LEDGER",
    "INTENSIFIES_LEDGER",
    "MEMBER_OF",
    "KNOWS",
    "ALLY_OF",
    "ENEMY_OF",
    "OWES",
    "PROTECTS",
    "SUSPECTS",
}

ACTION_TYPES = {
    "upsert_node",
    "upsert_relationship",
    "replace_current_state",
    "record_belief",
    "record_info_gap",
    "link_ledger_ref",
}

TIMELINE_NODE_KINDS = ("Timeline", "TimePoint", "TimeSpan")
TIMELINE_RELATIONSHIP_TYPES = (
    "HAS_TIMELINE",
    "HAS_TIMEPOINT",
    "AT_TIME",
    "DURING",
    "VALID_FROM",
    "VALID_TO",
    "FORMED_AT",
    "INVALIDATED_AT",
    "ESTABLISHED_AT",
)

READ_ONLY_METADATA_PROCEDURES = ("db.labels", "db.relationshiptypes", "db.propertykeys")
READ_ONLY_CYPHER_DEFAULT_LIMIT = 25
READ_ONLY_CYPHER_MAX_LIMIT = 200

FACTUAL_KINDS = NODE_KINDS - {"Hook", "Payoff", "LedgerRef"}
FACTUAL_RECORD_KINDS = {"State", "Truth", "Belief", "Secret", "InfoGap"}
PROVENANCE_DEFAULTS = {
    "source_chapter": None,
    "source_scene": None,
    "source_quote": None,
    "confidence": None,
}


@dataclass
class GraphConfig:
    uri: str = "bolt://39.105.23.68:7687"
    username: str = "neo4j"
    password: Optional[str] = None
    database: Optional[str] = None
    project_id: str = "my-novel-agent"

    @classmethod
    def from_env(cls) -> "GraphConfig":
        return cls(
            uri=os.getenv("NEO4J_URI", "bolt://39.105.23.68:7687"),
            username=os.getenv("NEO4J_USERNAME", "neo4j"),
            password=os.getenv("NEO4J_PASSWORD"),
            database=os.getenv("NEO4J_DATABASE") or None,
            project_id=os.getenv("NEO4J_PROJECT_ID", "my-novel-agent"),
        )


class NovelGraphStore:
    def __init__(self, driver: Any, project_id: str = "my-novel-agent", database: Optional[str] = None):
        self.driver = driver
        self.project_id = project_id
        self.database = database

    @classmethod
    def from_env(cls, *, project_id: Optional[str] = None) -> "NovelGraphStore":
        if GraphDatabase is None:
            raise RuntimeError("Missing dependency: install the 'neo4j' package before using graph tools.")
        config = GraphConfig.from_env()
        if not config.password:
            raise RuntimeError("NEO4J_PASSWORD is required for graph tools.")
        driver = GraphDatabase.driver(config.uri, auth=(config.username, config.password))
        resolved_project_id = project_id if project_id is not None else config.project_id
        return cls(driver=driver, project_id=resolved_project_id, database=config.database)

    def close(self) -> None:
        close = getattr(self.driver, "close", None)
        if callable(close):
            close()

    def init_schema(self) -> Dict[str, Any]:
        statements = [
            "CREATE CONSTRAINT graph_node_uid IF NOT EXISTS FOR (n:GraphNode) REQUIRE n.uid IS UNIQUE",
            "CREATE INDEX graph_node_project_kind IF NOT EXISTS FOR (n:GraphNode) ON (n.project_id, n.kind)",
            "CREATE INDEX graph_node_project_id IF NOT EXISTS FOR (n:GraphNode) ON (n.project_id, n.id)",
            "CREATE INDEX graph_event_chapter IF NOT EXISTS FOR (n:Event) ON (n.project_id, n.chapter_id)",
            "CREATE INDEX graph_timepoint_chapter IF NOT EXISTS FOR (n:TimePoint) ON (n.project_id, n.chapter_id)",
            "CREATE INDEX graph_timepoint_global_order IF NOT EXISTS FOR (n:TimePoint) ON (n.project_id, n.global_order)",
            "CREATE INDEX graph_state_current IF NOT EXISTS FOR (n:State) ON (n.project_id, n.is_current)",
            "CREATE INDEX graph_belief_active IF NOT EXISTS FOR (n:Belief) ON (n.project_id, n.is_active)",
        ]
        for statement in statements:
            self._run(statement, {})
        return {"ok": True, "applied": len(statements), "project_id": self.project_id}

    def reset_project(self, confirm_project_id: Optional[str] = None) -> Dict[str, Any]:
        if confirm_project_id and confirm_project_id != self.project_id:
            raise ValueError("confirm_project_id does not match configured project_id")
        self._run(
            "MATCH (n:GraphNode {project_id: $project_id}) DETACH DELETE n",
            {"project_id": self.project_id},
        )
        return {"ok": True, "project_id": self.project_id, "reset": "project_namespace"}

    def get_graph_contract(self, detail: str = "summary") -> Dict[str, Any]:
        return build_graph_contract(self.project_id, detail=detail)

    def read_cypher(
        self,
        cypher: str,
        params: Optional[Dict[str, Any]] = None,
        limit: Optional[int] = None,
    ) -> Dict[str, Any]:
        query = _require_text(cypher, "cypher")
        bounded_limit = _normalize_read_limit(limit)
        validation = _validate_read_cypher(query, bounded_limit)
        if validation["requires_scope"]:
            _require_project_scope(query)
        bounded_query = _ensure_query_limit(query, bounded_limit)
        run_params: Dict[str, Any] = dict(params or {})
        if not run_params.get("project_id"):
            run_params["project_id"] = self.project_id
        rows = self._run(bounded_query, run_params)
        if len(rows) > bounded_limit:
            rows = rows[:bounded_limit]
        return {
            "ok": True,
            "items": rows,
            "metadata_query": bool(validation["metadata_query"]),
            "project_id": self.project_id,
            "limit": bounded_limit,
        }

    def validate_graph_actions(self, actions: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
        """Validate graph update actions without opening a Neo4j session."""
        result = {"ok": False, "planned": [], "warnings": [], "errors": []}
        try:
            if not isinstance(actions, (list, tuple)):
                raise ValueError("actions must be a list")
            planned = [self._normalize_action(action, index) for index, action in enumerate(actions)]
            warnings: List[str] = []
            mainline_timepoint_ids = {
                str(action.get("to_id"))
                for action in planned
                if action.get("op") == "upsert_relationship"
                and action.get("type") == "HAS_TIMEPOINT"
                and action.get("from_id") == "TL-MAIN"
                and action.get("to_id")
            }
            timepoints: List[Dict[str, Any]] = []
            errors: List[str] = []
            for action in planned:
                warnings.extend(_graph_action_warnings(action))
                # Per-action validation: collect errors instead of raising
                try:
                    op = action.get("op")
                    if op == "upsert_node":
                        node = action.get("node", {})
                        _require_kind(node.get("kind"))
                        _require_text(node.get("id"), "node.id")
                    elif op == "upsert_relationship":
                        _require_text(action.get("from_id"), "from_id")
                        _require_text(action.get("to_id"), "to_id")
                        _require_text(action.get("type"), "type")
                except ValueError as e:
                    desc = self._describe_action(action)
                    errors.append(f"[{desc}] {e}")
                timepoint = _timepoint_from_action(action)
                if timepoint is not None:
                    if timepoint.get("id") in mainline_timepoint_ids:
                        timepoint.setdefault("timeline_id", "TL-MAIN")
                    timepoints.append(timepoint)
            timeline_validation = validate_timeline_order(timepoints)
            errors.extend(str(item) for item in timeline_validation.get("errors") or [])
            warnings.extend(str(item) for item in timeline_validation.get("warnings") or [])
            if errors:
                result["errors"] = errors
            else:
                result["planned"] = [self._describe_action(action) for action in planned]
                result["warnings"] = warnings
                result["ok"] = True
        except Exception as exc:
            result["errors"].append(str(exc))
        return result

    def update_graph(self, actions: Sequence[Dict[str, Any]], *, tx: Any = None) -> Dict[str, Any]:
        result = {"ok": True, "applied": [], "warnings": [], "errors": []}
        try:
            validation = self.validate_graph_actions(actions)
            if not validation["ok"]:
                raise ValueError("验证失败:\n" + "\n".join(validation["errors"]))
            result["warnings"] = list(validation.get("warnings") or [])
            planned = [self._normalize_action(action, index) for index, action in enumerate(actions)]

            def _execute_batch(tx: Any) -> None:
                for action in planned:
                    try:
                        op = action["op"]
                        if op == "upsert_node":
                            if "old" in action or "new" in action:
                                node = action["node"]
                                kind = _require_kind(node.get("kind"))
                                node_id = _require_text(node.get("id"), "node.id")
                                old = action.get("old", {})
                                new = action.get("new", {})
                                conflict_result = self._check_node_conflict(
                                    kind, node_id, old, action.get("old_injection_failed", False), tx=tx,
                                )
                                if conflict_result["status"] == "create":
                                    self.upsert_node_from_new(kind, node_id, new, tx=tx)
                                elif conflict_result["status"] == "update":
                                    self.upsert_node_from_new(kind, node_id, new, tx=tx)
                                else:
                                    raise ValueError(conflict_result["error"])
                            else:
                                self.upsert_node(action["node"], tx=tx)
                            result["applied"].append(self._describe_action(action))
                        elif op == "upsert_relationship":
                            self.upsert_relationship(
                                action["from_id"],
                                action["to_id"],
                                action["type"],
                                action.get("properties", {}),
                                tx=tx,
                            )
                            result["applied"].append(self._describe_action(action))
                        elif op == "replace_current_state":
                            self.replace_current_state(action, tx=tx)
                            result["applied"].append(self._describe_action(action))
                        elif op == "record_belief":
                            self.record_belief(action, tx=tx)
                            result["applied"].append(self._describe_action(action))
                        elif op == "record_info_gap":
                            self.record_info_gap(action, tx=tx)
                            result["applied"].append(self._describe_action(action))
                        elif op == "link_ledger_ref":
                            self.link_ledger_ref(action, tx=tx)
                            result["applied"].append(self._describe_action(action))
                    except Exception as e:
                        raise ValueError(f"[{self._describe_action(action)}] {e}") from e

            if tx is not None:
                _execute_batch(tx)
            else:
                session_kwargs = {"database": self.database} if self.database else {}
                with self.driver.session(**session_kwargs) as session:
                    session.execute_write(_execute_batch)
        except Exception as exc:
            result["ok"] = False
            result["applied"] = []
            result["errors"].append(str(exc))
        return result

    def upsert_node(self, node: Dict[str, Any], *, tx: Any = None) -> None:
        kind = _require_kind(node.get("kind"))
        node_id = _require_text(node.get("id"), "node.id")
        props = _node_props(self.project_id, node_id, kind, node)
        label = _label(kind)
        self._run(
            f"""
            MERGE (n:GraphNode:{label} {{uid: $uid}})
            ON CREATE SET n.created_at = datetime()
            SET n += $props,
                n.updated_at = datetime()
            RETURN n.uid AS uid
            """,
            {"uid": props["uid"], "props": props},
            tx=tx,
        )

    def _check_node_conflict(
        self,
        kind: str,
        node_id: str,
        old: Dict[str, Any],
        old_injection_failed: bool = False,
        *,
        tx: Any = None,
    ) -> Dict[str, Any]:
        """Check whether an upsert_node with old/new can proceed.

        Returns:
            {"status": "create"} — node does not exist, safe to create.
            {"status": "update"} — node exists and old fields match current, safe to update.
            {"status": "conflict", "error": str} — conflict detected, must reject.
        """
        if old_injection_failed:
            return {"status": "conflict", "error": f"upsert_node:{node_id} old injection failed at draft time; regenerate the draft."}

        uid = self.uid(node_id)
        rows = self._run(
            "MATCH (n:GraphNode {uid: $uid}) RETURN n",
            {"uid": uid},
            tx=tx,
        )

        if not rows:
            if not old:
                return {"status": "create"}
            return {"status": "conflict", "error": f"upsert_node:{node_id} node does not exist but old is non-empty; stale draft."}

        if not old:
            return {"status": "conflict", "error": f"upsert_node:{node_id} node already exists but old is empty; stale draft."}

        # RETURN n 返回 {"n": <props>}，兼容测试 mock 的平铺结构
        current = rows[0].get("n") or rows[0]
        mismatched = []
        for key, expected in old.items():
            if key in ("uid", "project_id", "kind", "id"):
                continue
            actual = current.get(key)
            if actual != expected:
                mismatched.append(f"{key}: expected={expected!r}, actual={actual!r}")

        if mismatched:
            detail = "; ".join(mismatched)
            return {"status": "conflict", "error": f"upsert_node:{node_id} field mismatch: {detail}"}

        return {"status": "update"}

    def upsert_node_from_new(self, kind: str, node_id: str, new: Dict[str, Any], *, tx: Any = None) -> None:
        """Write only new properties + identity fields to Neo4j (SET n += $new_props)."""
        props = dict(new)
        props["id"] = node_id
        props["kind"] = kind
        props["project_id"] = self.project_id
        props["uid"] = self.uid(node_id)
        label = _label(kind)
        self._run(
            f"""
            MERGE (n:GraphNode:{label} {{uid: $uid}})
            ON CREATE SET n.created_at = datetime()
            SET n += $props,
                n.updated_at = datetime()
            RETURN n.uid AS uid
            """,
            {"uid": props["uid"], "props": props},
            tx=tx,
        )

    def upsert_relationship(
        self, from_id: str, to_id: str, rel_type: str, properties: Optional[Dict[str, Any]] = None, *, tx: Any = None
    ) -> None:
        rel_type = _require_relationship(rel_type)
        props = dict(properties or {})
        props["project_id"] = self.project_id
        self._run(
            f"""
            MATCH (a:GraphNode {{uid: $from_uid}})
            MATCH (b:GraphNode {{uid: $to_uid}})
            MERGE (a)-[r:{rel_type}]->(b)
            SET r += $props,
                r.updated_at = datetime()
            RETURN type(r) AS type
            """,
            {"from_uid": self.uid(from_id), "to_uid": self.uid(to_id), "props": props},
            tx=tx,
        )

    def replace_current_state(self, action: Dict[str, Any], *, tx: Any = None) -> None:
        state = dict(action["state"])
        state["kind"] = "State"
        subject_id = _require_text(action.get("subject_id") or state.get("subject_id"), "subject_id")
        subject_kind = str(action.get("subject_kind") or "Subject")
        state_type = _require_text(state.get("type"), "state.type")
        valid_from_chapter = state.get("valid_from_chapter")
        valid_from_event = state.get("valid_from_event")
        state["subject_id"] = subject_id
        state["is_current"] = True

        self._run(
            """
            MATCH (s:GraphNode:State {project_id: $project_id, subject_id: $subject_id, type: $state_type, is_current: true})
            SET s.is_current = false,
                s.valid_to_chapter = $valid_from_chapter,
                s.valid_to_event = $valid_from_event,
                s.updated_at = datetime()
            RETURN count(s) AS closed
            """,
            {
                "project_id": self.project_id,
                "subject_id": subject_id,
                "state_type": state_type,
                "valid_from_chapter": valid_from_chapter,
                "valid_from_event": valid_from_event,
            },
            tx=tx,
        )
        self.upsert_node(state, tx=tx)
        self.upsert_relationship(state["id"], subject_id, _state_subject_relationship(subject_kind), tx=tx)
        if valid_from_event:
            self.upsert_relationship(valid_from_event, state["id"], "ESTABLISHES", tx=tx)

    def record_belief(self, action: Dict[str, Any], *, tx: Any = None) -> None:
        belief = dict(action["belief"])
        belief["kind"] = "Belief"
        holder_id = _require_text(action.get("holder_id") or belief.get("holder_id"), "holder_id")
        belief["holder_id"] = holder_id
        belief.setdefault("is_active", True)
        self.upsert_node(belief, tx=tx)
        self.upsert_relationship(holder_id, belief["id"], "BELIEVES", tx=tx)
        source_event_id = action.get("source_event_id") or belief.get("source_event_id")
        if source_event_id:
            self.upsert_relationship(belief["id"], source_event_id, "SOURCE_EVENT", tx=tx)
        for about_id in action.get("about_ids", []):
            self.upsert_relationship(belief["id"], about_id, "ABOUT", tx=tx)
        if action.get("contradicts_truth_id"):
            self.upsert_relationship(belief["id"], action["contradicts_truth_id"], "CONTRADICTS", tx=tx)
        if action.get("matches_truth_id"):
            self.upsert_relationship(belief["id"], action["matches_truth_id"], "MATCHES", tx=tx)

    def record_info_gap(self, action: Dict[str, Any], *, tx: Any = None) -> None:
        info_gap = dict(action["info_gap"])
        info_gap["kind"] = "InfoGap"
        self.upsert_node(info_gap, tx=tx)
        gap_id = info_gap["id"]
        for truth_id in action.get("truth_ids", []):
            self.upsert_relationship(gap_id, truth_id, "HAS_TRUTH", tx=tx)
        for belief_id in action.get("belief_ids", []):
            self.upsert_relationship(gap_id, belief_id, "HAS_BELIEF", tx=tx)
        for character_id in action.get("visible_to", []):
            self.upsert_relationship(gap_id, character_id, "VISIBLE_TO", tx=tx)
        for character_id in action.get("hidden_from", []):
            self.upsert_relationship(gap_id, character_id, "HIDDEN_FROM", tx=tx)
        if action.get("reader_visible"):
            self.upsert_relationship(gap_id, action["reader_visible"], "VISIBLE_TO_READER", tx=tx)
        if action.get("created_by"):
            self.upsert_relationship(gap_id, action["created_by"], "CREATED_BY", tx=tx)
        for event_id in action.get("used_by", []):
            self.upsert_relationship(gap_id, event_id, "USED_BY", tx=tx)
        for event_id in action.get("revealed_by", []):
            self.upsert_relationship(gap_id, event_id, "REVEALED_BY", tx=tx)
        if action.get("ledger_id"):
            self.upsert_relationship(gap_id, action["ledger_id"], "REFS_LEDGER", tx=tx)

    def link_ledger_ref(self, action: Dict[str, Any], *, tx: Any = None) -> None:
        ledger = dict(action["ledger"])
        ledger["kind"] = "LedgerRef"
        self.upsert_node(ledger, tx=tx)
        if action.get("event_id"):
            relationship = action.get("relationship", "CREATES_LEDGER")
            self.upsert_relationship(action["event_id"], ledger["id"], relationship, tx=tx)

    def lookup_graph(self, query: Dict[str, Any]) -> Dict[str, Any]:
        """Legacy structured lookup helper; do not expose as a model tool."""
        kind = query.get("kind")
        if kind:
            _require_kind(kind)
        ids = query.get("ids") or []
        name_contains = query.get("name_contains")
        chapter_id = query.get("chapter_id")
        limit = int(query.get("limit") or 25)
        if limit < 1 or limit > 100:
            raise ValueError("lookup_graph limit must be between 1 and 100")

        filters = ["n.project_id = $project_id"]
        params: Dict[str, Any] = {"project_id": self.project_id, "limit": limit}
        if kind:
            filters.append("n.kind = $kind")
            params["kind"] = kind
        if ids:
            filters.append("n.id IN $ids")
            params["ids"] = list(ids)
        if name_contains:
            filters.append(
                "toLower(coalesce(n.name, n.title, n.summary, n.value, '')) CONTAINS toLower($name_contains)"
            )
            params["name_contains"] = str(name_contains)
        if chapter_id:
            filters.append("(n.chapter_id = $chapter_id OR n.id = $chapter_id OR n.source_chapter = $chapter_id)")
            params["chapter_id"] = chapter_id

        rows = self._run(
            f"""
            MATCH (n:GraphNode)
            WHERE {' AND '.join(filters)}
            RETURN n
            ORDER BY n.kind, n.id
            LIMIT $limit
            """,
            params,
        )
        return {"ok": True, "items": rows}

    def get_graph_context(
        self,
        chapter_id: str,
        scene_id: Optional[str] = None,
        character_ids: Optional[Iterable[str]] = None,
        ledger_ids: Optional[Iterable[str]] = None,
        max_events: int = 10,
    ) -> str:
        """Legacy context brief helper; graph fact reads should use graph explorer."""
        params = {
            "project_id": self.project_id,
            "chapter_uid": self.uid(chapter_id),
            "chapter_id": chapter_id,
            "scene_id": scene_id,
            "character_ids": list(character_ids or []),
            "ledger_ids": list(ledger_ids or []),
            "max_events": int(max_events),
            "state_subject_rels": [
                "OF_CHARACTER",
                "OF_ITEM",
                "OF_FACTION",
                "OF_LOCATION",
                "OF_CONCEPT",
                "OF_WORLD_RULE",
                "OF_SUBJECT",
            ],
            "causal_rels": ["DIRECT_CAUSE", "ENABLES", "MOTIVATES", "ESCALATES", "PREVENTS", "MISLEADS", "REVEALS"],
            "ledger_rels": ["CREATES_LEDGER", "PAYS_OFF_LEDGER", "INTENSIFIES_LEDGER"],
        }
        sections = [
            ("Timeline", self._timeline_rows(params)),
            ("Chapter Context", self._chapter_context_rows(params)),
            ("Current States", self._current_state_rows(params)),
            ("Cognition Locks", self._cognition_rows(params)),
            ("Causal Threads", self._causal_rows(params)),
            ("Ledger Mapping", self._ledger_rows(params)),
        ]
        return render_context_brief(chapter_id, sections)

    def uid(self, node_id: str) -> str:
        return f"{self.project_id}:{node_id}"

    def _timeline_rows(self, params: Dict[str, Any]) -> List[Dict[str, Any]]:
        return self._run(
            """
            // graph_context: timeline
            MATCH (tp:GraphNode:TimePoint {project_id: $project_id})
            WHERE tp.chapter_id = $chapter_id
              AND ($scene_id IS NULL OR tp.scene_id = $scene_id)
            OPTIONAL MATCH (item:GraphNode)-[:AT_TIME]->(tp)
            WHERE item.project_id = $project_id
              AND item.kind IN ["Scene", "Event"]
            WITH tp,
                 collect(distinct {
                     id: item.id,
                     kind: item.kind,
                     title: coalesce(item.title, item.name, item.summary),
                     order: item.order
                 }) AS linked_items
            RETURN tp.id AS timepoint_id,
                   tp.label AS label,
                   tp.global_order AS global_order,
                   tp.local_order AS local_order,
                   tp.calendar_text AS calendar_text,
                   tp.certainty AS certainty,
                   linked_items AS linked_items
            ORDER BY tp.global_order, tp.local_order, tp.id
            LIMIT $max_events
            """,
            params,
        )

    def _chapter_context_rows(self, params: Dict[str, Any]) -> List[Dict[str, Any]]:
        return self._run(
            """
            // graph_context: chapter_events
            MATCH (ch:GraphNode:Chapter {uid: $chapter_uid})-[:HAS_SCENE]->(sc:GraphNode:Scene)
            OPTIONAL MATCH (sc)-[:HAS_EVENT]->(ev:GraphNode:Event)
            WHERE $scene_id IS NULL OR sc.id = $scene_id
            RETURN sc.id AS scene_id,
                   sc.title AS scene_title,
                   sc.summary AS scene_summary,
                   ev.id AS event_id,
                   ev.title AS event_title,
                   ev.summary AS event_summary,
                   ev.order AS event_order
            ORDER BY sc.order, ev.order
            LIMIT $max_events
            """,
            params,
        )

    def _current_state_rows(self, params: Dict[str, Any]) -> List[Dict[str, Any]]:
        return self._run(
            """
            // graph_context: current_states
            MATCH (:GraphNode:Chapter {uid: $chapter_uid})-[:HAS_SCENE]->(:GraphNode:Scene)-[:HAS_EVENT]->(:GraphNode:Event)-[:INVOLVES]->(event_character:GraphNode:Character)
            WITH collect(distinct event_character.id) AS event_character_ids
            MATCH (state:GraphNode:State {project_id: $project_id, is_current: true})-[rel]->(subject:GraphNode)
            WHERE type(rel) IN $state_subject_rels
              AND subject.id IN CASE WHEN size($character_ids) > 0 THEN $character_ids ELSE event_character_ids END
            RETURN subject.id AS subject_id,
                   subject.name AS subject_name,
                   labels(subject) AS subject_labels,
                   state.id AS state_id,
                   state.type AS state_type,
                   state.value AS value,
                   state.summary AS summary
            ORDER BY subject.id, state.type
            """,
            params,
        )

    def _cognition_rows(self, params: Dict[str, Any]) -> List[Dict[str, Any]]:
        return self._run(
            """
            // graph_context: cognition_locks
            MATCH (:GraphNode:Chapter {uid: $chapter_uid})-[:HAS_SCENE]->(:GraphNode:Scene)-[:HAS_EVENT]->(:GraphNode:Event)-[:INVOLVES]->(event_character:GraphNode:Character)
            WITH collect(distinct event_character.id) AS event_character_ids
            MATCH (holder:GraphNode:Character {project_id: $project_id})-[:BELIEVES]->(belief:GraphNode:Belief {is_active: true})
            WHERE holder.id IN CASE WHEN size($character_ids) > 0 THEN $character_ids ELSE event_character_ids END
            OPTIONAL MATCH (belief)-[contradiction_rel]->(contradiction:GraphNode:Truth)
            WHERE type(contradiction_rel) = "CONTRADICTS"
            OPTIONAL MATCH (belief)-[matched_rel]->(matched:GraphNode:Truth)
            WHERE type(matched_rel) = "MATCHES"
            RETURN holder.id AS holder_id,
                   holder.name AS holder_name,
                   belief.id AS belief_id,
                   belief.summary AS belief_summary,
                   belief.confidence AS confidence,
                   contradiction.summary AS contradicts_truth,
                   matched.summary AS matches_truth
            ORDER BY holder.id, belief.id
            """,
            params,
        )

    def _causal_rows(self, params: Dict[str, Any]) -> List[Dict[str, Any]]:
        return self._run(
            """
            // graph_context: causal_threads
            MATCH (source:GraphNode:Event {project_id: $project_id})-[rel]->(target:GraphNode)
            WHERE type(rel) IN $causal_rels
              AND (source.chapter_id = $chapter_id OR target.chapter_id = $chapter_id OR target.source_chapter = $chapter_id)
            RETURN source.id AS source_id,
                   source.title AS source_title,
                   type(rel) AS relationship,
                   target.id AS target_id,
                   target.title AS target_title,
                   target.summary AS target_summary
            ORDER BY source.order, relationship, target.id
            LIMIT $max_events
            """,
            params,
        )

    def _ledger_rows(self, params: Dict[str, Any]) -> List[Dict[str, Any]]:
        return self._run(
            """
            // graph_context: ledger_mapping
            MATCH (event:GraphNode:Event {project_id: $project_id})-[rel]->(ledger:GraphNode:LedgerRef)
            WHERE type(rel) IN $ledger_rels
              AND event.chapter_id = $chapter_id
              AND (size($ledger_ids) = 0 OR ledger.id IN $ledger_ids)
            RETURN event.id AS event_id,
                   event.title AS event_title,
                   type(rel) AS relationship,
                   ledger.id AS ledger_id,
                   ledger.ledger_type AS ledger_type,
                   ledger.title AS ledger_title,
                   ledger.status AS ledger_status
            ORDER BY event.order, ledger.id
            """,
            params,
        )

    def _run(
        self,
        cypher: str,
        params: Dict[str, Any],
        tx: Any = None,
    ) -> List[Dict[str, Any]]:
        if tx is not None:
            result = tx.run(cypher, params)
            return [_json_safe_record(record) for record in result]
        session_kwargs = {"database": self.database} if self.database else {}
        with self.driver.session(**session_kwargs) as session:
            result = session.run(cypher, params)
            return [_json_safe_record(record) for record in result]

    def _normalize_action(self, action: Dict[str, Any], index: int) -> Dict[str, Any]:
        if not isinstance(action, dict):
            raise ValueError(f"Action {index} must be an object")
        op = action.get("op")
        if op not in ACTION_TYPES:
            raise ValueError(f"Action {index} has unsupported op: {op}")
        if op == "upsert_node":
            node = action.get("node")
            if not isinstance(node, dict):
                raise ValueError(f"Action {index} upsert_node requires node")
            kind = _require_kind(node.get("kind"))
            _require_text(node.get("id"), f"Action {index} node.id")
            if kind == "Timeline" and node.get("current_date"):
                validation = validate_timepoint_fields(
                    {
                        "kind": "TimePoint",
                        "id": node.get("current_timepoint_id") or node.get("id"),
                        "timeline_id": "TL-MAIN",
                        "calendar_date": node.get("current_date"),
                    },
                    require_calendar_date=True,
                )
                if not validation["ok"]:
                    raise ValueError(f"Action {index} {validation['errors'][0]}")
        if op == "upsert_relationship":
            _require_text(action.get("from_id"), f"Action {index} from_id")
            _require_text(action.get("to_id"), f"Action {index} to_id")
            _require_relationship(action.get("type"))
        if op == "replace_current_state":
            state = action.get("state")
            if not isinstance(state, dict):
                raise ValueError(f"Action {index} replace_current_state requires state")
            _require_text(state.get("id"), f"Action {index} state.id")
            _require_text(state.get("type"), f"Action {index} state.type")
            _require_text(action.get("subject_id") or state.get("subject_id"), f"Action {index} subject_id")
        if op == "record_belief":
            belief = action.get("belief")
            if not isinstance(belief, dict):
                raise ValueError(f"Action {index} record_belief requires belief")
            _require_text(belief.get("id"), f"Action {index} belief.id")
            _require_text(action.get("holder_id") or belief.get("holder_id"), f"Action {index} holder_id")
        if op == "record_info_gap":
            info_gap = action.get("info_gap")
            if not isinstance(info_gap, dict):
                raise ValueError(f"Action {index} record_info_gap requires info_gap")
            _require_text(info_gap.get("id"), f"Action {index} info_gap.id")
        if op == "link_ledger_ref":
            ledger = action.get("ledger")
            if not isinstance(ledger, dict):
                raise ValueError(f"Action {index} link_ledger_ref requires ledger")
            _require_text(ledger.get("id"), f"Action {index} ledger.id")
            if action.get("relationship"):
                _require_relationship(action["relationship"])
        return dict(action)

    def _describe_action(self, action: Dict[str, Any]) -> str:
        op = action["op"]
        if op == "upsert_node":
            return f"upsert_node:{action['node']['id']}"
        if op == "upsert_relationship":
            return f"upsert_relationship:{action['from_id']}->{action['to_id']}"
        if op == "replace_current_state":
            return f"replace_current_state:{action['state']['id']}"
        if op == "record_belief":
            return f"record_belief:{action['belief']['id']}"
        if op == "record_info_gap":
            return f"record_info_gap:{action['info_gap']['id']}"
        if op == "link_ledger_ref":
            return f"link_ledger_ref:{action['ledger']['id']}"
        return str(op)


def render_context_brief(chapter_id: str, sections: Sequence[Tuple[str, List[Dict[str, Any]]]]) -> str:
    lines = [f"# Graph Context Brief: {chapter_id}", ""]
    for title, rows in sections:
        lines.append(f"## {title}")
        if not rows:
            lines.append("- No graph data found.")
            lines.append("")
            continue
        for row in rows:
            lines.append(f"- {_row_summary(title, row)}")
        lines.append("")
    lines.append("Writer rule: obey cognition locks; do not write a character knowing truths absent from their beliefs or known truths.")
    return "\n".join(lines).strip()


def build_graph_contract(project_id: str, detail: str = "summary") -> Dict[str, Any]:
    mode = str(detail or "summary").strip().lower()
    if mode not in {"summary", "full"}:
        raise ValueError("detail must be 'summary' or 'full'")
    # keep signature and detail compatibility for callers, but contract is now kind-only.
    _ = (mode, project_id)
    return {
        "KINDS": _build_node_kind_descriptions(),
    }


def _build_node_kind_descriptions() -> Dict[str, str]:
    descriptions: Dict[str, str] = {}
    for kind in sorted(NODE_KIND_DESCRIPTIONS):
        summary = str(NODE_KIND_DESCRIPTIONS[kind]).strip()
        if not summary:
            raise ValueError(f"Node kind description cannot be empty: {kind}")
        descriptions[kind] = summary
    return descriptions


def _row_summary(section: str, row: Dict[str, Any]) -> str:
    if section == "Timeline":
        point = _format_pair(row.get("timepoint_id"), row.get("label") or row.get("calendar_text"))
        order_parts = [
            f"global={row.get('global_order')}" if row.get("global_order") is not None else "",
            f"local={row.get('local_order')}" if row.get("local_order") is not None else "",
        ]
        order = ", ".join(part for part in order_parts if part)
        linked = _format_linked_items(row.get("linked_items") or [])
        suffix = f" | {order}" if order else ""
        if row.get("certainty"):
            suffix += f" | certainty={row.get('certainty')}"
        if linked:
            suffix += f" | {linked}"
        return f"{point}{suffix}"
    if section == "Chapter Context":
        scene = _format_pair(row.get("scene_id"), row.get("scene_title"))
        event = _format_pair(row.get("event_id"), row.get("event_title"))
        return f"{scene} -> {event}: {row.get('event_summary') or row.get('scene_summary') or '-'}"
    if section == "Current States":
        subject = _format_pair(row.get("subject_id"), row.get("subject_name"))
        return f"{subject} | {row.get('state_type')}: {row.get('value') or row.get('summary') or '-'}"
    if section == "Cognition Locks":
        holder = _format_pair(row.get("holder_id"), row.get("holder_name"))
        truth = row.get("contradicts_truth") or row.get("matches_truth") or "no linked truth"
        return f"{holder} believes {row.get('belief_summary') or row.get('belief_id')} | truth link: {truth}"
    if section == "Causal Threads":
        source = _format_pair(row.get("source_id"), row.get("source_title"))
        target = _format_pair(row.get("target_id"), row.get("target_title") or row.get("target_summary"))
        return f"{source} -[{row.get('relationship')}]-> {target}"
    if section == "Ledger Mapping":
        event = _format_pair(row.get("event_id"), row.get("event_title"))
        ledger = _format_pair(row.get("ledger_id"), row.get("ledger_title"))
        return f"{event} -[{row.get('relationship')}]-> {ledger} ({row.get('ledger_type')}/{row.get('ledger_status')})"
    return json.dumps(row, ensure_ascii=False, sort_keys=True)


def _format_pair(identifier: Any, title: Any) -> str:
    if identifier and title:
        return f"{identifier}｜{title}"
    return str(identifier or title or "-")


def _format_linked_items(items: Sequence[Any]) -> str:
    formatted = []
    dict_items = [item for item in items if isinstance(item, dict) and item.get("id")]
    dict_items.sort(
        key=lambda item: (
            item.get("order") is None,
            item.get("order") or 0,
            str(item.get("kind") or ""),
            str(item.get("id") or ""),
        )
    )
    for item in dict_items:
        title = item.get("title")
        kind = item.get("kind")
        label = _format_pair(item.get("id"), title)
        formatted.append(f"{kind}:{label}" if kind else label)
    return "; ".join(formatted)


def _node_props(project_id: str, node_id: str, kind: str, node: Dict[str, Any]) -> Dict[str, Any]:
    props = {key: value for key, value in node.items() if key not in {"uid", "project_id"}}
    props["id"] = node_id
    props["kind"] = kind
    props["project_id"] = project_id
    props["uid"] = f"{project_id}:{node_id}"
    if kind in FACTUAL_KINDS:
        for key, value in PROVENANCE_DEFAULTS.items():
            props.setdefault(key, value)
    return props


def _timepoint_from_action(action: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    if action.get("op") != "upsert_node":
        return None
    node = action.get("node") or {}
    if node.get("kind") != "TimePoint":
        return None
    merged = dict(node)
    # old/new format: merge new fields so validation sees calendar_date etc.
    new = action.get("new")
    if isinstance(new, dict):
        for key, value in new.items():
            if key not in merged:
                merged[key] = value
    return merged


def _graph_action_warnings(action: Dict[str, Any]) -> List[str]:
    warnings: List[str] = []
    op = action.get("op")
    if op == "upsert_node":
        node = dict(action.get("node") or {})
        kind = str(node.get("kind") or "")
        if kind == "TimePoint" and node.get("timeline_id") != "TL-MAIN":
            warnings.extend(validate_timepoint_fields(node, require_calendar_date=False).get("warnings") or [])
        if kind in FACTUAL_RECORD_KINDS:
            warnings.extend(_factual_record_warnings(node))
    elif op == "replace_current_state":
        state = dict(action.get("state") or {})
        state["kind"] = "State"
        warnings.extend(_factual_record_warnings(state))
    elif op == "record_belief":
        belief = dict(action.get("belief") or {})
        belief["kind"] = "Belief"
        warnings.extend(_factual_record_warnings(belief))
    elif op == "record_info_gap":
        info_gap = dict(action.get("info_gap") or {})
        info_gap["kind"] = "InfoGap"
        warnings.extend(_factual_record_warnings(info_gap))
    return warnings


def _factual_record_warnings(record: Dict[str, Any]) -> List[str]:
    warnings: List[str] = []
    record_id = str(record.get("id") or "<unknown>")
    for field in ("source_quote", "confidence"):
        if record.get(field) in (None, ""):
            warnings.append(f"{record_id} missing {field}")
    if record.get("status") == "superseded" and not record.get("superseded_by_event"):
        warnings.append(f"{record_id} missing superseded_by_event")
    if record.get("status") == "retracted" and not record.get("retracted_by_event"):
        warnings.append(f"{record_id} missing retracted_by_event")
    return warnings


def _state_subject_relationship(subject_kind: str) -> str:
    normalized = str(subject_kind).strip()
    if normalized == "WorldRule":
        return "OF_WORLD_RULE"
    if normalized in {"Character", "Item", "Faction", "Location", "Concept"}:
        return f"OF_{_snake_to_label(normalized).upper()}"
    return "OF_SUBJECT"


def _label(kind: str) -> str:
    return _snake_to_label(_require_kind(kind))


def _snake_to_label(value: str) -> str:
    return "".join(ch for ch in value if ch.isalnum() or ch == "_")


def _require_kind(kind: Any) -> str:
    if kind not in NODE_KINDS:
        raise ValueError(f"Unsupported graph node kind: {kind}")
    return str(kind)


def _require_relationship(rel_type: Any) -> str:
    if rel_type not in RELATIONSHIP_TYPES:
        raise ValueError(f"Unsupported graph relationship type: {rel_type}")
    return str(rel_type)


def _require_text(value: Any, field: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise ValueError(f"{field} is required")
    return text


def _json_safe_record(record: Any) -> Dict[str, Any]:
    if hasattr(record, "data") and callable(record.data):
        return _json_safe(record.data())
    return _json_safe(dict(record))


def _json_safe(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(item) for item in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if hasattr(value, "items"):
        return {str(key): _json_safe(item) for key, item in dict(value).items()}
    return str(value)


def _normalize_read_limit(limit: Optional[int]) -> int:
    if limit is None:
        return READ_ONLY_CYPHER_DEFAULT_LIMIT
    value = int(limit)
    if value < 1 or value > READ_ONLY_CYPHER_MAX_LIMIT:
        raise ValueError(f"limit must be between 1 and {READ_ONLY_CYPHER_MAX_LIMIT}")
    return value


def _validate_read_cypher(cypher: str, max_limit: int) -> Dict[str, bool]:
    text = cypher.strip()
    lowered = _strip_cypher_comments(text).lower()
    if not lowered:
        raise ValueError("cypher is required")
    if ";" in lowered:
        raise ValueError("read-only cypher rejects multi-statement input")
    if _contains_blocked_cypher(lowered):
        raise ValueError("read-only cypher contains blocked write/admin clauses")
    metadata_query = _is_metadata_query(lowered)
    if not metadata_query:
        if "call" in f" {lowered} ":
            raise ValueError("read-only cypher allows CALL only for metadata discovery procedures")
        if not _starts_with_read_clause(lowered):
            raise ValueError("read-only cypher must start with MATCH, OPTIONAL MATCH, WITH, or UNWIND")
        if "return" not in f" {lowered} ":
            raise ValueError("read-only cypher must contain RETURN")
    _validate_query_limit_clause(lowered, max_limit)
    return {"metadata_query": metadata_query, "requires_scope": not metadata_query}


def _ensure_query_limit(cypher: str, limit: int) -> str:
    lowered = _strip_cypher_comments(cypher).lower()
    if re.search(r"\blimit\s+\d+\b", lowered):
        return cypher
    if re.search(r"\blimit\s+\$", lowered):
        raise ValueError("parameterized LIMIT is not allowed; use a numeric LIMIT or omit LIMIT")
    return f"{cypher.rstrip()}\nLIMIT {int(limit)}"


def _require_project_scope(cypher: str) -> None:
    lowered = _strip_cypher_comments(cypher).lower()
    if "$project_id" not in lowered:
        raise ValueError("data reads must include $project_id scoping")
    if "project_id" not in lowered:
        raise ValueError("data reads must filter graph data by project_id")


def _validate_query_limit_clause(lowered: str, max_limit: int) -> None:
    numeric = re.search(r"\blimit\s+(\d+)\b", lowered)
    if numeric:
        value = int(numeric.group(1))
        if value > max_limit:
            raise ValueError(f"LIMIT {value} exceeds max {max_limit}")
    if re.search(r"\blimit\s+\$", lowered):
        raise ValueError("parameterized LIMIT is not allowed for read-only cypher")


def _starts_with_read_clause(lowered: str) -> bool:
    return lowered.startswith(("match ", "optional match ", "with ", "unwind "))


def _is_metadata_query(lowered: str) -> bool:
    stripped = lowered.lstrip()
    if not stripped.startswith("call "):
        return False
    return any(proc in stripped for proc in READ_ONLY_METADATA_PROCEDURES)


def _contains_blocked_cypher(lowered: str) -> bool:
    blocked_patterns = [
        r"\bcreate\b",
        r"\bmerge\b",
        r"\bset\b",
        r"\bdelete\b",
        r"\bdetach\b",
        r"\bremove\b",
        r"\bdrop\b",
        r"\bload\s+csv\b",
        r"\bforeach\b",
        r"\bcall\s+dbms\.",
        r"\bcall\s+apoc\.",
        r"\bcall\s+db\.(?!labels|relationshiptypes|propertykeys)\w+",
        r"\bindex\b",
        r"\bconstraint\b",
        r"\bcommit\b",
        r"\brollback\b",
        r"\bstart\s+transaction\b",
        r"\bshow\s+transactions\b",
    ]
    return any(re.search(pattern, lowered) for pattern in blocked_patterns)


def _strip_cypher_comments(cypher: str) -> str:
    lines = []
    for raw in cypher.splitlines():
        if "//" in raw:
            raw = raw.split("//", 1)[0]
        lines.append(raw)
    return "\n".join(lines).strip()
