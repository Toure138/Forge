"""The local relay of the live Drive test (spec 006, T072; plan P17, U9, Q4).

Google sends the browser back to a redirect URI. The application of the live test has no port (it
runs in memory): this small `http.server` receives the browser in its place, on 127.0.0.1 only,
and hands Google's answer to the test.

- `GET /` sends the browser to the consent page: the test prints `http://localhost:<port>/` and
  never the address of Google, which carries the account (`login_hint`) and the `state`.
- `GET /callback` is accepted once, with the expected `state` and either a code or an error; then
  the relay closes. Anything else is refused, and the relay keeps waiting until its time limit.

It prints and logs nothing, its pages are fixed texts, and the representation of an answer is
empty: no query string is ever shown. A request whose `Host` is not the relay's own is refused
(another site that reaches the loopback under its own name).
"""

import hmac
import socket
import sys
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, HTTPServer
from socketserver import TCPServer, ThreadingMixIn
from types import TracebackType
from typing import Any, Final, Self
from urllib.parse import parse_qs, urlsplit

LOOPBACK: Final = "127.0.0.1"
CALLBACK_PATH: Final = "/callback"
BIND_SECONDS: Final = 5.0  # the previous relay of the test may just have released the port
REQUEST_SECONDS: Final = 5.0  # a connection that says nothing

_DONE: Final = "C'est reçu. Tu peux fermer cet onglet et revenir au test."
_REFUSED: Final = "Demande refusée par le relais du test."


def redirect_uri(port: int) -> str:
    """The redirect URI to declare at Google for this port."""
    return f"http://localhost:{port}{CALLBACK_PATH}"


class RelayError(Exception):
    """The port is taken, or nobody came back in time. Its message is for the person (French)."""


@dataclass(frozen=True)
class Answer:
    """What Google gave: `state`, and `code` or `error`. Never shown."""

    params: dict[str, str] = field(repr=False)


class _Server(ThreadingMixIn, HTTPServer):
    daemon_threads = True
    # Windows: SO_REUSEADDR would let another program listen on the same port.
    allow_reuse_address = sys.platform != "win32"

    def __init__(self, port: int, relay: "ConsentRelay") -> None:
        self.relay = relay
        super().__init__((LOOPBACK, port), _Handler)

    def server_bind(self) -> None:
        if sys.platform == "win32":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        TCPServer.server_bind(self)  # not HTTPServer's, which looks a name up
        self.server_name, self.server_port = "localhost", self.server_address[1]

    def handle_error(self, request: Any, client_address: Any) -> None:
        """Silent: the default one prints a traceback."""


class _Handler(BaseHTTPRequestHandler):
    server: _Server
    timeout = REQUEST_SECONDS

    def log_message(self, format: str, *args: Any) -> None:
        """Silent: the default one prints the request line, query string included."""

    def version_string(self) -> str:
        return "relay"

    def send_error(self, code: int, message: str | None = None, explain: str | None = None) -> None:
        """A fixed page: the default one repeats the request."""
        self._page(code, _REFUSED)

    def _page(self, status: int, text: str, **headers: str) -> None:
        body = f'<!doctype html><meta charset="utf-8"><title>Forge</title><p>{text}</p>'.encode()
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        relay = self.server.relay
        if self.headers.get("Host") not in relay.hosts:
            return self._page(400, _REFUSED)
        parts = urlsplit(self.path)
        if parts.path == "/":
            self._page(302, "Redirection.", Location=relay.target)
            relay.note_opened()
            return None
        if parts.path != CALLBACK_PATH:
            return self._page(404, _REFUSED)
        status = relay.receive(parse_qs(parts.query))
        try:
            return self._page(status, _DONE if status == 200 else _REFUSED)
        finally:
            if status == 200:
                relay.note_answered()


class ConsentRelay:
    """One consent: `with ConsentRelay(address, state, port=…) as relay:` listens; `wait` returns
    Google's answer and closes. `target`: where `/` sends the browser; `state`: the one of the
    request being answered."""

    def __init__(self, target: str, state: str, *, port: int) -> None:
        self.target = target
        self._state = state
        self._wanted_port = port
        self._server: _Server | None = None
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._answer: Answer | None = None
        self._answered = threading.Event()
        self._opened = threading.Event()
        self.port = port
        self.hosts: frozenset[str] = frozenset()

    def __repr__(self) -> str:
        return f"ConsentRelay(port={self.port})"

    @property
    def address(self) -> str:
        """The page the person opens: it names nobody."""
        return f"http://localhost:{self.port}/"

    @property
    def bound_to(self) -> tuple[str, int]:
        assert self._server is not None
        host, port = self._server.socket.getsockname()[:2]
        return host, port

    def __enter__(self) -> Self:
        deadline = time.monotonic() + (BIND_SECONDS if self._wanted_port else 0)
        while True:
            try:
                self._server = _Server(self._wanted_port, self)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise RelayError(
                        f"Le port {self._wanted_port} de ce poste est déjà pris : ferme le "
                        "programme qui l'utilise, puis relance le test."
                    ) from None
                time.sleep(0.2)
        self.port = self._server.server_port
        self.hosts = frozenset({f"localhost:{self.port}", f"{LOOPBACK}:{self.port}"})
        self._thread = threading.Thread(
            target=self._server.serve_forever, args=(0.05,), name="consent-relay", daemon=True
        )
        self._thread.start()
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()

    def close(self) -> None:
        """Stop listening. Idempotent."""
        server, self._server = self._server, None
        if server is not None:
            server.shutdown()
            server.server_close()
        if self._thread is not None:
            self._thread.join(REQUEST_SECONDS)
            self._thread = None

    # --- called by the server's threads ---

    def receive(self, query: dict[str, list[str]]) -> int:
        """Take Google's answer if it is the one expected, once; the HTTP status of the page."""
        states, codes, errors = (query.get(name, []) for name in ("state", "code", "error"))
        if len(states) != 1 or len(codes) + len(errors) != 1:
            return 400
        if not hmac.compare_digest(states[0].encode("utf-8"), self._state.encode("utf-8")):
            return 400
        kept = {"code": codes[0]} if codes else {"error": errors[0]}
        with self._lock:
            if self._answer is not None:
                return 410
            self._answer = Answer({"state": states[0], **kept})
        return 200

    def note_opened(self) -> None:
        self._opened.set()

    def note_answered(self) -> None:
        self._answered.set()

    # --- called by the test ---

    def opened(self, seconds: float) -> bool:
        """Whether the local page was opened, waiting at most `seconds`."""
        return self._opened.wait(seconds)

    def wait(self, seconds: float) -> Answer:
        """Google's answer, at most `seconds` from now; the relay is closed in every case."""
        try:
            if not self._answered.wait(seconds) or self._answer is None:
                raise RelayError(
                    "Personne n'est revenu de Google à temps "
                    f"(délai : {round(seconds / 60) or 1} min). Si Google a refusé le compte, "
                    "déclare-le comme utilisateur de test. Relance ensuite le test."
                )
            return self._answer
        finally:
            self.close()
