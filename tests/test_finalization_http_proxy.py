"""Tests for finalization_http_proxy — no real HTTP server needed."""
import io
import json
import unittest
from unittest.mock import MagicMock

from my_novel_agent.finalization_http_proxy import FinalizationProxyHandler, start_proxy_server


def _make_handler():
    """Create a handler instance with mocked I/O (no socket)."""
    handler = FinalizationProxyHandler.__new__(FinalizationProxyHandler)
    handler.wfile = io.BytesIO()
    handler.rfile = io.BytesIO()
    handler.headers = {}
    handler.path = "/"
    handler.requestline = ""
    handler.request_version = "HTTP/1.1"
    handler.client_address = ("127.0.0.1", 12345)
    # Capture send_response / send_header / end_headers
    handler._response_code = None
    handler._response_headers = {}
    handler.send_response = MagicMock(side_effect=lambda code: setattr(handler, "_response_code", code))
    handler.send_header = MagicMock(side_effect=lambda k, v: handler._response_headers.__setitem__(k, v))
    handler.end_headers = MagicMock()
    handler.send_error = MagicMock()
    return handler


class TestParseOp(unittest.TestCase):
    """Tests for FinalizationProxyHandler._parse_op (static)."""

    def test_valid_body(self):
        body = json.dumps({"op": {"action": "upsert", "kind": "character"}}).encode()
        result = FinalizationProxyHandler._parse_op(body)
        self.assertEqual(result, {"action": "upsert", "kind": "character"})

    def test_missing_op_key(self):
        body = json.dumps({"data": 123}).encode()
        with self.assertRaises(ValueError) as ctx:
            FinalizationProxyHandler._parse_op(body)
        self.assertIn("op", str(ctx.exception))

    def test_op_not_dict(self):
        body = json.dumps({"op": "string"}).encode()
        with self.assertRaises(ValueError):
            FinalizationProxyHandler._parse_op(body)

    def test_invalid_json(self):
        with self.assertRaises(json.JSONDecodeError):
            FinalizationProxyHandler._parse_op(b"not json")

    def test_nested_op_preserved(self):
        nested = {"action": "upsert", "properties": {"name": "Alice", "tags": ["hero"]}}
        body = json.dumps({"op": nested}).encode()
        result = FinalizationProxyHandler._parse_op(body)
        self.assertEqual(result["properties"]["tags"], ["hero"])


class TestSendJson(unittest.TestCase):
    """Tests for _send_json response writing."""

    def test_writes_correct_response(self):
        handler = _make_handler()
        data = {"ok": True, "applied": []}
        handler._send_json(200, data)

        handler.send_response.assert_called_once_with(200)
        handler.end_headers.assert_called_once()
        # Check written body
        written = handler.wfile.getvalue()
        parsed = json.loads(written)
        self.assertTrue(parsed["ok"])
        self.assertEqual(parsed["applied"], [])

    def test_error_response(self):
        handler = _make_handler()
        handler._send_json(400, {"ok": False, "error": "bad input"})
        handler.send_response.assert_called_with(400)
        parsed = json.loads(handler.wfile.getvalue())
        self.assertFalse(parsed["ok"])

    def test_cors_header_present(self):
        handler = _make_handler()
        handler._send_json(200, {"ok": True})
        # Verify Access-Control-Allow-Origin was sent
        calls = {k: v for k, v in handler._response_headers.items()}
        self.assertEqual(calls.get("Access-Control-Allow-Origin"), "*")


class TestDoOptions(unittest.TestCase):
    """Tests for CORS preflight handler."""

    def test_options_returns_cors_headers(self):
        handler = _make_handler()
        handler.do_OPTIONS()

        handler.send_response.assert_called_once_with(204)
        self.assertEqual(handler._response_headers.get("Access-Control-Allow-Origin"), "*")
        self.assertIn("POST", handler._response_headers.get("Access-Control-Allow-Methods", ""))
        self.assertEqual(handler._response_headers.get("Access-Control-Allow-Headers"), "Content-Type")
        handler.end_headers.assert_called_once()


class TestDoPostRouting(unittest.TestCase):
    """Tests for POST path routing."""

    def test_unknown_path_returns_404(self):
        handler = _make_handler()
        handler.path = "/api/unknown"
        handler.do_POST()
        handler.send_error.assert_called_once_with(404)

    def test_graph_op_path_does_not_404(self):
        handler = _make_handler()
        handler.path = "/api/graph/op"
        # Provide valid body so _handle_graph_op can parse
        body = json.dumps({"op": {"action": "upsert"}}).encode()
        handler.rfile = io.BytesIO(body)
        handler.headers = {"Content-Length": str(len(body))}

        # Mock store
        mock_store = MagicMock()
        mock_store.update_graph.return_value = {"ok": True, "applied": []}
        FinalizationProxyHandler.store_factory = lambda: mock_store

        handler.do_POST()
        handler.send_error.assert_not_called()


class TestStartProxyServer(unittest.TestCase):
    """Test that start_proxy_server returns a daemon thread."""

    def test_returns_daemon_thread(self):
        thread = start_proxy_server(lambda: None, port=19999)
        try:
            self.assertIsInstance(thread, type(thread))  # basic sanity
            self.assertTrue(thread.daemon)
            self.assertTrue(thread.is_alive())
        finally:
            # Thread is daemon, will die when test process exits
            pass


if __name__ == "__main__":
    unittest.main()
