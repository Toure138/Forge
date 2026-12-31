"""Platform security log (`forge.security`) and access-log redaction (FR-39, FR-41, AC-51)."""

import inspect
import logging
import sys
import uuid
from dataclasses import replace
from typing import get_args

import anthropic
import pytest
from anthropic._models import FinalRequestOptions
from fastapi.testclient import TestClient

from app.core import security_log
from app.core.security_log import (
    LoginFailureReason,
    RedactQueryFilter,
    SecretRedactionFilter,
    SecurityEventName,
    SessionRejectionReason,
    security_event,
)
from app.main import create_app
from tests.conftest import (
    TEST_BASE_URL,
    client_for,
    create_test_app,
    login,
    settings_for_tests,
    start_login,
)
from tests.fakes.catalog import TEST_KEYS
from tests.fakes.clock import FakeClock
from tests.fakes.google import CLIENT_SECRET, GMAIL_ACCOUNT, FakeGoogle
from tests.fakes.models import fake_models


def test_security_event_has_closed_field_list(caplog: pytest.LogCaptureFixture) -> None:
    """Only `name`, `user_id`, `organization_id` and `reason` can be logged: a closed signature,
    so that no token can be passed by mistake. Names and reasons come from the plan's lists."""
    parameters = inspect.signature(security_event).parameters
    assert list(parameters) == ["name", "user_id", "organization_id", "reason"]
    assert all(
        p.kind is inspect.Parameter.KEYWORD_ONLY for n, p in parameters.items() if n != "name"
    )

    assert set(get_args(SecurityEventName)) == {
        "login_succeeded",
        "login_failed",
        "logout",
        "session_rejected",
        "organization_access_denied",
        "knowledge_base_access_denied",  # spec 004 (R19)
        "configured_agent_access_denied",  # spec 009
        "workflow_access_denied",  # spec 020
        *DRIVE_SECURITY_EVENTS,  # spec 006 (FR-56)
        # spec 042 (ADR-0027): never the name of a browser, a code nor a token
        "copilot_link_created",
        "copilot_link_claimed",
        "copilot_link_revoked",
        "copilot_claim_rejected",
        "copilot_link_rejected",
        "copilot_link_denied",
        "support_code_unknown",  # spec 031: never the code
        "calendar_connect_denied",  # spec 029
        "mail_send_connect_denied",  # spec 041
        "tool_connected",  # spec 056, and the three below
        "tool_disconnected",
        "tool_callback_rejected",
        "tool_revocation_failed",
    }
    assert set(get_args(LoginFailureReason)) == {
        "email_not_verified",
        "state_mismatch",
        "missing_login_cookie",
        "replayed",
        "invalid_id_token",
        "provider_error",
        "cancelled",
    }
    assert set(get_args(SessionRejectionReason)) == {
        "unknown",
        "revoked",
        "idle_expired",
        "absolute_expired",
    }
    assert set(get_args(security_log.LinkRejectionReason)) == {"unknown", "revoked", "idle_expired"}

    user_id, org_id = uuid.uuid4(), uuid.uuid4()
    with caplog.at_level(logging.INFO, logger="forge.security"):
        security_event("login_failed", reason="state_mismatch")
        security_event("organization_access_denied", user_id=user_id, organization_id=org_id)
    first, second = (r for r in caplog.records if r.name == "forge.security")
    assert first.security_event == {  # type: ignore[attr-defined]
        "name": "login_failed",
        "user_id": None,
        "organization_id": None,
        "reason": "state_mismatch",
    }
    assert second.security_event == {  # type: ignore[attr-defined]
        "name": "organization_access_denied",
        "user_id": str(user_id),
        "organization_id": str(org_id),
        "reason": None,
    }
    assert "login_failed" in first.getMessage() and "state_mismatch" in first.getMessage()
    assert str(org_id) in second.getMessage()


@pytest.mark.parametrize(
    ("name", "reason"),
    [
        ("token_leaked", None),  # unknown event
        ("login_failed", "because"),  # unknown reason
        ("login_failed", None),  # a failure always says why
        ("session_rejected", "state_mismatch"),  # reason of another event
        ("logout", "unknown"),  # this event has no reason
    ],
)
def test_security_event_refuses_values_outside_closed_lists(name: str, reason: str | None) -> None:
    with pytest.raises(ValueError):
        security_event(name, reason=reason)  # type: ignore[arg-type]


# --- spec 006 (T004, FR-56, AC-59): Drive events of the platform log ---

