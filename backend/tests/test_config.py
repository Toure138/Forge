"""Settings added by spec 001 (T007): cookies, durations, Google sign-in, database URL; and by
spec 003 (T002): provider keys (`SecretStr`), local model URL, base URL overrides.

Every `Settings` here is built with `_env_file=None`: the developer's `.env` must not change the
outcome. Environment variables that would interfere are removed with `monkeypatch`.
"""

import logging
import re
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from pydantic import SecretStr, ValidationError

from app.core.config import Settings
from app.core.security_log import SecretRedactionFilter
from app.main import create_app
from tests.conftest import client_for, settings_for_tests
from tests.fakes.models import fake_models

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_embedding_input_policy_defaults_to_historical_input(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("EMBEDDING_INPUT_POLICY", raising=False)
    assert Settings(_env_file=None).embedding_input_policy == "raw-v1"
    monkeypatch.setenv("EMBEDDING_INPUT_POLICY", "context-v1")
    assert Settings(_env_file=None).embedding_input_policy == "context-v1"
    monkeypatch.setenv("EMBEDDING_INPUT_POLICY", "future")
    with pytest.raises(ValidationError, match="embedding_input_policy"):
        Settings(_env_file=None)


DURATION_VARS = (
    "SESSION_IDLE_TIMEOUT_HOURS",
    "SESSION_MAX_AGE_DAYS",
    "INVITATION_TTL_DAYS",
    "LOGIN_REQUEST_TTL_MINUTES",
)


PROVIDER_KEYS = ("anthropic_api_key", "google_api_key", "openai_api_key")
PROVIDER_URLS = ("ollama_base_url", "anthropic_base_url", "google_base_url", "openai_base_url")
PROVIDER_SETTINGS = (*PROVIDER_KEYS, *PROVIDER_URLS)

# --- spec 004 (T004): knowledge bases ---
# FR-17, FR-18 (AC-25): the platform limits and their exact default values.
PLATFORM_LIMITS: dict[str, int] = {
    "upload_max_file_bytes": 104_857_600,  # 100 MiB
    "upload_max_files": 500,
    "read_max_pages": 1_000,
    "read_max_uncompressed_bytes": 1_073_741_824,  # 1 GiB
    "read_max_archive_entries": 10_000,
    "read_timeout_seconds": 3_600,
    "organization_storage_quota_bytes": 10_737_418_240,  # 10 GiB
}
ATTACHMENT_LIMITS: dict[str, int] = {
    "attachment_max_file_bytes": 20_971_520,
    "attachment_max_per_conversation": 10,
    "attachment_personal_quota_bytes": 1_073_741_824,
    "attachment_read_max_pages": 200,
    "attachment_read_timeout_seconds": 600,
}
STORAGE_DIRS = {
    "originals_dir": "originals",
    "staging_dir": "staging",
    "local_models_dir": "models",
}
WORKER_SETTINGS: dict[str, int] = {
    "ingestion_max_attempts": 3,
    "ingestion_lease_seconds": 120,
    "ingestion_poll_seconds": 2,
    "reader_recycle_after": 50,
    "reader_idle_seconds": 300,
}
RAG_AND_CHUNK_SETTINGS: dict[str, int] = {
    "rag_top_k": 8,
    "rag_max_knowledge_bases": 10,
    "rag_history_turns": 10,
    "search_max_results": 20,
    "chunk_max_tokens": 400,
    "chunk_overlap_tokens": 50,
}
# Spec 012 (FR-11, Q4), copied, not computed from `config.py`: the maximum of each limit of an
# analysis is also its default, and the lowest value that still lets an analysis run.
ANALYST_LIMITS: dict[str, tuple[float, float]] = {
    "analyst_max_documents": (1, 20),
    "analyst_max_characters": (1, 1_800_000),
    "analyst_max_searches": (2, 20),  # one is kept to rank the documents that are too long
    "analyst_max_minutes": (6, 30),  # five are kept to write
    "analyst_max_cost_usd": (0.01, 5),
}
# Spec 013 (FR-5, Q8): dollars per calendar month.
SPENDING_CAPS: dict[str, int] = {
    "organization_monthly_cap_usd": 100,
    "platform_monthly_cap_usd": 200,
}
EMBEDDING_SETTINGS = (
    "embedding_model",
    "embedding_model_revision",
    "embedding_service_host",
    "embedding_service_port",
    "embedding_service_key",
    "embedding_query_timeout_seconds",
)
KNOWLEDGE_BASE_SETTINGS = (
    "database_worker_url",
    *STORAGE_DIRS,
    *PLATFORM_LIMITS,
    *WORKER_SETTINGS,
    *RAG_AND_CHUNK_SETTINGS,
    *EMBEDDING_SETTINGS,
)
# A recognizable key of the right length (the plan asks for at least 32 characters).
EMBEDDING_KEY = "canary-embedding-0123456789abcdef-xyz"

# --- spec 006 (T001): Drive connector ---
# Plan « Configuration » (FR-18, FR-26, FR-30, FR-40, FR-41, FR-17; Q2, Q4, Q5, Q8 of the spec),
# copied, not computed from `config.py`.
DRIVE_DEFAULTS: dict[str, int | str] = {
    "drive_max_files_per_mount": 5_000,
    "drive_max_folder_depth": 20,
    "drive_max_mounts_per_base": 10,
    "drive_access_cache_seconds": 300,
    "drive_max_checks_per_question": 20,
    "drive_check_budget_seconds": 3,
    "drive_manual_sync_min_interval_seconds": 900,
    "drive_sync_hour": 2,
    "drive_sync_timezone": "Europe/Paris",
    "drive_sync_spread_minutes": 60,
    "drive_suspended_retention_days": 30,
    "drive_sync_lease_seconds": 120,
    "drive_request_timeout_seconds": 20,
}
DRIVE_POSITIVE_SETTINGS = tuple(
    field
    for field, value in DRIVE_DEFAULTS.items()
    if isinstance(value, int) and field != "drive_sync_hour"
)
DRIVE_SETTINGS = ("drive_token_encryption_key", "drive_oauth_redirect_uri", *DRIVE_DEFAULTS)
# Read by the live test of AC-74 only (never by `Settings`).
LIVE_DRIVE_VARIABLES = (
    "LIVE_DRIVE_ACCOUNT_A",
    "LIVE_DRIVE_ACCOUNT_B",
    "LIVE_DRIVE_FOLDER_ID",
    "LIVE_DRIVE_RELAY_PORT",
)
DRIVE_REDIRECT_URI = "http://localhost:5173/api/drive/callback"
# A recognizable invalid key: not 32 url-safe base64 bytes.
INVALID_DRIVE_KEY = "canary-not-a-fernet-key-0123456789"


@pytest.fixture(autouse=True)
def _no_settings_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in (
        *DURATION_VARS,
        "ENVIRONMENT",
        "COOKIE_SECURE",
        "DATABASE_URL",
        "GOOGLE_CLIENT_ID",
        "GOOGLE_CLIENT_SECRET",
        "OIDC_CLOCK_SKEW_SECONDS",
        *(name.upper() for name in PROVIDER_SETTINGS),
        *(name.upper() for name in KNOWLEDGE_BASE_SETTINGS),
        *(name.upper() for name in DRIVE_SETTINGS),
    ):
        monkeypatch.delenv(var, raising=False)


def test_prod_refuses_insecure_cookies() -> None:
    with pytest.raises(ValidationError, match="COOKIE_SECURE"):
        Settings(_env_file=None, environment="prod", cookie_secure=False)

    # Secure cookies in prod, and insecure cookies outside prod, are both accepted.
    assert Settings(_env_file=None, environment="prod").cookie_secure is True
    assert Settings(_env_file=None, environment="dev", cookie_secure=False).cookie_secure is False


def test_cookie_secure_defaults_to_true() -> None:
    assert Settings(_env_file=None).cookie_secure is True


def test_durations_are_configurable(monkeypatch: pytest.MonkeyPatch) -> None:
    defaults = Settings(_env_file=None)
    assert defaults.session_idle_timeout_hours == 24
    assert defaults.session_max_age_days == 7
    assert defaults.invitation_ttl_days == 7
    assert defaults.login_request_ttl_minutes == 10

    for var, value in zip(DURATION_VARS, ("2", "3", "4", "5"), strict=True):
        monkeypatch.setenv(var, value)
    configured = Settings(_env_file=None)
    assert configured.session_idle_timeout_hours == 2
    assert configured.session_max_age_days == 3
    assert configured.invitation_ttl_days == 4
    assert configured.login_request_ttl_minutes == 5


@pytest.mark.parametrize(
    "field",
    [
        "session_idle_timeout_hours",
        "session_max_age_days",
        "invitation_ttl_days",
        "login_request_ttl_minutes",
    ],
)
def test_durations_must_be_positive(field: str) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **{field: 0})


