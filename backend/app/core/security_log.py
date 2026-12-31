"""Platform security log (plan, « Journalisation »; FR-39, FR-41).

Events that belong to no organization (sign-in, sign-out, rejected sessions, access attempts to
an organization one is not a member of) go to the `forge.security` logger: the console locally,
Cloud Logging in the target (ADR-0002 D14).

`security_event` has a closed signature (name, user id, organization id, reason), and names and
reasons come from closed lists: a token, a cookie, a code or an email cannot be passed by mistake.

`RedactQueryFilter` hides the query string of `/api/auth/*` and `/api/drive/*` in uvicorn's access
log (the callback URLs carry Google's `code` and the `state`). `create_app` installs it.

`SecretRedactionFilter` (spec 003, FR-27, defence in depth) replaces every configured secret of
`Settings` (the providers' keys, Google's client secret, the encryption key of the Drive tokens)
by `[redacted]` in the records of `forge.agents`, `forge.security` and `forge.drive` (spec 006):
message, arguments and exception text. The code never logs a
key in the first place; this filter is the net under that rule. `create_app` installs it.
"""

import logging
import re
from collections.abc import Iterable
from typing import Any, Final, Literal, Self, get_args
from uuid import UUID

from pydantic import SecretStr

from app.core.config import Settings

logger = logging.getLogger("forge.security")

SecurityEventName = Literal[
    "login_succeeded",
    "login_failed",
    "logout",
    "session_rejected",
    "organization_access_denied",
    # Spec 004 (R19): a base that does not exist, of another organization, or that a Member of the
    # organization is not a member of (all answered 404); an Owner or Admin who is not a member is
    # refused in the organization's audit log instead (FR-13).
    "knowledge_base_access_denied",
    # Spec 009: an agent that does not exist, of another organization, or not shared with the user
    # (all answered 404).
    "configured_agent_access_denied",
    # Spec 020: the same for a workflow.
    "workflow_access_denied",
    # Spec 006 (FR-56, plan « Journaux »): the Drive connection, a datum of the person, belongs to
    # no organization. Never a token, an authorization code nor a `state` (closed fields).
    "drive_connected",
    "drive_disconnected",
    "drive_reconnect_required",
    "drive_revocation_failed",
    "drive_wrong_account",
    "drive_connect_denied",
    "mail_connect_denied",
    "calendar_connect_denied",
    "mail_send_connect_denied",
    "drive_callback_rejected",
    # Spec 056 (ADR-0044): the connection of a person to a tool server. Never the server.
    "tool_connected",
    "tool_disconnected",
    "tool_callback_rejected",
    "tool_revocation_failed",
    # Spec 042 (ADR-0027): the links of the browser copilot. Never a name, a code nor a token.
    "copilot_link_created",
    "copilot_link_claimed",
    "copilot_link_revoked",
    "copilot_claim_rejected",
    "copilot_link_rejected",
    "copilot_link_denied",
    # Spec 031 (FR-13): an operator typed a code that leads nowhere. Never the code.
    "support_code_unknown",
]
LoginFailureReason = Literal[
    "email_not_verified",
    "state_mismatch",
    "missing_login_cookie",
    "replayed",
    "invalid_id_token",
    "provider_error",
    "cancelled",
]
SessionRejectionReason = Literal["unknown", "revoked", "idle_expired", "absolute_expired"]
# Spec 006: the results of `/drive/callback` that refuse a connection (`wrong_account` has its own
# event, `drive_wrong_account`).
DriveCallbackRejectionReason = Literal["denied", "partial", "blocked", "expired", "error"]
LinkRejectionReason = Literal["unknown", "revoked", "idle_expired"]
ToolCallbackRejectionReason = Literal["denied", "expired", "error"]
SecurityReason = (
    LoginFailureReason
    | SessionRejectionReason
    | DriveCallbackRejectionReason
    | LinkRejectionReason
    | ToolCallbackRejectionReason
)

