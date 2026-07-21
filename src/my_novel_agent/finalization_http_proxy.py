"""Lightweight HTTP proxy for viewer to apply graph/ledger/card operations."""
import json
import threading
from http.server import HTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from my_novel_agent.novel_ledgers import update_ledgers
from my_novel_agent.character_cards import update_character_cards


class FinalizationProxyHandler(BaseHTTPRequestHandler):
    """Handles POST /api/{graph,ledger,card}/op from the viewer."""

    store_factory: Callable = None  # Set by start_proxy_server()
    workdir: Optional[Path] = None
    ledger_root: Optional[Path] = None

    def do_POST(self):
        if self.path == "/api/graph/op":
            self._handle_graph_op()
        elif self.path == "/api/graph/ops":
            self._handle_graph_ops_batch()
        elif self.path == "/api/ledger/op":
            self._handle_domain_op("ledger")
        elif self.path == "/api/card/op":
            self._handle_domain_op("card")
        else:
            self.send_error(404)

    def do_OPTIONS(self):
        """Handle CORS preflight."""
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    # ── Graph (existing) ──

    def _handle_graph_op(self):
        try:
            body = self._read_body()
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

    def _handle_graph_ops_batch(self):
        """POST /api/graph/ops — apply all ops in a single transaction."""
        try:
            body = self._read_body()
            data = json.loads(body)
            ops = data.get("ops")
            if not isinstance(ops, list) or not ops:
                raise ValueError("Request body must contain 'ops' array")
            store = self.__class__.store_factory()
            try:
                result = store.update_graph(ops)
            finally:
                store.close()
            self._send_json(200, result)
        except ValueError as e:
            self._send_json(400, {"ok": False, "error": str(e)})
        except Exception as e:
            self._send_json(500, {"ok": False, "error": str(e)})

    # ── Ledger / Card ──

    def _handle_domain_op(self, domain: str):
        workdir = self.__class__.workdir
        ledger_root = self.__class__.ledger_root
        if domain == "ledger" and ledger_root is None:
            self._send_json(503, {"ok": False, "error": "ledger_root not configured"})
            return
        if domain == "card" and workdir is None:
            self._send_json(503, {"ok": False, "error": "workdir not configured"})
            return

        try:
            body = self._read_body()
            data = json.loads(body)
            op = data.get("op")
            if not isinstance(op, dict):
                raise ValueError("Request body must contain 'op' object")

            # Read chapter_id from finalization.json
            finalization_dir = workdir / "planning" / "finalizations"
            plan_path = finalization_dir / "finalization.json"
            chapter_id = "CH-000"
            if plan_path.exists():
                try:
                    plan = json.loads(plan_path.read_text(encoding="utf-8"))
                    chapter_id = plan.get("chapter_id", "CH-000")
                except (json.JSONDecodeError, OSError):
                    pass

            # Apply the single action
            if domain == "ledger":
                result = update_ledgers(ledger_root, chapter_id, [op])
            else:
                result = update_character_cards(workdir, chapter_id, [op])

            # On success, remove the applied action from the action file
            if result.get("ok"):
                self._remove_action_from_file(domain, op, finalization_dir)

            self._send_json(200, result)
        except ValueError as e:
            self._send_json(400, {"ok": False, "error": str(e)})
        except Exception as e:
            self._send_json(500, {"ok": False, "error": str(e)})

    def _remove_action_from_file(self, domain: str, applied_op: dict, finalization_dir: Path):
        """Remove the applied action from the domain action file."""
        filenames = {"ledger": "ledger_actions.json", "card": "card_actions.json"}
        path = finalization_dir / filenames[domain]
        if not path.exists():
            return
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            actions = payload.get("actions", []) if isinstance(payload, dict) else []
            # Find and remove the matching action (by index position — first match)
            for i, a in enumerate(actions):
                if a is applied_op or a == applied_op:
                    actions.pop(i)
                    break
            if isinstance(payload, dict):
                payload["actions"] = actions
            else:
                payload = actions
            path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        except (json.JSONDecodeError, OSError):
            pass

    # ── Helpers ──

    def _read_body(self) -> bytes:
        length = int(self.headers.get("Content-Length", 0))
        return self.rfile.read(length)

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


def start_proxy_server(
    store_factory: Callable,
    workdir: Optional[Path] = None,
    ledger_root: Optional[Path] = None,
    port: int = 18765,
) -> threading.Thread:
    """Start the proxy server in a daemon thread. Returns the thread."""
    handler = FinalizationProxyHandler
    handler.store_factory = store_factory
    handler.workdir = Path(workdir) if workdir else None
    handler.ledger_root = Path(ledger_root) if ledger_root else None
    server = HTTPServer(("127.0.0.1", port), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return thread