def test_oidc_clock_skew_is_configurable(monkeypatch: pytest.MonkeyPatch) -> None:
    """M1 (review): tolerated drift between Google's clock and ours on `iat` / `exp`."""
    assert Settings(_env_file=None).oidc_clock_skew_seconds == 60

    monkeypatch.setenv("OIDC_CLOCK_SKEW_SECONDS", "120")
    assert Settings(_env_file=None).oidc_clock_skew_seconds == 120

    for bound in (0, 300):
        settings = Settings(_env_file=None, oidc_clock_skew_seconds=bound)
        assert settings.oidc_clock_skew_seconds == bound
    for out_of_bounds in (-1, 301):
        with pytest.raises(ValidationError):
            Settings(_env_file=None, oidc_clock_skew_seconds=out_of_bounds)


def test_google_secret_is_not_repr() -> None:
    secret = "very-secret-value-123"
    settings = Settings(_env_file=None, google_client_id="client-id", google_client_secret=secret)
    assert secret not in repr(settings)
    assert secret not in str(settings)
    assert secret not in settings.model_dump_json()
    assert settings.google_client_secret is not None
    assert settings.google_client_secret.get_secret_value() == secret


def test_new_fields_are_optional_at_import() -> None:
    """`app = create_app()` runs at import: an old `.env` without these values must not break it."""
    settings = Settings(_env_file=None)
    assert settings.database_url is None
    assert settings.google_client_id is None
    assert settings.google_client_secret is None
    assert settings.oidc_redirect_uri is None
    assert settings.app_base_url is None


