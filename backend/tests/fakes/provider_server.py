"""Fake model provider server (spec 003, plan P13).

The real LangChain clients (`ChatAnthropic`, `ChatGoogleGenerativeAI`, `ChatOpenAI`, `ChatOllama`)
point at it through their base URL. It listens on `127.0.0.1` (allowed by the network guard),
records every HTTP request (method, path, query, headers, body) and answers each one with the same
configurable status and body, an error by default. A test thus sees the request an agent really
sends (tools, generation settings added by middlewares) without any network access or LLM call.
"""

import json
import sys
import threading
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import TracebackType
from typing import Any, Self
from urllib.parse import urlsplit

DEFAULT_ERROR_BODY: dict[str, Any] = {
    "error": {"type": "invalid_request_error", "message": "fake provider server"}
}


class _QuietServer(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request: Any, client_address: Any) -> None:
        # SDK clients drop their keep-alive connections: not an error of the fake server.
        if isinstance(sys.exc_info()[1], ConnectionError):
            return
        super().handle_error(request, client_address)


@dataclass(frozen=True)
class RecordedRequest:
    method: str
    path: str
    query: str
    headers: dict[str, str]  # lower-cased names
    body: bytes
    json: Any | None = field(default=None)  # parsed body, None when it is not JSON


class FakeProviderServer:
    """`ThreadingHTTPServer` on `127.0.0.1:0`, used as a context manager.

    `respond()` changes the answer, `reset()` forgets the recorded requests.
    """

    host = "127.0.0.1"

    def __init__(
        self,
        status: int = 400,
        body: Any = None,
        *,
        content_type: str = "application/json",
    ) -> None:
        self._lock = threading.Lock()
        self._requests: list[RecordedRequest] = []
        self._thread: threading.Thread | None = None
        self.respond(status, DEFAULT_ERROR_BODY if body is None else body, content_type)
        self._server = _QuietServer((self.host, 0), self._handler_class())

    # --- configuration -------------------------------------------------------------------------

    def respond(
        self, status: int, body: Any = None, content_type: str = "application/json"
    ) -> None:
        """Answer every following request with `status` and `body` (bytes, str or JSON value)."""
        if body is None:
            body = DEFAULT_ERROR_BODY
        if isinstance(body, bytes):
            payload = body
        elif isinstance(body, str):
            payload = body.encode()
        else:
            payload = json.dumps(body).encode()
        with self._lock:
            self._status, self._payload, self._content_type = status, payload, content_type

    def reset(self) -> None:
        with self._lock:
            self._requests.clear()

    # --- observation ---------------------------------------------------------------------------

    @property
    def server_address(self) -> tuple[str, int]:
        host, port = self._server.server_address[:2]
        return str(host), int(port)

    @property
    def port(self) -> int:
        return self.server_address[1]

    @property
    def base_url(self) -> str:
        return f"http://{self.host}:{self.port}"

    @property
    def requests(self) -> list[RecordedRequest]:
        with self._lock:
            return list(self._requests)

    @property
    def request_count(self) -> int:
        with self._lock:
            return len(self._requests)

    # --- lifecycle -----------------------------------------------------------------------------

    def __enter__(self) -> Self:
        # Short poll interval: `shutdown()` waits for it (0.5 s by default).
        self._thread = threading.Thread(
            target=self._server.serve_forever,
            kwargs={"poll_interval": 0.02},
            name="fake-provider-server",
            daemon=True,
        )
        self._thread.start()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self._server.shutdown()
        self._server.server_close()
        if self._thread is not None:
            self._thread.join(timeout=5)

    # --- request handling ----------------------------------------------------------------------

    def _record(self, request: RecordedRequest) -> tuple[int, bytes, str]:
        with self._lock:
            self._requests.append(request)
            return self._status, self._payload, self._content_type

    def _handler_class(self) -> type[BaseHTTPRequestHandler]:
        server = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def _handle(self) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length) if length else b""
                try:
                    parsed: Any | None = json.loads(body) if body else None
                except ValueError:
                    parsed = None
                url = urlsplit(self.path)
                status, payload, content_type = server._record(
                    RecordedRequest(
                        method=self.command,
                        path=url.path,
                        query=url.query,
                        headers={k.lower(): v for k, v in self.headers.items()},
                        body=body,
                        json=parsed,
                    )
                )
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = _handle

            def log_message(self, format: str, *args: Any) -> None:
                """Silent: a request body may hold a key; nothing goes to stderr."""

        return Handler


