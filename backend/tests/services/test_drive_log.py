"""Technical log of the Drive connector, `forge.drive` (spec 006, T004; plan « Journaux »; FR-58,
AC-59).

`app.drive.log.log_event` has a closed signature, like `forge.ingestion`: an event from a closed
list, then identifiers (UUID), closed categories (`Literal`), counters and durations (`int`). No
parameter takes free text: neither a name, a path, an email, a URL nor the body of a Google
answer can reach the log.
"""

import inspect
import logging
import types
import uuid
from collections.abc import Callable
from typing import Any, Literal, Union, get_args, get_origin, get_type_hints

import pytest

from app.core.security_log import REDACTED_LOGGERS
from app.drive import log as drive_log
from app.drive.log import DriveErrorCategory, DriveLogEvent, log_event

# Plan « Journaux », copied: the closed categories of a Google error.
ERROR_CATEGORIES = {
    "quota",
    "unavailable",
    "timeout",
    "network",
    "denied",
    "not_found",
    "invalid_grant",
    "unexpected",
}
# Names a free-text field would have: none of them is a parameter.
FORBIDDEN_NAMES = {
    "name",
    "file_name",
    "folder_name",
    "path",
    "url",
    "email",
    "body",
    "message",
    "text",
    "detail",
    "token",
    "code",
    "error",
    "error_class",
}


def _optional_inner(annotation: Any) -> Any:
    """`X | None` -> `X`; anything else is returned unchanged."""
    if get_origin(annotation) in (Union, types.UnionType):
        args = [arg for arg in get_args(annotation) if arg is not type(None)]
        if len(args) == 1:
            return args[0]
    return annotation


def free_text_parameters(function: Callable[..., Any]) -> list[str]:
    """The parameters of `function` (beyond `event` and `level`) whose type is not an identifier
    (`UUID`), a counter or a duration (`int`), or a closed list (`Literal` of strings)."""
    hints = get_type_hints(function)
    offending = []
    for name in inspect.signature(function).parameters:
        if name in {"event", "level"}:
            continue
        inner = _optional_inner(hints[name])
        closed = get_origin(inner) is Literal and all(isinstance(v, str) for v in get_args(inner))
        if not (inner in (uuid.UUID, int) or closed):
            offending.append(name)
    return offending


def test_drive_log_has_a_closed_signature(caplog: pytest.LogCaptureFixture) -> None:
    """FR-58: closed fields only, keyword-only, and the closed list of error categories."""
    parameters = inspect.signature(log_event).parameters
    assert next(iter(parameters)) == "event"
    assert all(
        p.kind is inspect.Parameter.KEYWORD_ONLY for n, p in parameters.items() if n != "event"
    )
    assert free_text_parameters(log_event) == []
    assert not set(parameters) & FORBIDDEN_NAMES
    assert set(get_args(DriveErrorCategory)) == ERROR_CATEGORIES
    assert get_origin(DriveLogEvent) is Literal

    org, mount, document = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    with caplog.at_level(logging.INFO, logger="forge.drive"):
        log_event(
            "google_error",
            level=logging.WARNING,
            organization_id=org,
            mount_id=mount,
            document_id=document,
            operation="files.get",
            category="quota",
            http_status=429,
            duration_ms=12,
        )
    [record] = [r for r in caplog.records if r.name == "forge.drive"]
    assert record.levelno == logging.WARNING
    assert record.getMessage() == (
        f"google_error organization_id={org} mount_id={mount} document_id={document} "
        "operation=files.get category=quota http_status=429 duration_ms=12"
    )


def test_free_text_parameter_is_detected() -> None:
    """The guard seen red on a synthetic case (`backend/CLAUDE.md`, « garde vue rouge »): a
    parameter that takes a `str` (a name, a path, a URL) is reported; an identifier, a counter
    and a closed list are not."""

    def leaky(
        event: str,
        *,
        level: int = logging.INFO,
        organization_id: uuid.UUID | None = None,
        pages: int | None = None,
        category: Literal["quota", "network"] | None = None,
        name: str | None = None,
        detail: Any = None,
    ) -> None: ...

    assert free_text_parameters(leaky) == ["name", "detail"]


def test_drive_logger_is_redacted() -> None:
    """`forge.drive` carries the secret redaction filter (every `SecretStr` of `Settings`, the
    encryption key of the Drive tokens among them), like `forge.agents` and `forge.security`."""
    assert "forge.drive" in REDACTED_LOGGERS
    assert drive_log.logger.name == "forge.drive"