def test_missing_database_url_has_clear_message() -> None:
    with pytest.raises(RuntimeError, match=r"DATABASE_URL is not set.*\.env\.example"):
        Settings(_env_file=None).require_database_url()

    url = "postgresql+psycopg://forge_app:pw@127.0.0.1:5433/forge"
    assert Settings(_env_file=None, database_url=url).require_database_url() == url


# --- spec 003 (T002): model providers ---


@pytest.mark.parametrize("field", PROVIDER_KEYS)
def test_provider_keys_are_secret(field: str) -> None:
    """FR-27: a provider key never shows in `repr`, `str` or a JSON dump of the settings."""
    secret = f"canary-{field}-0123456789"
    settings = Settings(_env_file=None, **{field: secret})
    value = getattr(settings, field)
    assert isinstance(value, SecretStr)
    assert value.get_secret_value() == secret
    assert secret not in repr(settings)
    assert secret not in str(settings)
    assert secret not in settings.model_dump_json()


def test_provider_settings_are_optional_at_import() -> None:
    """No key and no URL: `Settings()` still builds (`app = create_app()` runs at import)."""
    settings = Settings(_env_file=None)
    for field in PROVIDER_SETTINGS:
        assert getattr(settings, field) is None, field


@pytest.mark.parametrize("provider", ["anthropic", "google", "openai"])
def test_base_urls_default_to_none(provider: str) -> None:
    assert getattr(Settings(_env_file=None), f"{provider}_base_url") is None
    url = "http://127.0.0.1:9999"
    assert (
        getattr(Settings(_env_file=None, **{f"{provider}_base_url": url}), f"{provider}_base_url")
        == url
    )


def test_ollama_base_url_is_read_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
    assert Settings(_env_file=None).ollama_base_url == "http://127.0.0.1:11434"


