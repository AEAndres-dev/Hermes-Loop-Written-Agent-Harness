"""A tiny OpenAI-compatible /chat/completions server for tests (stdlib only).

    with FakeLLM(lambda body: "reply text") as url:
        ...  # url = "http://127.0.0.1:<port>/v1"

The handler gets the parsed request body (plus "_headers") and returns the reply
text, or raises FakeError(status) to send an HTTP error.
"""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class FakeError(Exception):
    def __init__(self, status: int, message: str = "fake error"):
        super().__init__(message)
        self.status = status


class FakeLLM:
    def __init__(self, handler, delay: float = 0.0):
        self.handler = handler
        self.delay = delay
        self.bodies: list[dict] = []
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                body = json.loads(
                    self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}"
                )
                body["_headers"] = dict(self.headers)
                outer.bodies.append(body)
                if outer.delay:
                    time.sleep(outer.delay)
                try:
                    text = outer.handler(body)
                    status, payload = (
                        200,
                        {"choices": [{"message": {"role": "assistant", "content": text}}]},
                    )
                except FakeError as exc:
                    status, payload = exc.status, {"error": {"message": str(exc)}}  # type: ignore[dict-item]
                data = json.dumps(payload).encode("utf-8")
                try:
                    self.send_response(status)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                except OSError:
                    pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self) -> str:
        self.thread.start()
        return f"http://127.0.0.1:{self.server.server_address[1]}/v1"

    def __exit__(self, *exc) -> None:
        self.server.shutdown()
        self.server.server_close()
