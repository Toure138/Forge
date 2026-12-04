"""Settings added by spec 001 (T007): cookies, durations, Google sign-in, database URL; and by
spec 003 (T002): provider keys (`SecretStr`), local model URL, base URL overrides.

Every `Settings` here is built with `_env_file=None`: the developer's `.env` must not change the
outcome. Environment variables that would interfere are removed with `monkeypatch`.
"""

import re
from pathlib import Path

import pytest
from pydantic import SecretStr, ValidationError

from app.core.config import Settings

REPO_ROOT = Path(__file__).resolve().parents[2]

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


def test_platform_limit_override_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """AC-25: the operator sets a limit in the environment (`.env`)."""
    monkeypatch.setenv("UPLOAD_MAX_FILE_BYTES", "2048")
    monkeypatch.setenv("ORGANIZATION_STORAGE_QUOTA_BYTES", "4096")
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