def test_env_example_lists_provider_settings() -> None:
    """Every new provider setting is documented in the repo-root `.env.example` (commented out or
    not), in upper case, with an empty or non-secret value."""
    lines = (REPO_ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    for field in PROVIDER_SETTINGS:
        name = field.upper()
        pattern = re.compile(rf"^#?\s*{name}=(.*)$")
        values = [m.group(1) for line in lines if (m := pattern.match(line.strip()))]
        assert values, f"{name} is missing from .env.example"
        if field in PROVIDER_KEYS:
            assert values == [""], f"{name} must have an empty value in .env.example"


# --- spec 004 (T004): knowledge bases ---


def env_example_values(name: str) -> list[str]:
    """The values given to `name` in the repo-root `.env.example` (commented out or not)."""
    lines = (REPO_ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    pattern = re.compile(rf"^#?\s*{name}=(.*)$")
    return [m.group(1) for line in lines if (m := pattern.match(line.strip()))]


def test_platform_limits_defaults() -> None:
    """AC-25 (FR-17, FR-18): the platform limits, to the byte."""
    settings = Settings(_env_file=None)
    assert {field: getattr(settings, field) for field in PLATFORM_LIMITS} == PLATFORM_LIMITS


def test_attachment_limits() -> None:
    """Spec 017 P2: lower limits for private conversation attachments."""
    settings = Settings(_env_file=None)
    for field, expected in ATTACHMENT_LIMITS.items():
        assert getattr(settings, field) == expected
        assert env_example_values(field.upper()) == [str(expected)]
        for value in (0, -1):
            with pytest.raises(ValidationError, match=field):
                Settings(_env_file=None, **{field: value})
    bases = {
        "attachment_max_file_bytes": "upload_max_file_bytes",
        "attachment_personal_quota_bytes": "organization_storage_quota_bytes",
        "attachment_read_max_pages": "read_max_pages",
        "attachment_read_timeout_seconds": "read_timeout_seconds",
    }
    for field, base in bases.items():
        with pytest.raises(ValidationError, match=field) as refused:
            Settings(_env_file=None, **{field: PLATFORM_LIMITS[base] + 1})
        assert str(PLATFORM_LIMITS[base] + 1) not in refused.value.errors()[0]["msg"]
        with pytest.raises(ValidationError, match=field):
            Settings(_env_file=None, **{base: ATTACHMENT_LIMITS[field] - 1})


def test_preview_limits() -> None:
    """Spec 028, FR-6: the operator lowers a limit of the previews, never raises it."""
    limits = {
        "preview_page_max_side": 1_600,
        "preview_thumbnail_max_side": 320,
        "preview_max_bytes": 1_048_576,
        "preview_document_max_bytes": 104_857_600,
        "preview_max_source_pixels": 100_000_000,
        "preview_timeout_seconds": 120,
    }
    settings = Settings(_env_file=None)
    for field, expected in limits.items():
        assert getattr(settings, field) == expected
        assert env_example_values(field.upper()) == [str(expected)]
        assert getattr(Settings(_env_file=None, **{field: expected - 1}), field) == expected - 1
        for value in (0, -1):
            with pytest.raises(ValidationError, match=field):
                Settings(_env_file=None, **{field: value})
        with pytest.raises(ValidationError, match=field) as refused:
            Settings(_env_file=None, **{field: expected + 7})
        assert str(expected + 7) not in refused.value.errors()[0]["msg"]


def test_platform_limit_override_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """AC-25: the operator sets a limit in the environment (`.env`)."""
    monkeypatch.setenv("UPLOAD_MAX_FILE_BYTES", "2048")
    monkeypatch.setenv("ORGANIZATION_STORAGE_QUOTA_BYTES", "4096")
    monkeypatch.setenv("ATTACHMENT_MAX_FILE_BYTES", "2048")
    monkeypatch.setenv("ATTACHMENT_PERSONAL_QUOTA_BYTES", "4096")
    settings = Settings(_env_file=None)
    assert settings.upload_max_file_bytes == 2048
    assert settings.organization_storage_quota_bytes == 4096
    assert settings.upload_max_files == PLATFORM_LIMITS["upload_max_files"]  # the others unchanged


@pytest.mark.parametrize(
    "field",
    [
        *PLATFORM_LIMITS,
        *WORKER_SETTINGS,
        *(field for field in RAG_AND_CHUNK_SETTINGS if field != "chunk_overlap_tokens"),
    ],
)
def test_limits_must_be_positive(field: str) -> None:
    for value in (0, -1):
        with pytest.raises(ValidationError, match=field):
            Settings(_env_file=None, **{field: value})


def test_analyst_limits_can_only_be_lowered(monkeypatch: pytest.MonkeyPatch) -> None:
    """Spec 012 (FR-11): the operator may lower a limit of the Analyst, never exceed Q4."""
    defaults = Settings(_env_file=None)
    for field, (lowest, highest) in ANALYST_LIMITS.items():
        assert getattr(defaults, field) == highest, field
        assert env_example_values(field.upper()) == [str(highest)], field
        with monkeypatch.context() as env:
            env.setenv(field.upper(), str(lowest))
            assert getattr(Settings(_env_file=None), field) == lowest, field
        for refused in (highest + 1, 0, -1, "nan", "inf"):
            with pytest.raises(ValidationError, match=field):
                Settings(_env_file=None, **{field: refused})
    for field in ("analyst_max_searches", "analyst_max_minutes"):
        with pytest.raises(ValidationError, match=field):
            Settings(_env_file=None, **{field: ANALYST_LIMITS[field][0] - 1})


def test_chunk_overlap_must_be_smaller_than_max_tokens() -> None:
    """No overlap is allowed; an overlap of a whole passage (or more) is not (the chunker would
    never move forward)."""
    assert Settings(_env_file=None, chunk_overlap_tokens=0).chunk_overlap_tokens == 0
    for overlap in (-1, 400, 401):
        with pytest.raises(ValidationError, match=r"(?i)chunk_overlap_tokens"):
            Settings(_env_file=None, chunk_max_tokens=400, chunk_overlap_tokens=overlap)


def test_storage_dirs_default_under_repo_data(monkeypatch: pytest.MonkeyPatch) -> None:
    """Originals, staging area and local models: `<repo>/data/…` (git-ignored), whatever the
    working directory; an absolute path from the environment wins."""
    monkeypatch.chdir(REPO_ROOT / "backend" / "app")
    settings = Settings(_env_file=None)
    for field, leaf in STORAGE_DIRS.items():
        value = getattr(settings, field)
        assert isinstance(value, Path)
        assert value == REPO_ROOT / "data" / leaf, field

    elsewhere = (REPO_ROOT.parent / "forge-originals").resolve()
    monkeypatch.setenv("ORIGINALS_DIR", str(elsewhere))
    assert Settings(_env_file=None).originals_dir == elsewhere


def test_worker_database_urls_are_read(monkeypatch: pytest.MonkeyPatch) -> None:
    """`DATABASE_WORKER_URL` (the worker, `forge_worker`) is optional at import, like the API's
    URL; the tests read `TEST_DATABASE_WORKER_URL` (`tests/conftest.py`, T003)."""
    assert Settings(_env_file=None).database_worker_url is None
    url = "postgresql+psycopg://forge_worker:pw@127.0.0.1:5433/forge"
    monkeypatch.setenv("DATABASE_WORKER_URL", url)
    assert Settings(_env_file=None).database_worker_url == url

    from tests.conftest import DatabaseTestSettings

    test_url = "postgresql+psycopg://forge_worker:pw@127.0.0.1:5433/forge_test"
    monkeypatch.setenv("TEST_DATABASE_WORKER_URL", test_url)
    assert DatabaseTestSettings().test_database_worker_url == test_url


def test_worker_defaults() -> None:
    settings = Settings(_env_file=None)
    assert {field: getattr(settings, field) for field in WORKER_SETTINGS} == WORKER_SETTINGS


def test_rag_and_chunk_defaults() -> None:
    settings = Settings(_env_file=None)
    assert {field: getattr(settings, field) for field in RAG_AND_CHUNK_SETTINGS} == (
        RAG_AND_CHUNK_SETTINGS
    )


def test_embedding_model_and_revision_defaults() -> None:
    """FR-32: the embedding model is named and pinned to a revision."""
    settings = Settings(_env_file=None)
    assert settings.embedding_model == "BAAI/bge-m3"
    assert settings.embedding_model_revision == "5617a9f61b028005a4858fdac845db406aefb181"


def test_embedding_service_defaults() -> None:
    """Amended after T001 (P20): the embedding service on the loopback, port 8001; a question
    waits 10 s at most; the reading child stops after 300 s without a document."""
    settings = Settings(_env_file=None)
    assert settings.embedding_service_host == "127.0.0.1"
    assert settings.embedding_service_port == 8001
    assert settings.embedding_query_timeout_seconds == 10
    assert settings.reader_idle_seconds == 300
    assert settings.embedding_service_key is None


@pytest.mark.parametrize("host", ["127.0.0.1", "127.0.0.2"])
def test_embedding_service_host_loopback_accepted(host: str) -> None:
    assert Settings(_env_file=None, embedding_service_host=host).embedding_service_host == host


@pytest.mark.parametrize(
    "host",
    [
        "0.0.0.0",
        "::",
        "::1",
        "::ffff:127.0.0.1",
        "192.168.1.10",
        "10.0.0.5",
        "example.com",
        "localhost",
        "",
    ],
)
def test_embedding_service_host_must_be_loopback(host: str) -> None:
    """The service receives the texts of every organization: it listens on an IPv4 loopback
    address only (an IP literal: `localhost` may resolve elsewhere, or to `::1` first). `::1` is
    refused too (hardening after T038b): the service could not listen on it (`listen`), so the
    settings say so at once, with the address to use."""
    with pytest.raises(ValidationError, match=r"(?i)embedding_service_host") as raised:
        Settings(_env_file=None, embedding_service_host=host)
    assert "IPv4" in str(raised.value) and "127.0.0.1" in str(raised.value)


@pytest.mark.parametrize("port", [0, -1, 65536])
def test_embedding_service_port_must_be_valid(port: int) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, embedding_service_port=port)


def test_embedding_query_timeout_must_be_positive() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, embedding_query_timeout_seconds=0)


