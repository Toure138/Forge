"""Application settings, loaded from environment variables / `.env`.

Fields added by spec 001 are optional at import time: `app.main` builds `app = create_app()` at
module level, so an older `.env` must not break every import. A missing value is reported with a
clear message where it is needed (at startup for the database, at login for Google).
"""

import ipaddress
import re
import zoneinfo
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Literal, Self

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

# backend/app/core/config.py -> the repository root. The default storage directories live under
# `<repo>/data/` (git-ignored), whatever the working directory.
REPO_ROOT = Path(__file__).resolve().parents[3]
DATA_DIR = REPO_ROOT / "data"
# The embedding service's HMAC key (spec 004, P20): at least this many characters.
EMBEDDING_SERVICE_KEY_MIN_LENGTH = 32
RERANK_MODEL_FOLDER = "bge-reranker-v2-m3"
EmbeddingInputPolicy = Literal["raw-v1", "context-v1"]

# Why Drive is not available on this installation (spec 006, FR-6): a closed list, logged at
# startup instead of a value.
DriveConfigurationIssue = Literal[
    "missing_client", "missing_redirect_uri", "missing_key", "invalid_key"
]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
        # A refused value (a key too short, say) never appears in the validation error.
        hide_input_in_errors=True,
    )

    app_name: str = "Forge"
    environment: Literal["dev", "test", "prod"] = "dev"
    cors_origins: list[str] = ["http://localhost:5173"]

    # --- LLM providers (spec 003) ---
    llm_model: str = "anthropic:claude-opus-5-5"
    """Platform default model: the id of an entry of `app/core/llm/catalog.py`."""
    llm_effort: Literal["low", "medium", "high", "xhigh", "max"] = "high"
    """Effort of the Claude models (the other providers' levels are fixed in the catalog)."""
    llm_max_tokens: int = 64000
    """Cap on the output tokens of every model (each entry also has its own maximum)."""

    # A provider is "configured" when its key (the local model: its URL) is set. Keys are secrets:
    # never returned, logged or shown (FR-27). `google_api_key` (Gemini) is unrelated to
    # `google_client_secret` (Google sign-in).
    anthropic_api_key: SecretStr | None = None
    google_api_key: SecretStr | None = None
    openai_api_key: SecretStr | None = None
    # The public data of data.gouv.fr (spec 051): without an account nor a key.
    public_data_enabled: bool = True
    # The official MCP registry (spec 054): read by the worker once an administrator asked for it.
    mcp_registry_enabled: bool = True
    # The search of a tool at Hugging Face, on a click of an administrator (spec 062).
    mcp_discovery_enabled: bool = True
    # The search engine of the Missions (spec 037, FR-16). Without it, the web is not available.
    web_search_api_key: SecretStr | None = None
    ollama_base_url: str | None = None
    # Optional endpoint overrides (a proxy; the tests point them at a local fake server).
    anthropic_base_url: str | None = None
    google_base_url: str | None = None
    openai_base_url: str | None = None

    # Database: the API connects as `forge_app` (subject to RLS). `DATABASE_OWNER_URL` is read by
    # Alembic only, never by the API.
    database_url: str | None = None

    # Google sign-in (OAuth client "Web application"). The redirect URI is read from here, never
    # derived from the `Host` header.
    google_client_id: str | None = None
    google_client_secret: SecretStr | None = None
    oidc_redirect_uri: str | None = None
    app_base_url: str | None = None
    # Tolerated drift between Google's clock and ours when checking the ID token's `iat` / `exp`.
    oidc_clock_skew_seconds: int = Field(default=60, ge=0, le=300)

    # Sessions & invitations. `Secure` cookies by default; only a local http setup turns it off.
    cookie_secure: bool = True
    session_idle_timeout_hours: int = Field(default=24, gt=0)
    session_max_age_days: int = Field(default=7, gt=0)
    invitation_ttl_days: int = Field(default=7, gt=0)
    login_request_ttl_minutes: int = Field(default=10, gt=0)

    # --- Knowledge bases (spec 004) ---
    # The ingestion worker connects as `forge_worker` (subject to RLS); optional at import, like
    # `DATABASE_URL`. `TEST_DATABASE_WORKER_URL` is read by the tests only (`tests/conftest.py`).
    database_worker_url: str | None = None
    # Originals, staging area of the uploads, local models (Docling, bge-m3).
    originals_dir: Path = DATA_DIR / "originals"
    staging_dir: Path = DATA_DIR / "staging"
    local_models_dir: Path = DATA_DIR / "models"
    # Platform limits (FR-17), set by the operator; every one is checked before any reading.
    upload_max_file_bytes: int = Field(default=104_857_600, gt=0)  # 100 MiB
    upload_max_files: int = Field(default=500, gt=0)
    read_max_pages: int = Field(default=1_000, gt=0)
    read_max_uncompressed_bytes: int = Field(default=1_073_741_824, gt=0)  # 1 GiB
    read_max_archive_entries: int = Field(default=10_000, gt=0)
    read_timeout_seconds: int = Field(default=3_600, gt=0)
    # Storage quota of an organization (FR-18): the sum of its originals.
    organization_storage_quota_bytes: int = Field(default=10_737_418_240, gt=0)  # 10 GiB
    # Private files attached to a conversation (spec 017): lower than the base-document limits.
    attachment_max_file_bytes: int = Field(default=20_971_520, gt=0)  # 20 MiB
    attachment_max_per_conversation: int = Field(default=10, gt=0)
    attachment_personal_quota_bytes: int = Field(default=1_073_741_824, gt=0)  # 1 GiB
    attachment_read_max_pages: int = Field(default=200, gt=0)
    attachment_read_timeout_seconds: int = Field(default=600, gt=0)
    # Spec 047: a file read during its upload, and for how many days it is kept.
    attachment_immediate_seconds: int = Field(default=60, ge=1, le=300)
    attachment_kept_days: int = Field(default=7, ge=1, le=30)
    # Previews of the pages and of the images (spec 028, FR-6). Each default is also the maximum:
    # the operator can only lower them.
    preview_page_max_side: int = Field(default=1_600, gt=0)
    preview_thumbnail_max_side: int = Field(default=320, gt=0)
    preview_max_bytes: int = Field(default=1_048_576, gt=0)  # 1 MiB
    preview_document_max_bytes: int = Field(default=104_857_600, gt=0)  # 100 MiB
    preview_max_source_pixels: int = Field(default=100_000_000, gt=0)
    preview_timeout_seconds: int = Field(default=120, gt=0)
    # Ingestion worker.
    ingestion_max_attempts: int = Field(default=3, gt=0)
    ingestion_lease_seconds: int = Field(default=120, gt=0)
    ingestion_poll_seconds: int = Field(default=2, gt=0)
    reader_recycle_after: int = Field(default=50, gt=0)
    """The reading child is replaced after this many requests: a reading, or the previews of a
    document (spec 028)."""
    reader_idle_seconds: int = Field(default=300, gt=0)
    """The reading child stops after this long without a document (amended after T001)."""
    search_backfill_batch_size: int = Field(default=500, ge=1, le=10_000)
    """Spec 007 (plan P9): passages given their search terms per batch of the backfill, one
    transaction each (an upload waits at most one batch)."""
    # Chunking (tokens of the embedding model).
    chunk_max_tokens: int = Field(default=400, gt=0)
    chunk_overlap_tokens: int = Field(default=50, ge=0)
    # Search and RAG agent.
    rag_top_k: int = Field(default=8, gt=0)
    rag_max_knowledge_bases: int = Field(default=10, gt=0)
    rag_history_turns: int = Field(default=10, gt=0)
    rag_robust_steps: bool = True
    """Spec 008: follow-up questions made to stand on their own, and one second search."""
    search_max_results: int = Field(default=20, gt=0)
    # Limits of one analysis of the Analyst (spec 012, FR-11, Q4). Each default is also the
    # maximum: the operator can only lower them. The two attempts per document are fixed.
    analyst_max_documents: int = Field(default=20, ge=1, le=20)
    analyst_max_characters: int = Field(default=1_800_000, ge=1, le=1_800_000)
    """Volume read: 600 pages of 3 000 characters."""
    analyst_max_searches: int = Field(default=20, ge=2, le=20)
    """One of them is kept to rank the passages of the documents that are too long."""
    analyst_max_minutes: int = Field(default=30, ge=6, le=30)
    """From the approval; the last five are kept to write."""
    analyst_max_cost_usd: float = Field(default=5, gt=0, le=5, allow_inf_nan=False)
    """The preparation of the plan and the writing included."""
    # Spec 033: whether « Mission » exists. Off, it is an unknown agent.
    missions_enabled: bool = False
    # Spec 063: how often a server looks for a regular task that is due; 0: it starts none.
    regular_tasks_every_seconds: int = Field(default=30, ge=0, le=3600)
    # Spec 034: how many tasks of a Mission work together, and whether its result is checked
    # against what was expected, and its plan revised.
    missions_parallel: int = Field(default=3, ge=1, le=3)
    missions_verify: bool = True
    # Three settings of what is sent to the models, off until the bench of the missions shows that
    # they pay (spec 038, FR-11).
    context_cache: bool = False
    """The common beginning of the messages marked for the cache of Anthropic."""
    context_shares: bool = False
    """A fixed share for the texts, the notes and the passages given to the writing of a Mission."""
    context_summary_tokens: int | None = Field(default=None, ge=5_000, le=170_000)
    """The assistant summarizes its earlier exchanges from this size on; None: near the maximum of
    the model."""
    # Caps of the operator on the paid calls (spec 013, FR-5, Q8), in dollars per calendar month
    # (Paris time). No organization can change them; there is no « unlimited ».
    organization_monthly_cap_usd: float = Field(
        default=100, gt=0, le=1_000_000, allow_inf_nan=False
    )
    """Each organization: its own limit applies below it."""
    platform_monthly_cap_usd: float = Field(default=200, gt=0, le=1_000_000, allow_inf_nan=False)
    """All the organizations together."""
    # Embedding model, pinned to a revision (FR-32).
    embedding_model: str = "BAAI/bge-m3"
    embedding_model_revision: str = "5617a9f61b028005a4858fdac845db406aefb181"
    embedding_input_policy: EmbeddingInputPolicy = "raw-v1"
    # Embedding service (P20, amended after T001): the only process that holds bge-m3. It
    # listens on the loopback; the API and the worker authenticate with an HMAC challenge on
    # `EMBEDDING_SERVICE_KEY` (a secret of `.env`, masked in the logs like every `SecretStr`).
    embedding_service_host: str = "127.0.0.1"
    embedding_service_port: int = Field(default=8001, gt=0, le=65_535)
    embedding_service_key: SecretStr | None = Field(
        default=None, min_length=EMBEDDING_SERVICE_KEY_MIN_LENGTH
    )
    embedding_query_timeout_seconds: float = Field(default=10, gt=0)
    """How long the API waits for the vector of a question."""

    # Optional local reranker for the already-authorized search results (spec 010).
    rerank_enabled: bool = False
    rerank_service_port: int = Field(default=8002, gt=0, le=65_535)
    rerank_service_key: SecretStr | None = Field(
        default=None, min_length=EMBEDDING_SERVICE_KEY_MIN_LENGTH
    )
    rerank_timeout_seconds: float = Field(default=2, gt=0, allow_inf_nan=False)

    # --- Google Drive connector (spec 006, plan « Configuration ») ---
    # Drive is « available » with the Google client above, the redirect URI and a valid Fernet key
    # (`drive_available`). A missing or invalid value never fails the startup (FR-6, AC-73): the
    # application logs the closed issue and Drive is « not available ».
    drive_token_encryption_key: SecretStr | None = None
    """Fernet key of the refresh tokens (D4); its generation command is in `.env.example`."""
    drive_oauth_redirect_uri: str | None = None
    """Redirect URI of the Drive authorization, declared at Google (never derived from `Host`)."""
    # Daily synchronization (FR-18, Q4): at this hour of this timezone, plus a fixed offset per
    # mount within the spread.
    drive_sync_hour: int = Field(default=2, ge=0, le=23)
    drive_sync_timezone: str = "Europe/Paris"
    drive_sync_spread_minutes: int = Field(default=60, gt=0)
    drive_manual_sync_min_interval_seconds: int = Field(default=900, gt=0)  # FR-26
    # Live access checks (FR-40, FR-41, Q5): cache, files checked and time budget per question.
    drive_access_cache_seconds: int = Field(default=300, gt=0, le=300)
    drive_max_checks_per_question: int = Field(default=20, gt=0)
    drive_check_budget_seconds: float = Field(default=3, gt=0)
    # Volume limits (FR-30, Q8); the size and pages of a file are those of an upload.
    drive_max_files_per_mount: int = Field(default=5_000, gt=0)
    drive_max_folder_depth: int = Field(default=20, gt=0)
    drive_max_mounts_per_base: int = Field(default=10, gt=0)
    drive_suspended_retention_days: int = Field(default=30, gt=0)  # FR-17, Q2
    drive_sync_lease_seconds: int = Field(default=120, gt=0)
    drive_request_timeout_seconds: float = Field(default=20, gt=0)
    """Timeout of one call to Google."""

    # Spec 024: operator-controlled allowlist for external MCP servers.
    mcp_allowed_hosts: list[str] = Field(default_factory=list)
    # Spec 052 (FR-4): where the databases of the organizations may be, as `host:port`. The second
    # list only for a private address, or this very computer. Without either, none can be connected.
    data_source_hosts: list[str] = Field(default_factory=list)
    data_source_private_hosts: list[str] = Field(default_factory=list)
    conversation_retention_days: int = Field(default=365, ge=30, le=730)
    # Spec 040: the chat opens with « Forge » instead of « Assistant ». Off until its choices have
    # been measured with a real model (plan P8).
    forge_home: bool = False

    # Spec 031 (FR-1): the accounts that may ASK an organization for a support access, by their
    # verified address, separated by commas. Nobody by default; no screen adds one.
    support_operators: Annotated[frozenset[str], NoDecode] = frozenset()

    @field_validator("support_operators", mode="before")
    @classmethod
    def _operator_addresses(cls, value: Any) -> Any:
        # Compared with `users.email_normalized` (`auth.users.normalize_email`).
        values = value.split(",") if isinstance(value, str) else value
        addresses = frozenset(v.strip().lower() for v in values if v.strip())
        if not all(re.fullmatch(r"[^@\s]+@[^@\s]+", address) for address in addresses):
            raise ValueError("SUPPORT_OPERATORS must be email addresses separated by commas.")
        return addresses

    @field_validator("mcp_allowed_hosts")
    @classmethod
    def _mcp_dns_hosts(cls, values: list[str]) -> list[str]:
        for host in values:
            try:
                ipaddress.ip_address(host)
            except ValueError:
                if (
                    len(host) <= 253
                    and "." in host
                    and all(
                        re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                        for label in host.split(".")
                    )
                ):
                    continue
            raise ValueError("MCP_ALLOWED_HOSTS must contain lowercase DNS hostnames only.")
        return values

    @field_validator("data_source_hosts", "data_source_private_hosts")
    @classmethod
    def _database_addresses(cls, values: list[str]) -> list[str]:
        for written in values:
            host, _, port = written.rpartition(":")
            if (
                re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?", host) is None
                or re.fullmatch(r"[1-9][0-9]{0,4}", port) is None
                or int(port) > 65_535
            ):
                raise ValueError("DATA_SOURCE_HOSTS must contain lowercase « host:port » only.")
        return values

    def data_sources_available(self) -> bool:
        """The databases of the organizations require an address and a valid encryption key."""
        return (
            bool(self.data_source_hosts or self.data_source_private_hosts) and self._can_encrypt()
        )

    def tool_servers_available(self) -> bool:
        """External tools require an allowlist and a valid encryption key."""
        return bool(self.mcp_allowed_hosts) and self._can_encrypt()

    def _can_encrypt(self) -> bool:
        if self.drive_token_encryption_key is None:
            return False
        from cryptography.fernet import Fernet

        try:
            Fernet(self.drive_token_encryption_key.get_secret_value())
        except (ValueError, TypeError):
            return False
        return True

    @field_validator(
        "embedding_service_key",
        "rerank_service_key",
        "drive_token_encryption_key",
        "drive_oauth_redirect_uri",
        mode="before",
    )
    @classmethod
    def _empty_key_is_absent(cls, value: Any) -> Any:
        # `EMBEDDING_SERVICE_KEY=` (empty) in `.env` means "not set", as for the provider keys.
        return None if value == "" else value

    @field_validator("drive_sync_timezone")
    @classmethod
    def _known_timezone(cls, value: str) -> str:
        # `tzdata` provides the timezone database where the system has none (Windows).
        try:
            zoneinfo.ZoneInfo(value)
        except (zoneinfo.ZoneInfoNotFoundError, ValueError):
            raise ValueError(
                "DRIVE_SYNC_TIMEZONE must be an IANA timezone known to zoneinfo, "
                "such as Europe/Paris."
            ) from None
        return value

    @field_validator("embedding_service_host")
    @classmethod
    def _loopback_only(cls, value: str) -> str:
        # An IP literal: "localhost" is a name, which may resolve elsewhere (or to ::1 first).
        # IPv4 only: the service (`multiprocessing.connection`) cannot listen on `::1`.
        try:
            address = ipaddress.ip_address(value)
        except ValueError:
            address = None
        if address is None or address.version != 4 or not address.is_loopback:
            raise ValueError(
                "EMBEDDING_SERVICE_HOST must be an IPv4 loopback address such as 127.0.0.1 "
                "(the embedding service receives the texts of every organization)."
            )
        return value

    @model_validator(mode="after")
    def _attachment_limits_within_platform(self) -> Self:
        limits = (
            ("attachment_max_file_bytes", "upload_max_file_bytes"),
            ("attachment_personal_quota_bytes", "organization_storage_quota_bytes"),
            ("attachment_read_max_pages", "read_max_pages"),
            ("attachment_read_timeout_seconds", "read_timeout_seconds"),
        )
        for attachment, platform in limits:
            if getattr(self, attachment) > getattr(self, platform):
                raise ValueError(f"{attachment} must not exceed {platform}")
        return self

    @model_validator(mode="after")
    def _preview_limits_only_lowered(self) -> Self:
        for name, field in type(self).model_fields.items():
            if name.startswith("preview_") and getattr(self, name) > field.default:
                raise ValueError(f"{name} can only be lowered")
        return self

    @model_validator(mode="after")
    def _secure_cookies_in_prod(self) -> Self:
        if self.environment == "prod" and not self.cookie_secure:
            raise ValueError(
                "COOKIE_SECURE must be true when ENVIRONMENT=prod "
                "(session cookies must never travel over plain http)."
            )
        return self

    @model_validator(mode="after")
    def _overlap_smaller_than_chunk(self) -> Self:
        if self.chunk_overlap_tokens >= self.chunk_max_tokens:
            raise ValueError(
                "CHUNK_OVERLAP_TOKENS must be smaller than CHUNK_MAX_TOKENS "
                "(otherwise the chunker would never move forward)."
            )
        return self

    def drive_configuration_issue(self) -> DriveConfigurationIssue | None:
        """Why Drive is not available (FR-6), or None when it is: the Google client, the redirect
        URI and a valid Fernet key are all needed. The key is checked, never shown."""
        if not self.google_client_id or self.google_client_secret is None:
            return "missing_client"
        if not self.drive_oauth_redirect_uri:
            return "missing_redirect_uri"
        if self.drive_token_encryption_key is None:
            return "missing_key"
        # Imported here: most processes never need it (the reading child, the embedding service).
        from cryptography.fernet import Fernet

        try:
            Fernet(self.drive_token_encryption_key.get_secret_value())
        except ValueError:  # not 32 url-safe base64-encoded bytes (binascii.Error included)
            return "invalid_key"
        return None

    def drive_available(self) -> bool:
        """Whether Drive can be connected and used on this installation (FR-6, AC-73)."""
        return self.drive_configuration_issue() is None

    def drive_is_configured(self) -> bool:
        """Whether the operator set a Drive-specific value (key or redirect URI): then a missing
        or invalid one deserves a warning at startup; otherwise Drive is simply not used."""
        return (
            self.drive_token_encryption_key is not None or self.drive_oauth_redirect_uri is not None
        )

    def require_database_url(self) -> str:
        """The API database URL, or a clear error if it is missing."""
        if not self.database_url:
            raise RuntimeError(
                "DATABASE_URL is not set: add it to the repo-root .env (see .env.example), "
                "e.g. postgresql+psycopg://forge_app:<password>@127.0.0.1:5433/forge"
            )
        return self.database_url


@lru_cache
def get_settings() -> Settings:
    return Settings()