# Reasons allowed per event; an event absent from this table takes no reason.
_REASONS: Final[dict[str, frozenset[str]]] = {
    "login_failed": frozenset(get_args(LoginFailureReason)),
    "session_rejected": frozenset(get_args(SessionRejectionReason)),
    "drive_callback_rejected": frozenset(get_args(DriveCallbackRejectionReason)),
    "copilot_link_rejected": frozenset(get_args(LinkRejectionReason)),
    "tool_callback_rejected": frozenset(get_args(ToolCallbackRejectionReason)),
}
_NAMES: Final = frozenset(get_args(SecurityEventName))
_WARNINGS: Final = frozenset(
    {
        "login_failed",
        "session_rejected",
        "organization_access_denied",
        "knowledge_base_access_denied",
        "configured_agent_access_denied",
        "workflow_access_denied",
        "drive_revocation_failed",
        "drive_wrong_account",
        "drive_connect_denied",
        "mail_connect_denied",
        "calendar_connect_denied",
        "mail_send_connect_denied",
        "drive_callback_rejected",
        "tool_callback_rejected",
        "tool_revocation_failed",
        "copilot_claim_rejected",
        "copilot_link_rejected",
        "copilot_link_denied",
        "support_code_unknown",
    }
)


def security_event(
    name: SecurityEventName,
    *,
    user_id: UUID | None = None,
    organization_id: UUID | None = None,
    reason: SecurityReason | None = None,
) -> None:
    """Log a platform security event. Only Forge identifiers, never an email (minimization)."""
    if name not in _NAMES:
        raise ValueError(f"unknown security event {name!r}")
    allowed = _REASONS.get(name)
    if allowed is None and reason is not None:
        raise ValueError(f"security event {name!r} takes no reason")
    if allowed is not None and reason not in allowed:
        raise ValueError(f"invalid reason {reason!r} for security event {name!r}")
    fields = {
        "name": name,
        "user_id": str(user_id) if user_id else None,
        "organization_id": str(organization_id) if organization_id else None,
        "reason": reason,
    }
    logger.log(
        logging.WARNING if name in _WARNINGS else logging.INFO,
        "security_event %s",
        " ".join(f"{key}={value}" for key, value in fields.items() if value is not None),
        extra={"security_event": fields},
    )


_AUTH_QUERY = re.compile(r"^(/api/(?:auth|drive|tool-servers)/[^?\s]*)\?\S*$")