# Plan « Journaux », copied: the platform log of the Drive connection.
DRIVE_SECURITY_EVENTS = (
    "drive_connected",
    "drive_disconnected",
    "drive_reconnect_required",
    "drive_revocation_failed",
    "drive_wrong_account",
    "drive_connect_denied",
    "mail_connect_denied",
    "drive_callback_rejected",
)
# The closed reasons of `drive_callback_rejected`: the results of `/drive/callback` that refuse
# (plan « Routes nouvelles »), `wrong_account` excepted, which has its own event.
DRIVE_CALLBACK_REJECTIONS = {"denied", "partial", "blocked", "expired", "error"}
# A recognizable token, code and state: none of them can reach a security record.
CANARIES = {
    "token": "canary-drive-refresh-token-0123456789",
    "code": "canary-drive-authorization-code-0123",
    "state": "canary-drive-state-0123456789abcdef",
}


@pytest.mark.parametrize("name", DRIVE_SECURITY_EVENTS)
def test_drive_security_events_have_closed_fields(
    name: str, caplog: pytest.LogCaptureFixture
) -> None:
    """FR-56, AC-59: each Drive event of `forge.security` takes the closed fields of
    `security_event` only (no `token`, `code` nor `state` parameter: passing one is refused), a
    reason from a closed list for `drive_callback_rejected` only, and its record carries exactly
    `name`, `user_id`, `organization_id` and `reason`."""
    assert name in get_args(SecurityEventName)
    parameters = set(inspect.signature(security_event).parameters)
    assert parameters == {"name", "user_id", "organization_id", "reason"}
    assert not parameters & set(CANARIES)

    user_id = uuid.uuid4()
    for field, value in CANARIES.items():
        with pytest.raises(TypeError):
            security_event(name, user_id=user_id, **{field: value})  # type: ignore[arg-type, call-arg]

    takes_reason = name == "drive_callback_rejected"
    assert set(get_args(security_log.DriveCallbackRejectionReason)) == DRIVE_CALLBACK_REJECTIONS
    with pytest.raises(ValueError):
        security_event(name, user_id=user_id, reason="because")  # type: ignore[arg-type]
    if takes_reason:
        with pytest.raises(ValueError):
            security_event(name, user_id=user_id)  # a rejection always says why
    else:
        with pytest.raises(ValueError):
            security_event(name, user_id=user_id, reason="denied")  # type: ignore[arg-type]

    reason = "expired" if takes_reason else None
    with caplog.at_level(logging.INFO, logger="forge.security"):
        security_event(name, user_id=user_id, reason=reason)  # type: ignore[arg-type]
    [record] = [r for r in caplog.records if r.name == "forge.security"]
    assert record.security_event == {  # type: ignore[attr-defined]
        "name": name,
        "user_id": str(user_id),
        "organization_id": None,
        "reason": reason,
    }
    text = f"{record.getMessage()} {record.__dict__!r}"
    assert [value for value in CANARIES.values() if value in text] == []
    warnings = {
        "drive_connect_denied",
        "mail_connect_denied",
        "drive_wrong_account",
        "drive_callback_rejected",
        "drive_revocation_failed",
    }
    assert record.levelno == (logging.WARNING if name in warnings else logging.INFO)


def access_record(path: str) -> logging.LogRecord:
    """A record as uvicorn's access logger emits it."""
    return logging.LogRecord(
        "uvicorn.access",
        logging.INFO,
        __file__,
        0,
        '%s - "%s %s HTTP/%s" %d',
        ("127.0.0.1:50000", "GET", path, "1.1", 303),
        None,
    )


def test_redact_filter_masks_auth_query_strings() -> None:
    record = access_record("/api/auth/callback?code=4%2F0Secret-code&state=the-state-value")
    assert RedactQueryFilter().filter(record) is True  # the line is kept, only redacted
    message = record.getMessage()
    assert "/api/auth/callback?[redacted]" in message
    assert "Secret-code" not in message and "the-state-value" not in message

    for path in ("/api/agents?x=1", "/api/health", "/api/auth/session", "/api/authx?code=1"):
        untouched = access_record(path)
        RedactQueryFilter().filter(untouched)
        assert f"GET {path} HTTP" in untouched.getMessage()


def test_redact_filter_masks_drive_query_strings() -> None:
    """Spec 006 (FR-5, FR-58): Google's answer to the Drive authorization carries a code and the
    `state`, and the folder picker a Drive identifier."""
    for path, query in (
        ("/api/drive/callback", "code=4%2F0Secret-code&state=the-state-value"),
        ("/api/drive/folders", "location=folder&id=1Secret-folder-id"),
        ("/api/drive/files", "location=search&name=Secret-salaires"),
    ):
        record = access_record(f"{path}?{query}")
        assert RedactQueryFilter().filter(record) is True
        message = record.getMessage()
        assert f"{path}?[redacted]" in message
        assert "ecret-" not in message and "the-state-value" not in message
    untouched = access_record("/api/drivex?code=1")
    RedactQueryFilter().filter(untouched)
    assert "GET /api/drivex?code=1 HTTP" in untouched.getMessage()