def test_embedding_service_key_is_secret_and_long_enough(monkeypatch: pytest.MonkeyPatch) -> None:
    """A `SecretStr` of at least 32 characters, never shown (not even in the error that refuses
    a short one); absent (or empty in `.env`) means `None`."""
    settings = Settings(_env_file=None, embedding_service_key=EMBEDDING_KEY)
    assert isinstance(settings.embedding_service_key, SecretStr)
    assert settings.embedding_service_key.get_secret_value() == EMBEDDING_KEY
    for text in (repr(settings), str(settings), settings.model_dump_json()):
        assert EMBEDDING_KEY not in text

    assert Settings(_env_file=None).embedding_service_key is None
    monkeypatch.setenv("EMBEDDING_SERVICE_KEY", "")
    assert Settings(_env_file=None).embedding_service_key is None
    monkeypatch.delenv("EMBEDDING_SERVICE_KEY")

    short = "canary-short-key-31-characters!"
    assert len(short) == 31
    with pytest.raises(ValidationError, match=r"(?i)embedding_service_key") as refused:
        Settings(_env_file=None, embedding_service_key=short)
    assert short not in str(refused.value)
    boundary = Settings(_env_file=None, embedding_service_key="k" * 32).embedding_service_key
    assert boundary is not None and boundary.get_secret_value() == "k" * 32