class RedactQueryFilter(logging.Filter):
    """Replace the query string of the paths of `auth`, `drive` and `tool-servers` in access-log
    records by `?[redacted]`: Google's `code` and the `state` of both callbacks, the folder
    identifiers of the Drive picker (spec 006), the words searched in the MCP registry
    (spec 054)."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple):
            record.args = tuple(
                _AUTH_QUERY.sub(r"\1?[redacted]", arg) if isinstance(arg, str) else arg
                for arg in record.args
            )
        return True


REDACTED: Final = "[redacted]"
# The loggers of the application that may carry a provider's text (`forge.agents`), a security
# event (`forge.security`) or a Google error of the Drive connector (`forge.drive`, spec 006).
REDACTED_LOGGERS: Final = ("forge.agents", "forge.security", "forge.drive", "forge.rerank")


# The HTTP clients: at INFO, `httpx` writes the full address of each request (spec 006: with the
# identifiers of Drive files and folders), and `httpcore` its steps at DEBUG.
# `httpx2` and `httpcore2` are the ones of the `anthropic` library.
HTTP_CLIENT_LOGGERS: Final = ("httpx", "httpcore", "httpx2", "httpcore2")


def hide_request_addresses() -> None:
    """Keep only the warnings of the HTTP clients, whatever the level of the other logs (spec 006,
    FR-58). Called by the API and by the worker when they start."""
    for name in HTTP_CLIENT_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)


# At DEBUG, `sse_starlette` writes every chunk it sends, the text of the answers, and the libraries
# of the providers every request, with the question and the passages (spec 009, FR-22).
CONTENT_LOGGERS: Final = ("sse_starlette", "anthropic", "openai", "google_genai")


def hide_contents() -> None:
    """Keep the contents that libraries write at DEBUG out of the logs, whatever the level of the
    other logs, `ANTHROPIC_LOG` and `OPENAI_LOG` included. Called by the API when it starts."""
    for name in CONTENT_LOGGERS:
        logging.getLogger(name).setLevel(logging.INFO)


class HiddenText(Exception):
    """Stands in a log for an exception whose text may quote a content: its class name only."""


def without_texts(exc: BaseException, *, depth: int = 10) -> HiddenText:
    """`exc` as a log may show it (spec 009, FR-22): the class names and the traces of the exception
    and of its causes, at most `depth`, without their texts, which may quote a question, an answer
    or a passage."""
    shown = HiddenText(type(exc).__name__)
    shown.__traceback__ = exc.__traceback__
    cause = exc.__cause__ or (None if exc.__suppress_context__ else exc.__context__)
    if cause is not None and depth > 1:
        shown.__cause__ = without_texts(cause, depth=depth - 1)
    return shown


class SecretRedactionFilter(logging.Filter):
    """Replace each of `secrets` by `[redacted]` in a record: its message, its arguments (an
    argument that is not a string, e.g. an exception, is replaced by its redacted text when that
    text holds a secret) and the text of its exception (`exc_text`, which the formatters use
    instead of formatting `exc_info` again). An empty secret is ignored."""

    def __init__(self, secrets: Iterable[str] = ()) -> None:
        super().__init__()
        self.secrets: frozenset[str] = frozenset()
        self.add(secrets)

    @classmethod
    def from_settings(cls, settings: Settings) -> Self:
        """A filter for every `SecretStr` value of `settings` (whatever its name)."""
        return cls(_secret_values(settings))

    def add(self, secrets: Iterable[str]) -> None:
        self.secrets |= {secret for secret in secrets if secret.strip()}
        # Longest first: a secret that contains another one is masked whole.
        self._ordered = sorted(self.secrets, key=len, reverse=True)

    def _holds_secret(self, text: str) -> bool:
        return any(secret in text for secret in self._ordered)

    def redact(self, text: str) -> str:
        for secret in self._ordered:
            text = text.replace(secret, REDACTED)
        return text

    def _value(self, value: Any) -> Any:
        if isinstance(value, str):
            return self.redact(value)
        text = str(value)
        return self.redact(text) if self._holds_secret(text) else value

    def filter(self, record: logging.LogRecord) -> bool:
        if not self.secrets:
            return True
        record.msg = self._value(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(self._value(arg) for arg in record.args)
        elif isinstance(record.args, dict):
            record.args = {key: self._value(value) for key, value in record.args.items()}
        if record.exc_info and record.exc_info[1] is not None:
            text = record.exc_text or logging.Formatter().formatException(record.exc_info)
            if self._holds_secret(text):
                record.exc_text = self.redact(text)
        if record.stack_info and self._holds_secret(record.stack_info):
            record.stack_info = self.redact(record.stack_info)
        return True


def _secret_values(settings: Settings) -> list[str]:
    values = (getattr(settings, name) for name in type(settings).model_fields)
    return [value.get_secret_value() for value in values if isinstance(value, SecretStr)]


def install_secret_redaction(settings: Settings) -> None:
    """Install the filter on the `REDACTED_LOGGERS`. Idempotent: a second start adds
    its secrets to the filter already there instead of stacking another one."""
    secrets = _secret_values(settings)
    for name in REDACTED_LOGGERS:
        logger_ = logging.getLogger(name)
        installed = [f for f in logger_.filters if isinstance(f, SecretRedactionFilter)]
        if installed:
            installed[0].add(secrets)
        else:
            logger_.addFilter(SecretRedactionFilter(secrets))