# --- refused settings in a captured body (spec 003, T007) ---------------------------------------
#
# Formats recorded in T001 (tasks.md, Journal, point 4):
# - Anthropic `POST /v1/messages`: `temperature`, `thinking` (`{"type": "adaptive"}`), `tool_choice`
#   at the root;
# - Gemini `…:streamGenerateContent`: `generationConfig` (`temperature`, `thinkingConfig` with
#   `thinking_level` in snake_case, or `thinkingBudget` / `thinking_budget`) and `toolConfig`;
# - OpenAI `POST /chat/completions`: `temperature`, `reasoning_effort`, `tool_choice` at the root;
# - Ollama `POST /api/chat`: `options` (`temperature`, `num_ctx`, `num_predict`), `think`.


def _get(body: Any, *path: str) -> Any:
    for key in path:
        if not isinstance(body, dict):
            return None
        body = body.get(key)
    return body


def _gemini_thinking_budget(body: Any) -> Any:
    config = _get(body, "generationConfig", "thinkingConfig") or {}
    for key in ("thinkingBudget", "thinking_budget"):
        if isinstance(config, dict) and key in config:
            return config[key]
    return None


_DETECTORS: dict[tuple[str, str], Any] = {
    ("anthropic", "temperature"): lambda b: _get(b, "temperature") is not None,
    ("anthropic", "thinking_budget"): lambda b: (
        _get(b, "thinking", "budget_tokens") is not None or _get(b, "thinking", "type") == "enabled"
    ),
    ("anthropic", "thinking_disabled"): lambda b: _get(b, "thinking", "type") == "disabled",
    ("anthropic", "forced_tool_choice"): lambda b: (
        _get(b, "tool_choice", "type") in {"any", "tool"}
    ),
    ("google_genai", "temperature"): lambda b: (
        _get(b, "generationConfig", "temperature") is not None
    ),
    ("google_genai", "thinking_budget"): lambda b: _gemini_thinking_budget(b) not in (None, 0),
    ("google_genai", "thinking_disabled"): lambda b: _gemini_thinking_budget(b) == 0,
    ("google_genai", "forced_tool_choice"): lambda b: (
        str(_get(b, "toolConfig", "functionCallingConfig", "mode") or "").upper() == "ANY"
    ),
    ("openai", "temperature"): lambda b: _get(b, "temperature") is not None,
    ("openai", "thinking_disabled"): lambda b: _get(b, "reasoning_effort") == "none",
    ("openai", "forced_tool_choice"): lambda b: (
        _get(b, "tool_choice") == "required" or isinstance(_get(b, "tool_choice"), dict)
    ),
    ("ollama", "temperature"): lambda b: _get(b, "options", "temperature") is not None,
}


def supported_settings(provider: str) -> list[str]:
    """The generation settings `refused_setting_present` can read for `provider`."""
    return [setting for p, setting in _DETECTORS if p == provider]


def refused_setting_present(provider: str, setting: str, body: Any) -> bool:
    """Whether the JSON `body` of a request to `provider` carries `setting` (a `GenerationSetting`
    of the catalog). A pair the detector cannot read raises `ValueError`: a new refused setting
    must be taught here, never pass unchecked."""
    detector = _DETECTORS.get((provider, setting))
    if detector is None:
        raise ValueError(f"no detector for {setting!r} in a {provider!r} request body")
    return bool(detector(body))
