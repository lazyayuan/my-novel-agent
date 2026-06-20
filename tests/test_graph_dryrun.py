import unittest

from novel_graph import NovelGraphStore
from graph_dryrun import dryrun_graph_actions, _action_id


class FakeTransaction:
    """Minimal ManagedTransaction stand-in — records ops, auto-rollbacks on close."""

    def __init__(self, session):
        self._session = session
        self.closed = False

    def run(self, cypher, parameters=None, **kwargs):
        return self._session.run(cypher, parameters, **kwargs)

    def close(self):
        self.closed = True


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

    def execute_write(self, tx_func):
        return tx_func(FakeTransaction(self))

    def begin_transaction(self):
        return FakeTransaction(self)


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


class ActionIdTests(unittest.TestCase):
    def test_upsert_node(self):
        self.assertEqual(
            _action_id({"op": "upsert_node", "node": {"kind": "Event", "id": "EVT-001"}}),
            "upsert_node:Event:EVT-001",
        )

    def test_upsert_relationship(self):
        self.assertEqual(
            _action_id({"op": "upsert_relationship", "from_id": "A", "to_id": "B"}),
            "upsert_relationship:A->B",
        )

    def test_replace_current_state(self):
        self.assertEqual(
            _action_id({"op": "replace_current_state", "subject_id": "STATE-001"}),
            "replace_current_state:STATE-001",
        )

    def test_record_belief(self):
        self.assertEqual(
            _action_id({"op": "record_belief", "holder_id": "CHAR-001"}),
            "record_belief:CHAR-001",
        )

    def test_record_info_gap(self):
        self.assertEqual(
            _action_id({"op": "record_info_gap", "info_gap": {"id": "IG-001"}}),
            "record_info_gap:IG-001",
        )

    def test_link_ledger_ref(self):
        self.assertEqual(
            _action_id({"op": "link_ledger_ref", "subject_id": "DES-001"}),
            "link_ledger_ref:DES-001",
        )

    def test_unknown_op(self):
        self.assertEqual(_action_id({"op": "foo"}), "foo")

    def test_missing_op(self):
        self.assertEqual(_action_id({}), "?")


class DryrunGraphActionsTests(unittest.TestCase):
    def make_store(self, responses=None):
        return NovelGraphStore(FakeDriver(responses=responses), project_id="test-project")

    def test_valid_upsert_node_returns_ok_per_action(self):
        store = self.make_store()
        actions = [
            {"op": "upsert_node", "node": {"kind": "Event", "id": "EVT-001"}},
        ]

        report = dryrun_graph_actions(store, actions)

        self.assertEqual(len(report), 1)
        self.assertTrue(report[0]["ok"])
        self.assertEqual(report[0]["op"], "upsert_node:Event:EVT-001")

    def test_multiple_valid_actions_all_ok(self):
        store = self.make_store()
        actions = [
            {"op": "upsert_node", "node": {"kind": "Event", "id": "EVT-001"}},
            {"op": "upsert_node", "node": {"kind": "Character", "id": "CHAR-001"}},
        ]

        report = dryrun_graph_actions(store, actions)

        self.assertEqual(len(report), 2)
        self.assertTrue(all(r["ok"] for r in report))

    def test_invalid_action_returns_error(self):
        store = self.make_store()
        actions = [
            {"op": "upsert_node", "node": {"kind": "Dragon", "id": "X"}},
        ]

        report = dryrun_graph_actions(store, actions)

        self.assertEqual(len(report), 1)
        self.assertFalse(report[0]["ok"])
        self.assertIn("error", report[0])

    def test_unsupported_op_returns_error(self):
        store = self.make_store()
        actions = [
            {"op": "raw_cypher", "cypher": "MATCH (n) DETACH DELETE n"},
        ]

        report = dryrun_graph_actions(store, actions)

        self.assertEqual(len(report), 1)
        self.assertFalse(report[0]["ok"])
        self.assertIn("unsupported", report[0]["error"])

    def test_transaction_is_closed_after_dryrun(self):
        store = self.make_store()
        actions = [
            {"op": "upsert_node", "node": {"kind": "Event", "id": "EVT-001"}},
        ]

        # Capture the transaction created inside dryrun
        original_begin = FakeSession.begin_transaction
        captured_tx = {}

        def capturing_begin(self_session):
            tx = original_begin(self_session)
            captured_tx["tx"] = tx
            return tx

        FakeSession.begin_transaction = capturing_begin
        try:
            dryrun_graph_actions(store, actions)
        finally:
            FakeSession.begin_transaction = original_begin

        self.assertIn("tx", captured_tx)
        self.assertTrue(captured_tx["tx"].closed)

    def test_tx_parameter_is_passed_to_update_graph(self):
        """Verify that update_graph receives our explicit tx (no new session created)."""
        store = self.make_store()
        actions = [
            {"op": "upsert_node", "node": {"kind": "Event", "id": "EVT-001"}},
        ]

        dryrun_graph_actions(store, actions)

        # Should have exactly one SESSION call (from dryrun's own session.begin_transaction)
        session_calls = [c for c in store.driver.calls if c[0] == "SESSION"]
        self.assertEqual(len(session_calls), 1)

    def test_dryrun_does_not_commit(self):
        """The dry-run should never call execute_write — it uses begin_transaction directly."""
        store = self.make_store()
        actions = [
            {"op": "upsert_node", "node": {"kind": "Event", "id": "EVT-001"}},
        ]

        # Track execute_write calls
        execute_write_calls = []
        original_execute = FakeSession.execute_write

        def track_execute(self_session, tx_func):
            execute_write_calls.append(tx_func)
            return original_execute(self_session, tx_func)

        FakeSession.execute_write = track_execute
        try:
            dryrun_graph_actions(store, actions)
        finally:
            FakeSession.execute_write = original_execute

        # dryrun uses begin_transaction, NOT execute_write
        self.assertEqual(len(execute_write_calls), 0)

    def test_empty_actions_returns_empty_report(self):
        store = self.make_store()

        report = dryrun_graph_actions(store, [])

        self.assertEqual(report, [])


if __name__ == "__main__":
    unittest.main()