def test_env_example_lists_knowledge_base_settings() -> None:
    """Every setting of spec 004 is documented in `.env.example`; the embedding service key has a
    placeholder value only (`change-me-…`), long enough to start the service when copied."""
    for field in KNOWLEDGE_BASE_SETTINGS:
        assert env_example_values(field.upper()), f"{field.upper()} is missing from .env.example"
    (key,) = env_example_values("EMBEDDING_SERVICE_KEY")
    assert key.startswith("change-me-")
    assert len(key) >= 32
    Settings(_env_file=None, embedding_service_key=key)  # the placeholder is a valid value


# --- spec 006 (T001): Drive connector ---


def drive_key() -> str:
    return Fernet.generate_key().decode()


def configured_drive(**overrides: object) -> Settings:
    """Settings where Drive is available: Google client, redirect URI and a valid key."""
    values: dict[str, object] = {
        "google_client_id": "client-id",
        "google_client_secret": "client-secret",
        "drive_oauth_redirect_uri": DRIVE_REDIRECT_URI,
        "drive_token_encryption_key": drive_key(),
    }
    return Settings(_env_file=None, **(values | overrides))  # type: ignore[arg-type]


def test_drive_limit_defaults() -> None:
    """AC-29 (default values, decision RP6), AC-23 (hour of the operator): the Drive settings and
    their exact defaults; the size of a file and its pages are those of an upload (FR-30)."""
    settings = Settings(_env_file=None)
    assert {field: getattr(settings, field) for field in DRIVE_DEFAULTS} == DRIVE_DEFAULTS
    assert settings.upload_max_file_bytes == PLATFORM_LIMITS["upload_max_file_bytes"]
    assert settings.read_max_pages == PLATFORM_LIMITS["read_max_pages"]
    assert not [name for name in Settings.model_fields if "drive" in name and "max_file_b" in name]
    assert settings.drive_token_encryption_key is None
    assert settings.drive_oauth_redirect_uri is None
    assert settings.drive_available() is False  # nothing configured: Drive is not available


def test_drive_settings_are_read_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """AC-23, AC-29: the operator sets an hour, a timezone or a limit in the environment."""
    monkeypatch.setenv("DRIVE_SYNC_HOUR", "4")
    monkeypatch.setenv("DRIVE_SYNC_TIMEZONE", "America/Montreal")
    monkeypatch.setenv("DRIVE_MAX_FILES_PER_MOUNT", "5")
    settings = Settings(_env_file=None)
    assert (settings.drive_sync_hour, settings.drive_sync_timezone) == (4, "America/Montreal")
    assert settings.drive_max_files_per_mount == 5
    assert settings.drive_max_folder_depth == DRIVE_DEFAULTS["drive_max_folder_depth"]


def test_drive_available_with_client_redirect_and_valid_key() -> None:
    settings = configured_drive()
    assert settings.drive_available() is True
    assert settings.drive_configuration_issue() is None


@pytest.mark.parametrize(
    ("case", "overrides", "issue"),
    [
        ("sans_cle", {"drive_token_encryption_key": None}, "missing_key"),
        ("cle_vide", {"drive_token_encryption_key": ""}, "missing_key"),
        ("cle_invalide", {"drive_token_encryption_key": INVALID_DRIVE_KEY}, "invalid_key"),
        ("sans_client", {"google_client_id": None}, "missing_client"),
        ("sans_secret_client", {"google_client_secret": None}, "missing_client"),
        ("sans_redirection", {"drive_oauth_redirect_uri": None}, "missing_redirect_uri"),
    ],
    ids=lambda value: value if isinstance(value, str) else "",
)
def test_drive_unavailable_without_key_or_client(
    case: str, overrides: dict[str, object], issue: str, caplog: pytest.LogCaptureFixture
) -> None:
    """FR-6, AC-8 (configuration): Drive is available only with the Google client, the redirect
    URI and a valid encryption key. A missing or invalid value never fails: `Settings` builds,
    Drive is « not available », and the application starts with a warning that names the closed
    issue, never the value."""
    settings = configured_drive(**overrides)
    assert settings.drive_available() is False
    assert settings.drive_configuration_issue() == issue

    app_settings = settings_for_tests(
        drive_oauth_redirect_uri=settings.drive_oauth_redirect_uri,
        drive_token_encryption_key=settings.drive_token_encryption_key,
        **{k: v for k, v in overrides.items() if k.startswith("google_")},
    )
    caplog.set_level(logging.INFO, logger="forge.drive")
    with client_for(create_app(fake_models(), settings=app_settings)) as client:
        assert client.get("/api/health").status_code == 200
    records = [r for r in caplog.records if r.name == "forge.drive"]
    assert [(r.levelno, r.getMessage()) for r in records] == [
        (logging.WARNING, f"drive_unavailable configuration={issue}")
    ]
    for record in records:
        assert INVALID_DRIVE_KEY not in f"{record.getMessage()} {record.__dict__!r}"