def test_security_logger_name() -> None:
    assert security_log.logger.name == "forge.security"


# --- T024: end to end ---


def _is_test_client_record(record: logging.LogRecord) -> bool:
    """`TestClient` logs its own requests (the browser side, logger `httpx` or `httpx2`), not the
    server; the application's calls to Google stay checked."""
    return record.name.startswith("httpx") and "https://testserver/" in record.getMessage()


def test_login_logout_events_logged_without_secrets(
    client: TestClient, fake_google: FakeGoogle, caplog: pytest.LogCaptureFixture
) -> None:
    """AC-51 (FR-39, FR-41): a successful sign-in, a refused one and a sign-out are logged, and no
    record of any logger carries a token, a cookie, the CSRF token, the code, the state or the
    PKCE verifier."""
    caplog.set_level(logging.INFO)  # every logger, at the level a server would run with
    secrets: list[str] = []

    # Successful sign-in.
    response, params = start_login(client)
    secrets += [client.cookies["forge_login"], params["state"], params["nonce"]]
    code = fake_google.authorize(response.headers["location"], GMAIL_ACCOUNT)
    callback = client.get(
        "/api/auth/callback",
        params={"code": code, "state": params["state"]},
        follow_redirects=False,
    )
    assert callback.headers["location"] == f"{TEST_BASE_URL}/"
    session_token = client.cookies["forge_session"]
    csrf_token = client.get("/api/auth/session").json()["csrf_token"]
    secrets += [session_token, csrf_token]

    # Sign-out.
    assert client.post("/api/auth/logout", headers={"X-CSRF-Token": csrf_token}).status_code == 204

    # Refused sign-in (unverified email).
    response, params = start_login(client)
    secrets += [client.cookies["forge_login"], params["state"], params["nonce"]]
    unverified = replace(GMAIL_ACCOUNT, email_verified=False)
    code = fake_google.authorize(response.headers["location"], unverified)
    refused = client.get(
        "/api/auth/callback",
        params={"code": code, "state": params["state"]},
        follow_redirects=False,
    )
    assert refused.headers["location"] == f"{TEST_BASE_URL}/?login_error=failed"

    secrets += fake_google.issued_codes + fake_google.received_code_verifiers
    secrets += fake_google.issued_id_tokens + fake_google.issued_access_tokens
    assert len(secrets) == 16 and all(len(secret) >= 16 for secret in secrets)

    events = [
        (r.security_event["name"], r.security_event["reason"])  # type: ignore[attr-defined]
        for r in caplog.records
        if r.name == "forge.security"
    ]
    assert events == [
        ("login_succeeded", None),
        ("logout", None),
        ("login_failed", "email_not_verified"),
    ]
    server_records = [r for r in caplog.records if not _is_test_client_record(r)]
    assert server_records
    for record in server_records:
        text = f"{record.getMessage()} {record.__dict__!r}"
        leaked = [secret for secret in secrets if secret in text]
        assert leaked == [], f"secret in log record {record.name}: {record.getMessage()}"
        assert GMAIL_ACCOUNT.email not in text  # minimization: Forge ids only


def test_app_installs_access_log_redaction() -> None:
    access_logger = logging.getLogger("uvicorn.access")
    for existing in [f for f in access_logger.filters if isinstance(f, RedactQueryFilter)]:
        access_logger.removeFilter(existing)

    app = create_app(fake_models(), settings=settings_for_tests())
    with client_for(app):
        installed = [f for f in access_logger.filters if isinstance(f, RedactQueryFilter)]
        assert len(installed) == 1
    with client_for(app):  # a second start does not stack filters
        installed = [f for f in access_logger.filters if isinstance(f, RedactQueryFilter)]
        assert len(installed) == 1


