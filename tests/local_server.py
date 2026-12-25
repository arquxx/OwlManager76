"""A web server on this computer for the network tests, which can also misbehave the ways real ones do."""

from __future__ import annotations

import contextlib
import threading
import time
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class LocalServer:
    """Answers every request with `answer(request)` and remembers the requests it got."""

    def __init__(self, answer: Callable[[BaseHTTPRequestHandler], None]) -> None:
        self.requests: list[tuple[str, str, dict[str, str], bytes]] = []
        self.closing = threading.Event()
        outer = self

        class _Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args: object) -> None:
                pass

            def _handle(self) -> None:
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                outer.requests.append((self.command, self.path, {k.lower(): v for k, v in self.headers.items()}, body))
                with contextlib.suppress(OSError):  # the app stopped listening
                    answer(self)

            do_GET = do_POST = do_PUT = do_DELETE = _handle

        self._http = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self._http.daemon_threads = True
        self.url = f"http://127.0.0.1:{self._http.server_address[1]}"
        threading.Thread(target=self._http.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()

    def close(self) -> None:
        self.closing.set()
        self._http.shutdown()
        self._http.server_close()

    def hang(self, _request: BaseHTTPRequestHandler) -> None:
        """Take the request and never answer, like a server that is overloaded."""
        self.closing.wait(30)


def reply(
    request: BaseHTTPRequestHandler,
    body: bytes = b"",
    status: int = 200,
    headers: dict[str, str] | None = None,
    announce: int | None = None,
) -> None:
    """Answer a request. `announce` is a Content-Length that differs from the real one."""
    request.send_response(status)
    request.send_header("Content-Length", str(len(body) if announce is None else announce))
    for name, value in (headers or {}).items():
        request.send_header(name, value)
    request.end_headers()
    request.wfile.write(body)


def drop(request: BaseHTTPRequestHandler) -> None:
    """Close the connection without an answer."""
    request.close_connection = True


def trickle(request: BaseHTTPRequestHandler, pieces: int, pause: float) -> None:
    """Send one byte at a time, like a very slow connection."""
    request.send_response(200)
    request.send_header("Content-Length", str(pieces))
    request.end_headers()
    for _ in range(pieces):
        request.wfile.write(b"x")
        request.wfile.flush()
        time.sleep(pause)