def test_unconfigured_drive_starts_silently(caplog: pytest.LogCaptureFixture) -> None:
    """AC-73: nothing of Drive configured is the normal case of an installation without Drive: no
    warning at startup."""

    caplog.set_level(logging.INFO, logger="forge.drive")
    with client_for(create_app(fake_models(), settings=settings_for_tests())):
        pass
    assert [r for r in caplog.records if r.name == "forge.drive"] == []


@pytest.mark.parametrize("field", DRIVE_POSITIVE_SETTINGS)
def test_drive_settings_are_validated(field: str) -> None:
    """Every Drive limit, duration and count is > 0 (pydantic, `gt=0`)."""
    for value in (0, -1):
        with pytest.raises(ValidationError, match=field):
            Settings(_env_file=None, **{field: value})


def test_drive_answers_serve_five_minutes_at_most() -> None:
    """T079 (M1, spec 006 FR-40): the setting can only make the live checks more frequent."""
    assert Settings(_env_file=None, drive_access_cache_seconds=1).drive_access_cache_seconds == 1
    with pytest.raises(ValidationError, match="drive_access_cache_seconds"):
        Settings(_env_file=None, drive_access_cache_seconds=301)


@pytest.mark.parametrize("hour", [-1, 24])
def test_drive_sync_hour_is_an_hour_of_the_day(hour: int) -> None:
    with pytest.raises(ValidationError, match="drive_sync_hour"):
        Settings(_env_file=None, drive_sync_hour=hour)
    assert Settings(_env_file=None, drive_sync_hour=0).drive_sync_hour == 0
    assert Settings(_env_file=None, drive_sync_hour=23).drive_sync_hour == 23


@pytest.mark.parametrize("timezone", ["Europe/Atlantis", "Paris", "", "../etc/passwd", "UTC+2"])
def test_drive_timezone_must_be_known_to_zoneinfo(timezone: str) -> None:
    """FR-18: an unknown timezone is refused at startup (`zoneinfo`, with `tzdata` on Windows)."""
    with pytest.raises(ValidationError, match="drive_sync_timezone"):
        Settings(_env_file=None, drive_sync_timezone=timezone)
    for known in ("Europe/Paris", "UTC", "America/Montreal"):
        assert Settings(_env_file=None, drive_sync_timezone=known).drive_sync_timezone == known


def test_drive_key_is_a_secret() -> None:
    """D4, FR-5: the encryption key of the Drive tokens is a `SecretStr`, never shown, and masked
    in the logs by the redaction filter built from the settings."""

    key = drive_key()
    settings = configured_drive(drive_token_encryption_key=key)
    assert isinstance(settings.drive_token_encryption_key, SecretStr)
    assert settings.drive_token_encryption_key.get_secret_value() == key
    for text in (repr(settings), str(settings), settings.model_dump_json()):
        assert key not in text
    redaction = SecretRedactionFilter.from_settings(settings)
    record = logging.LogRecord("forge.drive", logging.ERROR, __file__, 1, f"key={key}", (), None)
    redaction.filter(record)
    assert key not in record.getMessage() and "[redacted]" in record.getMessage()


def test_env_example_lists_drive_variables_without_values() -> None:
    """AC-73, FR-71: every Drive setting and the live test's variables are documented in
    `.env.example`; the key and the live test's accounts and folder have no value (the key's
    generation command is given in a comment); the redirect URI is the local one."""
    for field in DRIVE_SETTINGS:
        assert env_example_values(field.upper()), f"{field.upper()} is missing from .env.example"
    for name in LIVE_DRIVE_VARIABLES:
        assert env_example_values(name), f"{name} is missing from .env.example"
    assert env_example_values("DRIVE_TOKEN_ENCRYPTION_KEY") == [""]
    for name in ("LIVE_DRIVE_ACCOUNT_A", "LIVE_DRIVE_ACCOUNT_B", "LIVE_DRIVE_FOLDER_ID"):
        assert env_example_values(name) == [""], name
    assert env_example_values("DRIVE_OAUTH_REDIRECT_URI") == [DRIVE_REDIRECT_URI]
    assert env_example_values("LIVE_DRIVE_RELAY_PORT") == ["8765"]
    for field, default in DRIVE_DEFAULTS.items():
        assert env_example_values(field.upper()) == [str(default)], field
    text = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    assert "Fernet.generate_key()" in text


