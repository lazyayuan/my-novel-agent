"""Lightweight HTTP proxy for viewer to apply graph operations via Neo4j."""
import json
import threading
from http.server import HTTPServer, BaseHTTPRequestHandler
from typing import Any, Callable, Dict


class FinalizationProxyHandler(BaseHTTPRequestHandler):
    """Handles POST /api/graph/op from the viewer."""

    store_factory: Callable = None  # Set by start_proxy_server()

    def do_POST(self):
        if self.path == "/api/graph/op":
            self._handle_graph_op()
        else:
            self.send_error(404)

    def do_OPTIONS(self):
        """Handle CORS preflight."""
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def _handle_graph_op(self):
        try:
            length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(length)
            op = self._parse_op(body)
            store = self.__class__.store_factory()
            try:
                result = store.update_graph([op])
            finally:
                store.close()
            self._send_json(200, result)
        except ValueError as e:
            self._send_json(400, {"ok": False, "error": str(e)})
        except Exception as e:
            self._send_json(500, {"ok": False, "error": str(e)})

    @staticmethod
    def _parse_op(body: bytes) -> Dict[str, Any]:
        data = json.loads(body)
        if "op" not in data or not isinstance(data["op"], dict):
            raise ValueError("Request body must contain 'op' object")
        return data["op"]

    def _send_json(self, code: int, data: Dict[str, Any]):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        pass  # Suppress default stderr logging


def start_proxy_server(store_factory: Callable, port: int = 18765) -> threading.Thread:
    """Start the proxy server in a daemon thread. Returns the thread."""
    handler = FinalizationProxyHandler
    handler.store_factory = store_factory
    server = HTTPServer(("127.0.0.1", port), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return thread
