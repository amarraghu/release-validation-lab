"""A small JSON-over-HTTP front door for the engine.

    GET  /health  -> {"status": "ok", "version": "..."}
    POST /query   {"sql": "..."} -> {"columns": [...], "rows": [[...]], "stats": {...}}

User errors (bad SQL, unknown table) return 400; anything else returns 500.
Run it with:  python -m minisnow.api.server --port 8080
"""

import argparse
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import minisnow
from minisnow.engine import Engine
from minisnow.errors import SqlError


def _handler_for(engine: Engine, lock: threading.Lock):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):  # keep test output quiet
            return

        def _send(self, status: int, payload: dict) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/health":
                self._send(200, {"status": "ok", "version": minisnow.__version__})
            else:
                self._send(404, {"error": "not found"})

        def do_POST(self):
            if self.path != "/query":
                self._send(404, {"error": "not found"})
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                payload = json.loads(self.rfile.read(length) or b"{}")
                sql = payload["sql"]
            except (ValueError, KeyError, TypeError):
                self._send(400, {"error": "body must be JSON with a 'sql' field", "type": "BadRequest"})
                return
            try:
                with lock:
                    result = engine.execute(sql)
            except SqlError as exc:
                self._send(400, {"error": str(exc), "type": type(exc).__name__})
                return
            except Exception as exc:  # an engine bug, not a user error
                self._send(500, {"error": str(exc), "type": "InternalError"})
                return
            self._send(200, {
                "columns": result.columns,
                "rows": [list(r) for r in result.rows],
                "stats": result.stats,
                "message": result.message,
            })

    return Handler


def make_server(host: str = "127.0.0.1", port: int = 0, engine: Engine = None) -> ThreadingHTTPServer:
    engine = engine or Engine()
    server = ThreadingHTTPServer((host, port), _handler_for(engine, threading.Lock()))
    server.daemon_threads = True
    return server


def serve_in_thread(host: str = "127.0.0.1", port: int = 0, engine: Engine = None):
    """Start a server on a background thread. Returns (server, base_url)."""
    server = make_server(host, port, engine)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    actual_host, actual_port = server.server_address[:2]
    return server, f"http://{actual_host}:{actual_port}"


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description="Run the minisnow HTTP API")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    args = parser.parse_args(argv)
    server = make_server(args.host, args.port)
    host, port = server.server_address[:2]
    print(f"minisnow {minisnow.__version__} listening on http://{host}:{port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