def test_provider_libraries_never_log_a_request(caplog: pytest.LogCaptureFixture) -> None:
    """With `ANTHROPIC_LOG=debug` or `OPENAI_LOG=debug`, the libraries of the providers write the
    whole request, question and passages included (spec 009, FR-22): the application, when it
    starts, keeps their DEBUG records out, whatever their level was."""
    caplog.set_level(logging.DEBUG)
    libraries = ("anthropic", "openai", "google_genai", "langchain_core")
    for name in (*libraries, "httpx2", "httpcore2"):
        caplog.set_level(logging.DEBUG, logger=name)  # restored at the end of the test

    with client_for(create_app(fake_models(), settings=settings_for_tests())):
        anthropic.Anthropic(api_key="test-key")._build_request(
            FinalRequestOptions(method="post", url="/v1/messages", json_data={"q": "SENTINELLE"})
        )
        for name in ("anthropic._base_client", "openai._base_client", "google_genai.models"):
            logging.getLogger(name).debug("SENTINELLE")
        for name in ("httpx2", "httpcore2.http11"):
            logging.getLogger(name).info("SENTINELLE")
        logging.getLogger("anthropic._base_client").info("Retrying")

    assert "SENTINELLE" not in caplog.text
    assert "Retrying" in caplog.text


def test_sql_parameters_are_never_logged(
    clean_db: None, clock: FakeClock, fake_google: FakeGoogle, caplog: pytest.LogCaptureFixture
) -> None:
    """With SQL logging switched on (`sqlalchemy.engine` at INFO before startup, as a server's
    logging configuration could do), statements are logged without their parameters: the state,
    nonce, verifier and CSRF token written to the database never reach the log."""
    caplog.set_level(logging.INFO, logger="sqlalchemy.engine")
    with client_for(create_test_app(clock, fake_google)) as client:
        login(client, fake_google)
        csrf_token = client.get("/api/auth/session").json()["csrf_token"]
    sql_records = [r for r in caplog.records if r.name.startswith("sqlalchemy.engine")]
    assert any("INSERT INTO sessions" in r.getMessage() for r in sql_records)
    secrets = [csrf_token, *fake_google.received_code_verifiers]
    for record in sql_records:
        text = f"{record.getMessage()} {record.__dict__!r}"
        assert [s for s in secrets if s in text] == [], record.getMessage()


# --- spec 003, FR-27: the providers' keys never reach a log record (defence in depth) ---


def test_secret_redaction_filter_masks_configured_keys() -> None:
    """A configured key (any `SecretStr` of `Settings`) is replaced by `[redacted]` in the
    message, the arguments and the text of the exception of a record; nothing else changes."""
    settings = settings_for_tests()
    redaction = SecretRedactionFilter.from_settings(settings)
    google, openai = TEST_KEYS["google_api_key"], TEST_KEYS["openai_api_key"]
    try:
        raise RuntimeError(f"401 from upstream: invalid key {google}")
    except RuntimeError:
        exc_info = sys.exc_info()
    record = logging.LogRecord(
        "forge.agents",
        logging.ERROR,
        __file__,
        1,
        f"model_error key={openai} detail=%s cause=%s agent=%s",
        (f"sent {google}", ValueError(f"bad {openai}"), "assistant"),
        exc_info,
    )

    assert redaction.filter(record) is True
    formatted = logging.Formatter().format(record)

    for key in (*TEST_KEYS.values(), CLIENT_SECRET):
        assert key not in formatted
        assert key not in record.getMessage()
    assert formatted.count("[redacted]") == 4  # message, two arguments, exception text
    assert "agent=assistant" in formatted and "401 from upstream: invalid key" in formatted
    unrelated = logging.LogRecord("forge.agents", logging.INFO, __file__, 1, "ok %s", ("x",), None)
    assert redaction.filter(unrelated) is True
    assert unrelated.getMessage() == "ok x"


def test_redaction_filter_ignores_unset_keys() -> None:
    """An unset or empty key redacts nothing (it would otherwise match every string)."""
    settings = settings_for_tests(google_api_key=None, openai_api_key="  ")
    redaction = SecretRedactionFilter.from_settings(settings)
    record = logging.LogRecord("forge.agents", logging.INFO, __file__, 1, "plain text", (), None)

    redaction.filter(record)

    assert record.getMessage() == "plain text"
    assert TEST_KEYS["anthropic_api_key"] in redaction.secrets
    assert "" not in redaction.secrets and "  " not in redaction.secrets


def test_app_installs_secret_redaction() -> None:
    """After the lifespan, `forge.agents` and `forge.security` carry the filter, once (a second
    start does not stack filters)."""
    loggers = [logging.getLogger(name) for name in ("forge.agents", "forge.security")]
    for logger in loggers:
        for existing in [f for f in logger.filters if isinstance(f, SecretRedactionFilter)]:
            logger.removeFilter(existing)

    app = create_app(fake_models(), settings=settings_for_tests())
    for _ in range(2):
        with client_for(app):
            for logger in loggers:
                installed = [f for f in logger.filters if isinstance(f, SecretRedactionFilter)]
                assert len(installed) == 1, logger.name
                assert TEST_KEYS["google_api_key"] in installed[0].secrets
