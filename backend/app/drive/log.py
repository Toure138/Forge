"""Technical log of the Drive connector, `forge.drive` (spec 006, plan « Journaux », FR-58).

`log_event` has a closed signature, like `forge.ingestion`: an event of `DriveLogEvent`, then
Forge identifiers, closed categories, an HTTP status, counters and a duration. No parameter takes
free text: a file or folder name, a path, an email taken from the shares, a token, a full URL (it
carries a file id and sometimes `q=`) or the body of a Google answer cannot reach the log
(`tests/services/test_drive_log.py`). `forge.drive` also carries the secret redaction filter
(`app.core.security_log.REDACTED_LOGGERS`).
"""

import logging
from typing import Literal
from uuid import UUID

from app.core.config import DriveConfigurationIssue, Settings

logger = logging.getLogger("forge.drive")

DriveLogEvent = Literal[
    # A call to Google that did not give a usable answer (category and HTTP status).
    "google_error",
    # Drive is not available on this installation (configuration, FR-6).
    "drive_unavailable",
    # Live access checks of one question (counters and duration, FR-57).
    "access_checks",
    # Synchronization of a mount (worker).
    "sync_started",
    "sync_completed",
    "sync_delayed",
    "mount_suspended",
    "mount_resumed",
    "mount_purged",
    # The refresh token of a connection was refused by Google, or could not be decrypted.
    "connection_unusable",
    # The mounts of a person could not follow the end or the renewal of their connection (API):
    # the worker finds it out at the next synchronization.
    "mounts_not_updated",
    # The transport refused a host outside Google's list, or a redirect outside it.
    "host_refused",
]

# Plan « Journaux »: the closed categories of a Google error.
DriveErrorCategory = Literal[
    "quota",
    "unavailable",
    "timeout",
    "network",
    "denied",
    "not_found",
    "invalid_grant",
    "unexpected",
]

# The Google operation of a record (the API's names, never a URL).
DriveOperation = Literal[
    "files.get",
    "files.list",
    "files.export",
    "files.media",
    "changes.getStartPageToken",
    "changes.list",
    "drives.list",
    "permissions.list",
    "oauth.token",
    "oauth.revoke",
    # Spec 022: the creations of the sending of a result, and nothing else.
    "files.create",
    "spreadsheets.create",
    "messages.send",  # spec 041: one email
]


def log_event(
    event: DriveLogEvent,
    *,
    level: int = logging.INFO,
    organization_id: UUID | None = None,
    user_id: UUID | None = None,
    mount_id: UUID | None = None,
    item_id: UUID | None = None,
    document_id: UUID | None = None,
    operation: DriveOperation | None = None,
    category: DriveErrorCategory | None = None,
    configuration: DriveConfigurationIssue | None = None,
    http_status: int | None = None,
    pages: int | None = None,
    items: int | None = None,
    checks: int | None = None,
    attempt: int | None = None,
    duration_ms: int | None = None,
) -> None:
    """One `forge.drive` record: the event, then the given fields, `name=value`, in a fixed order.
    The fields are closed by this signature: no free text can reach the log."""
    fields = (
        ("organization_id", organization_id),
        ("user_id", user_id),
        ("mount_id", mount_id),
        ("item_id", item_id),
        ("document_id", document_id),
        ("operation", operation),
        ("category", category),
        ("configuration", configuration),
        ("http_status", http_status),
        ("pages", pages),
        ("items", items),
        ("checks", checks),
        ("attempt", attempt),
        ("duration_ms", duration_ms),
    )
    given = [(name, value) for name, value in fields if value is not None]
    message = " ".join([event, *(f"{name}=%s" for name, _ in given)])
    logger.log(level, message, *(value for _, value in given))


def warn_if_drive_unavailable(settings: Settings) -> None:
    """At startup (FR-6, AC-73): when the operator set a Drive value but Drive is not available
    (key missing or invalid, client or redirect URI missing), one warning names the closed issue,
    never a value; the startup goes on and Drive answers « not available ». Nothing is logged when
    Drive is simply not configured."""
    issue = settings.drive_configuration_issue()
    if issue is not None and settings.drive_is_configured():
        log_event("drive_unavailable", level=logging.WARNING, configuration=issue)
