import os
import unittest

from graph_seed import CHAPTER_1_GRAPH_SEED
from novel_graph import NODE_KINDS, NovelGraphStore

LIVE_SMOKE_ENV = "RUN_LIVE_SMOKE"


def _neo4j_live_ready() -> bool:
    return os.getenv(LIVE_SMOKE_ENV) == "1" and bool(os.getenv("NEO4J_PASSWORD"))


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
                {
                    "op": "upsert_node",
                    "node": {
                        "kind": "TimePoint",
                        "id": "TP-002-01",
                        "timeline_id": "TL-MAIN",
                        "calendar_date": "2003-04-02",
                        "day_part": "morning",
                        "precision": "day_part",
                    },
                },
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

    def test_mainline_timepoint_requires_iso_calendar_date(self):
        store = self.make_store()

        result = store.validate_graph_actions(
            [
                {
                    "op": "upsert_node",
                    "node": {
                        "kind": "TimePoint",
                        "id": "TP-002-01",
                        "timeline_id": "TL-MAIN",
                        "day_part": "morning",
                        "precision": "day_part",
                    },
                }
            ]
        )

        self.assertFalse(result["ok"])
        self.assertIn("calendar_date", result["errors"][0])
        self.assertEqual([], store.driver.calls)

    def test_mainline_relationship_requires_structured_timepoint_date(self):
        store = self.make_store()

        result = store.validate_graph_actions(
            [
                {"op": "upsert_node", "node": {"kind": "TimePoint", "id": "TP-002-01", "label": "第二天早晨"}},
                {"op": "upsert_relationship", "from_id": "TL-MAIN", "to_id": "TP-002-01", "type": "HAS_TIMEPOINT"},
            ]
        )

        self.assertFalse(result["ok"])
        self.assertIn("calendar_date", result["errors"][0])

    def test_legacy_timepoint_without_timeline_id_is_allowed_with_warning(self):
        store = self.make_store()

        result = store.validate_graph_actions(
            [{"op": "upsert_node", "node": {"kind": "TimePoint", "id": "TP-LEGACY", "label": "CH-001 午后"}}]
        )

        self.assertTrue(result["ok"], result)
        self.assertIn("warnings", result)
        self.assertTrue(any("calendar_date" in warning for warning in result["warnings"]))

    def test_factual_nodes_warn_for_missing_soft_anchors(self):
        store = self.make_store()

        result = store.validate_graph_actions(
            [
                {
                    "op": "upsert_node",
                    "node": {
                        "kind": "Truth",
                        "id": "TRUTH-002-01",
                        "summary": "林暮晨开始意识到自己一直在回避。",
                        "status": "superseded",
                        "source_chapter": "CH-002",
                    },
                }
            ]
        )

        self.assertTrue(result["ok"], result)
        self.assertTrue(any("source_quote" in warning for warning in result["warnings"]))
        self.assertTrue(any("superseded_by_event" in warning for warning in result["warnings"]))

    def test_mainline_timepoints_reject_same_chapter_backwards_order(self):
        store = self.make_store()

        result = store.validate_graph_actions(
            [
                {
                    "op": "upsert_node",
                    "node": {
                        "kind": "TimePoint",
                        "id": "TP-002-01",
                        "timeline_id": "TL-MAIN",
                        "chapter_id": "CH-002",
                        "local_order": 1,
                        "calendar_date": "2003-04-05",
                        "day_part": "morning",
                        "precision": "day_part",
                    },
                },
                {
                    "op": "upsert_node",
                    "node": {
                        "kind": "TimePoint",
                        "id": "TP-002-02",
                        "timeline_id": "TL-MAIN",
                        "chapter_id": "CH-002",
                        "local_order": 2,
                        "calendar_date": "2003-04-04",
                        "day_part": "night",
                        "precision": "day_part",
                    },
                },
            ]
        )

        self.assertFalse(result["ok"])
        self.assertIn("moves backwards", result["errors"][0])

    def test_validate_graph_actions_rejects_invalid_actions_without_writes(self):
        store = self.make_store()

        result = store.validate_graph_actions([{"op": "raw_cypher", "cypher": "MATCH (n) DELETE n"}])

        self.assertFalse(result["ok"])
        self.assertIn("unsupported op", result["errors"][0])
        self.assertEqual([], store.driver.calls)

    def test_graph_contract_only_exposes_kind_descriptions(self):
        store = self.make_store()

        summary_contract = store.get_graph_contract(detail="summary")
        full_contract = store.get_graph_contract(detail="full")

        for contract in (summary_contract, full_contract):
            self.assertEqual(["KINDS"], list(contract.keys()))
            self.assertEqual(set(NODE_KINDS), set(contract["KINDS"].keys()))
            for kind in NODE_KINDS:
                description = contract["KINDS"][kind]
                self.assertIsInstance(description, str)
                self.assertTrue(description.strip())
            for removed_section in ("project_namespace", "supported", "timeline", "boundaries", "summary"):
                self.assertNotIn(removed_section, contract)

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
        responses = [
            ("CALL db.labels()", [{"label": "Character"}]),
            ("CALL db.relationshipTypes()", [{"relationshipType": "HAS_EVENT"}]),
            ("CALL db.propertyKeys()", [{"propertyKey": "project_id"}]),
        ]
        store = self.make_store(responses=responses)

        labels = store.read_cypher("CALL db.labels() YIELD label RETURN label", limit=5)
        rels = store.read_cypher("CALL db.relationshipTypes() YIELD relationshipType RETURN relationshipType", limit=5)
        props = store.read_cypher("CALL db.propertyKeys() YIELD propertyKey RETURN propertyKey", limit=5)

        self.assertTrue(labels["ok"])
        self.assertTrue(labels["metadata_query"])
        self.assertEqual("Character", labels["items"][0]["label"])
        self.assertTrue(rels["metadata_query"])
        self.assertEqual("HAS_EVENT", rels["items"][0]["relationshipType"])
        self.assertTrue(props["metadata_query"])
        self.assertEqual("project_id", props["items"][0]["propertyKey"])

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

    def test_seed_timepoints_use_absolute_story_dates(self):
        actions = CHAPTER_1_GRAPH_SEED["actions"]
        timepoints = [
            action["node"]
            for action in actions
            if action["op"] == "upsert_node" and action["node"].get("kind") == "TimePoint"
        ]

        self.assertTrue(timepoints)
        for point in timepoints:
            self.assertEqual("TL-MAIN", point.get("timeline_id"))
            self.assertRegex(point.get("calendar_date", ""), r"^\d{4}-\d{2}-\d{2}$")
            self.assertIn(point.get("precision"), {"date", "day_part", "minute"})
            self.assertIn("2003年", point.get("display", ""))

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

@unittest.skipUnless(
    _neo4j_live_ready(),
    "Set RUN_LIVE_SMOKE=1 and Neo4j environment variables to run the remote smoke test.",
)
class Neo4jLiveSmokeTests(unittest.TestCase):
    def test_remote_seed_read_cypher_smoke(self):
        store = NovelGraphStore.from_env()
        try:
            store.init_schema()
            seed_result = store.import_seed(CHAPTER_1_GRAPH_SEED, reset_project=True)
            labels = store.read_cypher("CALL db.labels() YIELD label RETURN label", limit=25)
            context = store.read_cypher(
                "MATCH (n:GraphNode {project_id: $project_id}) "
                "WHERE n.id IN ['char_lin_muchen', 'DES-001'] "
                "RETURN n.id AS id, n.kind AS kind "
                "LIMIT 10",
            )
        finally:
            store.close()

        self.assertTrue(seed_result["ok"], seed_result)
        self.assertTrue(labels["metadata_query"])
        returned_ids = {item["id"] for item in context["items"]}
        self.assertIn("char_lin_muchen", returned_ids)
        self.assertIn("DES-001", returned_ids)


if __name__ == "__main__":
    unittest.main()