# --- spec 007 (T017): backfill of the search terms ---


def test_search_backfill_batch_size() -> None:
    """Plan « Rattrapage », « Environnement local »: passages per batch of the backfill, 500 by
    default, from 1 to 10 000; documented in `.env.example` with its default (no secret)."""
    assert Settings(_env_file=None).search_backfill_batch_size == 500
    for accepted in (1, 10_000):
        assert Settings(_env_file=None, search_backfill_batch_size=accepted)
    for refused in (0, 10_001):
        with pytest.raises(ValidationError, match=r"(?i)search_backfill_batch_size"):
            Settings(_env_file=None, search_backfill_batch_size=refused)
    assert env_example_values("SEARCH_BACKFILL_BATCH_SIZE") == ["500"]


def test_spending_caps_are_positive(monkeypatch: pytest.MonkeyPatch) -> None:
    """Spec 013 (FR-5, Q8): 100 $ per organization and 200 $ for the platform, never « unlimited »
    nor 0; `.env.example` gives both."""
    defaults = Settings(_env_file=None)
    for field, default in SPENDING_CAPS.items():
        assert getattr(defaults, field) == default, field
        assert env_example_values(field.upper()) == [str(default)], field
        with monkeypatch.context() as env:
            env.setenv(field.upper(), "0.5")
            assert getattr(Settings(_env_file=None), field) == 0.5, field
        for refused in (0, -1, "", "nan", "inf"):
            with pytest.raises(ValidationError, match=field):
                Settings(_env_file=None, **{field: refused})


def test_mcp_allowed_hosts(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MCP_ALLOWED_HOSTS", raising=False)
    monkeypatch.delenv("DRIVE_TOKEN_ENCRYPTION_KEY", raising=False)
    assert Settings(_env_file=None).mcp_allowed_hosts == []
    assert not Settings(_env_file=None).tool_servers_available()
    monkeypatch.setenv("MCP_ALLOWED_HOSTS", '["tools.example.com"]')
    settings = Settings(_env_file=None)
    assert settings.mcp_allowed_hosts == ["tools.example.com"]
    assert not settings.tool_servers_available()
    monkeypatch.setenv("DRIVE_TOKEN_ENCRYPTION_KEY", "invalid")
    assert not Settings(_env_file=None).tool_servers_available()
    monkeypatch.setenv("DRIVE_TOKEN_ENCRYPTION_KEY", Fernet.generate_key().decode())
    assert Settings(_env_file=None).tool_servers_available()
    for invalid in (
        "192.0.2.1",
        "tools.example.com:443",
        "*.example.com",
        "tools.example.com.",
        "Tools.example.com",
        "localhost",
        "-a.example.com",
    ):
        monkeypatch.setenv("MCP_ALLOWED_HOSTS", f'["{invalid}"]')
        with pytest.raises(ValidationError) as error:
            Settings(_env_file=None)
        assert invalid not in str(error.value)
    monkeypatch.setenv("MCP_ALLOWED_HOSTS", "[]")
    assert not Settings(_env_file=None).tool_servers_available()


def test_support_operators(monkeypatch: pytest.MonkeyPatch) -> None:
    """Spec 031 (FR-1): nobody by default; addresses compared as `users.email_normalized`."""
    monkeypatch.delenv("SUPPORT_OPERATORS", raising=False)
    assert Settings(_env_file=None).support_operators == frozenset()
    monkeypatch.setenv("SUPPORT_OPERATORS", " , ")
    assert Settings(_env_file=None).support_operators == frozenset()
    monkeypatch.setenv("SUPPORT_OPERATORS", " Omar@Forge.test ,nina@forge.test,")
    assert Settings(_env_file=None).support_operators == {"omar@forge.test", "nina@forge.test"}
    for invalid in ("omar", "*", "@forge.test", "omar@forge.test nina@forge.test"):
        monkeypatch.setenv("SUPPORT_OPERATORS", invalid)
        with pytest.raises(ValidationError) as error:
            Settings(_env_file=None)
        assert f"input_value='{invalid}" not in str(error.value)


def test_conversation_retention_days(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CONVERSATION_RETENTION_DAYS", raising=False)
    assert Settings(_env_file=None).conversation_retention_days == 365
    for value in (29, 731):
        monkeypatch.setenv("CONVERSATION_RETENTION_DAYS", str(value))
        with pytest.raises(ValidationError) as error:
            Settings(_env_file=None)
        assert f"input_value={value}" not in str(error.value)
    for value in (30, 730):
        monkeypatch.setenv("CONVERSATION_RETENTION_DAYS", str(value))
        assert Settings(_env_file=None).conversation_retention_days == value
