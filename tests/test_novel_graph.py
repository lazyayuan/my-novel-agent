import os
import unittest

from graph_seed import CHAPTER_1_GRAPH_SEED
from novel_graph import NovelGraphStore


class FakeSession:
    def __init__(self, driver):
        self.driver = driver

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def run(self, cypher, parameters=None, **kwargs):
        params = parameters or kwargs
        self.driver.calls.append((cypher, params))
        for marker, rows in self.driver.responses:
            if marker in cypher:
                return rows
        return []


class FakeDriver:
    def __init__(self, responses=None):
        self.calls = []
        self.responses = responses or []
        self.closed = False

    def session(self, **kwargs):
        self.calls.append(("SESSION", kwargs))
        return FakeSession(self)

    def close(self):
        self.closed = True


class NovelGraphTests(unittest.TestCase):
    def make_store(self, responses=None):
        return NovelGraphStore(FakeDriver(responses=responses), project_id="test-project")

    def test_schema_and_reset_are_project_scoped(self):
        store = self.make_store()

        schema_result = store.init_schema()
        reset_result = store.reset_project(confirm_project_id="test-project")

        cyphers = "\n".join(cypher for cypher, _ in store.driver.calls if cypher != "SESSION")
        self.assertTrue(schema_result["ok"])
        self.assertEqual("project_namespace", reset_result["reset"])
        self.assertIn("CREATE CONSTRAINT graph_node_uid", cyphers)
        self.assertIn("CREATE INDEX graph_event_chapter", cyphers)
        self.assertIn("CREATE INDEX graph_timepoint_chapter", cyphers)
        self.assertIn("CREATE INDEX graph_timepoint_global_order", cyphers)
        self.assertIn("MATCH (n:GraphNode {project_id: $project_id}) DETACH DELETE n", cyphers)
        self.assertTrue(any(params.get("project_id") == "test-project" for _, params in store.driver.calls if isinstance(params, dict)))

    def test_reset_requires_matching_project_confirmation(self):
        store = self.make_store()

        with self.assertRaises(ValueError):
            store.reset_project(confirm_project_id="other-project")

    def test_update_graph_rejects_unsupported_actions_before_writes(self):
        store = self.make_store()

        result = store.update_graph([{"op": "raw_cypher", "cypher": "MATCH (n) DETACH DELETE n"}])

        self.assertFalse(result["ok"])
        self.assertIn("unsupported op", result["errors"][0])
        write_calls = [cypher for cypher, _ in store.driver.calls if cypher != "SESSION"]
        self.assertEqual([], write_calls)

    def test_update_graph_rejects_unknown_node_kind(self):
        store = self.make_store()

        result = store.update_graph([{"op": "upsert_node", "node": {"kind": "Dragon", "id": "x"}}])

        self.assertFalse(result["ok"])
        self.assertIn("Unsupported graph node kind", result["errors"][0])

    def test_validate_graph_actions_preflights_without_writes(self):
        store = self.make_store()

        result = store.validate_graph_actions(
            [{"op": "upsert_node", "node": {"kind": "Event", "id": "EVT-002-01"}}]
        )

        self.assertTrue(result["ok"], result)
        self.assertEqual(["upsert_node:EVT-002-01"], result["planned"])
        self.assertEqual([], store.driver.calls)

    def test_timeline_node_kinds_and_relationships_are_supported(self):
        store = self.make_store()

        result = store.validate_graph_actions(
            [
                {"op": "upsert_node", "node": {"kind": "Timeline", "id": "TL-MAIN"}},
                {"op": "upsert_node", "node": {"kind": "TimePoint", "id": "TP-002-01"}},
                {"op": "upsert_node", "node": {"kind": "TimeSpan", "id": "TS-002-01"}},
                {"op": "upsert_relationship", "from_id": "TL-MAIN", "to_id": "TP-002-01", "type": "HAS_TIMEPOINT"},
                {"op": "upsert_relationship", "from_id": "EVT-002-01", "to_id": "TP-002-01", "type": "AT_TIME"},
                {"op": "upsert_relationship", "from_id": "STATE-002-01", "to_id": "TP-002-01", "type": "VALID_FROM"},
                {"op": "upsert_relationship", "from_id": "BELIEF-002-01", "to_id": "TP-002-01", "type": "FORMED_AT"},
                {"op": "upsert_relationship", "from_id": "TRUTH-002-01", "to_id": "TP-002-01", "type": "ESTABLISHED_AT"},
            ]
        )

        self.assertTrue(result["ok"], result)
        self.assertEqual([], store.driver.calls)

    def test_validate_graph_actions_rejects_invalid_actions_without_writes(self):
        store = self.make_store()

        result = store.validate_graph_actions([{"op": "raw_cypher", "cypher": "MATCH (n) DELETE n"}])

        self.assertFalse(result["ok"])
        self.assertIn("unsupported op", result["errors"][0])
        self.assertEqual([], store.driver.calls)

    def test_graph_contract_includes_supported_vocabulary_and_boundaries(self):
        store = self.make_store()

        contract = store.get_graph_contract(detail="summary")

        self.assertEqual("test-project", contract["project_namespace"]["project_id"])
        self.assertIn("GraphNode", contract["project_namespace"]["required_node_labels"])
        self.assertIn("Timeline", contract["supported"]["node_kinds"])
        self.assertIn("AT_TIME", contract["supported"]["relationship_types"])
        self.assertIn("replace_current_state", contract["supported"]["update_ops"])
        self.assertEqual("TL-MAIN", contract["timeline"]["primary_timeline_id"])
        self.assertFalse(contract["boundaries"]["evidence_nodes_supported"])

    def test_read_cypher_allows_scoped_data_reads(self):
        responses = [("MATCH (n:GraphNode", [{"id": "char_lin_muchen"}])]
        store = self.make_store(responses=responses)

        result = store.read_cypher(
            "MATCH (n:GraphNode {project_id: $project_id}) RETURN n.id AS id",
            params={"name_contains": "lin"},
            limit=10,
        )

        self.assertTrue(result["ok"])
        self.assertFalse(result["metadata_query"])
        self.assertEqual(10, result["limit"])
        self.assertEqual("char_lin_muchen", result["items"][0]["id"])
        query_calls = [cypher for cypher, _ in store.driver.calls if cypher != "SESSION"]
        self.assertTrue(any("LIMIT 10" in cypher for cypher in query_calls))
        params_calls = [params for cypher, params in store.driver.calls if cypher != "SESSION"]
        self.assertTrue(any(call.get("project_id") == "test-project" for call in params_calls))

    def test_read_cypher_allows_metadata_queries(self):
        responses = [("CALL db.labels()", [{"label": "Character"}])]
        store = self.make_store(responses=responses)

        result = store.read_cypher("CALL db.labels() YIELD label RETURN label", limit=5)

        self.assertTrue(result["ok"])
        self.assertTrue(result["metadata_query"])
        self.assertEqual("Character", result["items"][0]["label"])

    def test_read_cypher_rejects_unsafe_or_unscoped_queries(self):
        store = self.make_store()
        invalid_queries = [
            "MATCH (n:GraphNode {project_id: $project_id}) SET n.flag = true RETURN n",
            "CALL dbms.components() YIELD name RETURN name",
            "MATCH (n:GraphNode {project_id: $project_id}) RETURN n; MATCH (m) RETURN m",
            "MATCH (n:GraphNode) RETURN n",
            "MATCH (n:GraphNode {project_id: $project_id}) RETURN n LIMIT 9999",
            "MATCH (n:GraphNode {project_id: $project_id}) RETURN n LIMIT $limit",
        ]

        for query in invalid_queries:
            with self.subTest(query=query):
                with self.assertRaises(ValueError):
                    store.read_cypher(query)

        write_calls = [cypher for cypher, _ in store.driver.calls if cypher != "SESSION"]
        self.assertEqual([], write_calls)

    def test_seed_covers_core_layers_and_ledger_mapping(self):
        actions = CHAPTER_1_GRAPH_SEED["actions"]
        node_kinds = {action["node"]["kind"] for action in actions if action["op"] == "upsert_node"}
        node_kinds.update("State" for action in actions if action["op"] == "replace_current_state")
        node_kinds.update("Belief" for action in actions if action["op"] == "record_belief")
        node_kinds.update("InfoGap" for action in actions if action["op"] == "record_info_gap")
        node_kinds.update("LedgerRef" for action in actions if action["op"] == "link_ledger_ref")
        rel_types = {action["type"] for action in actions if action["op"] == "upsert_relationship"}
        rel_types.update(action["relationship"] for action in actions if action["op"] == "link_ledger_ref")

        for expected in ("Novel", "Chapter", "Scene", "Timeline", "TimePoint", "Event", "Character", "Location", "Concept"):
            self.assertIn(expected, node_kinds)
        for expected in ("State", "Truth", "Belief", "Secret", "InfoGap", "LedgerRef"):
            self.assertIn(expected, node_kinds)
        for expected in ("HAS_TIMELINE", "HAS_TIMEPOINT", "HAS_SCENE", "HAS_EVENT", "AT_TIME", "INVOLVES", "CREATES_LEDGER"):
            self.assertIn(expected, rel_types)
        self.assertGreaterEqual(sum(1 for action in actions if action["op"] == "link_ledger_ref"), 9)

    def test_import_seed_can_reset_and_apply_actions(self):
        store = self.make_store()

        result = store.import_seed(CHAPTER_1_GRAPH_SEED, reset_project=True)

        self.assertTrue(result["ok"], result)
        self.assertGreater(len(result["applied"]), 20)
        cyphers = "\n".join(cypher for cypher, _ in store.driver.calls if cypher != "SESSION")
        self.assertIn("DETACH DELETE", cyphers)
        self.assertIn("MERGE (n:GraphNode:Character", cyphers)
        self.assertIn("MERGE (n:GraphNode:Timeline", cyphers)
        self.assertIn("MERGE (a)-[r:CREATES_LEDGER]->(b)", cyphers)

    def test_context_brief_renders_clean_writer_sections(self):
        responses = [
            (
                "graph_context: timeline",
                [
                    {
                        "timepoint_id": "TP-001-02",
                        "label": "CH-001 午休",
                        "global_order": 1020,
                        "local_order": 2,
                        "certainty": "estimated",
                        "linked_items": [
                            {"id": "SCN-001-02", "kind": "Scene", "title": "晚晴咖啡重逢"},
                            {"id": "EVT-001-02", "kind": "Event", "title": "林暮晨在晚晴咖啡重逢苏晚晴"},
                        ],
                    }
                ],
            ),
            (
                "graph_context: chapter_events",
                [
                    {
                        "scene_id": "SCN-001-02",
                        "scene_title": "晚晴咖啡重逢",
                        "event_id": "EVT-001-02",
                        "event_title": "林暮晨在晚晴咖啡重逢苏晚晴",
                        "event_summary": "他发现店主是七年前分开的苏晚晴。",
                    }
                ],
            ),
            (
                "graph_context: current_states",
                [
                    {
                        "subject_id": "char_lin_muchen",
                        "subject_name": "林暮晨",
                        "state_type": "emotion_state",
                        "value": "被重逢击穿防线",
                    }
                ],
            ),
            (
                "graph_context: cognition_locks",
                [
                    {
                        "holder_id": "char_lin_muchen",
                        "holder_name": "林暮晨",
                        "belief_summary": "贸然靠近可能再次伤害苏晚晴。",
                        "contradicts_truth": None,
                    }
                ],
            ),
            (
                "graph_context: causal_threads",
                [
                    {
                        "source_id": "EVT-001-02",
                        "source_title": "重逢",
                        "relationship": "DIRECT_CAUSE",
                        "target_id": "EVT-001-03",
                        "target_title": "克制对话",
                    }
                ],
            ),
            (
                "graph_context: ledger_mapping",
                [
                    {
                        "event_id": "EVT-001-02",
                        "event_title": "重逢",
                        "relationship": "CREATES_LEDGER",
                        "ledger_id": "DES-001",
                        "ledger_type": "desire",
                        "ledger_title": "弥补过去的错误",
                        "ledger_status": "active",
                    }
                ],
            ),
        ]
        store = self.make_store(responses=responses)

        brief = store.get_graph_context("CH-001", character_ids=["char_lin_muchen"])

        self.assertIn("# Graph Context Brief: CH-001", brief)
        self.assertIn("## Timeline", brief)
        self.assertIn("TP-001-02", brief)
        self.assertIn("## Chapter Context", brief)
        self.assertIn("## Cognition Locks", brief)
        self.assertIn("林暮晨", brief)
        self.assertIn("DES-001", brief)
        self.assertIn("Writer rule", brief)
        self.assertNotIn("MATCH (", brief)


@unittest.skipUnless(
    os.getenv("RUN_NEO4J_LIVE") == "1" and os.getenv("NEO4J_PASSWORD"),
    "Set RUN_NEO4J_LIVE=1 and Neo4j environment variables to run the remote smoke test.",
)
class Neo4jLiveSmokeTests(unittest.TestCase):
    def test_remote_seed_context_smoke(self):
        store = NovelGraphStore.from_env()
        try:
            store.init_schema()
            seed_result = store.import_seed(CHAPTER_1_GRAPH_SEED, reset_project=True)
            context = store.get_graph_context(
                "CH-001",
                character_ids=["char_lin_muchen", "char_su_wanqing"],
                max_events=6,
            )
        finally:
            store.close()

        self.assertTrue(seed_result["ok"], seed_result)
        self.assertIn("林暮晨", context)
        self.assertIn("DES-001", context)
        self.assertIn("Cognition Locks", context)


if __name__ == "__main__":
    unittest.main()
