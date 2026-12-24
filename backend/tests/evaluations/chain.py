"""The real chain of a campaign, without changing `app/` (spec 005, phase 7; ADR-0006, decisions 6
and 7; plan « Réutilisation de l'index et séparation des phases », « Fidélité au système réel »).

T032, cache of the readings and the vectors, index key, state of the index (FR-40, AC-37): what
costs (Docling's reading, bge-m3's vectors) is kept OUT of the campaign's database, in a local
cache addressed by content (`IndexCache`; `data/evaluations/cache/` by default, a folder of
`tmp_path` in the tests): a reading by the SHA-256 of its file and the fingerprint of the reader,
a vector by the SHA-256 of its text and the id of the embedding model. The real worker replays it
through `capture.CachedReader` and `capture.CachedEmbedder`; upload, checks, chunking and the
all-or-nothing write stay real. `index_key` is the fingerprint of the corpus (SHA-256 of each
file), of the reader (`reader_identity`), of the chunking (`Chunking`) and of the embedding model:
the confirmation code covers it. Before the announcement, `index_state` cuts each reading of the
cache with the real `chunker.chunk` (the token counter is injected: bge-m3's `TokenCounter` at
levels 2 and 3, `FakeEmbedder.count_tokens` at level 1) and counts what phase A must compute:
documents to read, passages (and questions) to embed. Another chunking gives other passages'
texts, whose vectors are missing: the index is rebuilt.

T033, effective settings and the campaign's world (FR-10, FR-27, FR-48; plan « Fidélité au système
réel », point 1, « Monde fictif »): `campaign_settings` keeps every setting of `Settings()` (`.env`
at levels 2 and 3) and adds a closed list of isolation overrides only (`ISOLATION_OVERRIDES`; at
level 2, the test keys too, `TEST_PROVIDER_OVERRIDES`): no prompt, no `k`, no setting of the
evaluation's own. `campaign_environment` switches LangSmith tracing off in the campaign's process
(inherited by its children). `build_campaign_world` completes the `kb_world` of spec 004 through
the public routes, as the people of `world.toml` would (hence audited): bases created by their
first member, members added by them, model rules set by each organization's owner.

T034, the pieces of phase A (FR-12, FR-40; plan R4 and R11; ADR-0006, decisions 6 and 7):
`campaign_worker` drives the real `Worker` (`forge_worker` engine of the campaign's database,
the campaign's settings) with the reader and the embedder it is given: `CachedReader` and
`CachedEmbedder` when phase A is replayed, the Docling child (`ReaderFactory`) for a real reading.
`embedding_service_child` runs the embedding service in a `spawn` child (offline, LangSmith off,
behind the network guard of the reading child), on a free port of the loopback with a key drawn
here: `EMBEDDING_SERVICE_TARGET` (the real `embedding_service.main`, levels 2 and 3, never run by
pytest) or `FAKE_EMBEDDING_SERVICE_TARGET` (`FakeEmbedder`, level 1); the child is killed when
the phase ends, so bge-m3's memory goes back to the system before any local chat model loads.
`campaign_lock` holds a Postgres advisory lock on a dedicated connection: a second campaign on the
same database is refused. `temporary_originals` gives the originals a temporary folder
(`forge-eval-…`, never `data/`), removed at the end. `migrate_to_head` migrates the campaign's
database with Alembic as `forge_owner`. The database guard decides before every connection.

Nothing here imports `torch`, `sentence_transformers` nor Docling: the reader's version is read in
the package metadata.
"""

import asyncio
import functools
import hashlib
import importlib
import importlib.metadata
import json
import math
import multiprocessing
import os
import re
import secrets
import shutil
import socket
import sys
import tempfile
import time
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Final, Protocol, cast
from uuid import UUID

import httpx
import psycopg
import pypdfium2
import pytest
from alembic import command as alembic_command
from alembic.config import Config as AlembicConfig
from alembic.script import ScriptDirectory
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy.pool import NullPool

from app.core.aio import selector_loop_factory
from app.core.clock import Clock
from app.core.config import (
    DATA_DIR,
    EMBEDDING_SERVICE_KEY_MIN_LENGTH,
    EmbeddingInputPolicy,
    Settings,
)
from app.core.llm.catalog import ModelEntry
from app.db.engine import create_engine
from app.ingestion import local_models, ooxml_annotations
from app.ingestion.archive_limits import precheck
from app.ingestion.chunker import chunk
from app.ingestion.embedder import Embedder, expected_model_id
from app.ingestion.embedding_input import prepare_embedding_input
from app.ingestion.embedding_service import EmbeddingClient, EmbeddingService, listen
from app.ingestion.reader import DocumentReader, ParsedDocument, ReadError, ReadLimits
from app.ingestion.reader_process import (
    OFFLINE_ENVIRONMENT,
    ReaderCrashed,
    ReaderFactory,
    ReaderFailed,
    _install_network_guard,
    decode_reply,
    encode_parsed,
)
from app.ingestion.rerank_service import RerankClient
from app.ingestion.worker import TICK_SECONDS, Runner, Worker
from app.schemas.documents import MediaType
from app.services.storage import OriginalStore
from tests.conftest import TEST_BASE_URL, TEST_OLLAMA_BASE_URL, libpq_url
from tests.evaluations.capture import LIVE_LEVEL, TRACING_DISABLED, clear_tracing_cache
from tests.evaluations.dataset import (
    BACKEND_DIR,
    Dataset,
    DocumentSpec,
    DriveFile,
    ResolvedModelRules,
)
from tests.evaluations.dataset import World as WorldSpec
from tests.evaluations.execution import (
    CampaignRefused,
    DocumentToRead,
    IndexState,
    ReadingKind,
    campaign_database_guard,
    expected_database,
)
from tests.factories import MEDIA_TYPES_BY_EXTENSION
from tests.fakes.catalog import TEST_KEYS
from tests.fakes.embedder import FakeEmbedder
from tests.fakes.google import CLIENT_ID, CLIENT_SECRET
from tests.ingestion.conftest import WorkerSession

# --- Cache of the readings and the vectors (T032) -------------------------------------------------

DEFAULT_CACHE_DIR: Final = DATA_DIR / "evaluations" / "cache"
READING_DIR: Final = "reading"
VECTORS_DIR: Final = "vectors"
# What makes a reading: the reader's packages, its artefacts and its code (plan « Clé d'index »).
READER_PACKAGES: Final = ("docling", "docling-core")
READER_CODE: Final = ("app/ingestion/docling_reader.py", "app/ingestion/reader.py")
CHUNKING_CODE: Final = ("app/ingestion/chunker.py", "app/ingestion/sentences.py")


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def text_digest(text: str) -> str:
    return sha256_hex(text.encode("utf-8"))


def file_digest(path: Path) -> str:
    return sha256_hex(Path(path).read_bytes())


def _canonical(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode(
        "utf-8"
    )


def _write_atomic(path: Path, data: bytes) -> None:
    """Write `data` to `path` whole or not at all (a campaign interrupted mid-write leaves no
    truncated entry: the next one would replay it)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(f".{path.name}.{os.getpid()}.part")
    partial.write_bytes(data)
    os.replace(partial, path)


class CacheCorrupt(ValueError):
    """An entry of the cache cannot be read back: it is never used (`clean --cache`)."""


class IndexCache:
    """The cache of a campaign's costly results, addressed by content, under `root`:

    - `reading/<reader[:16]>/<file sha256>.json`: the reading, as the reading child sends it
      (`encode_parsed`, or a reading error), replayed by `decode_reply`; beside it, `.seconds.json`
      holds the duration of the real reading (the durations of a replayed reading are those of the
      last real one, plan « Fidélité », point 7);
    - `vectors/<sha256(model id)[:16]>/<text sha256[:2]>/<text sha256>.json`: a vector.

    Nothing is created before the first write. The default root is `data/evaluations/cache/`
    (git-ignored); the tests always give a folder of `tmp_path`."""

    def __init__(self, root: Path = DEFAULT_CACHE_DIR) -> None:
        self.root = Path(root)

    # readings

    def _reading_path(self, reader: str, digest: str) -> Path:
        return self.root / READING_DIR / reader[:16] / f"{digest}.json"

    def reading(self, reader: str, digest: str) -> ParsedDocument | ReadError | None:
        """The reading of the file whose SHA-256 is `digest` by the reader `reader` (its
        fingerprint); None when it is not in the cache."""
        path = self._reading_path(reader, digest)
        if not path.is_file():
            return None
        try:
            answer, _ = decode_reply(path.read_bytes())
        except ReaderCrashed:
            raise CacheCorrupt(f"Lecture illisible dans le cache ({path.name}).") from None
        if isinstance(answer, ReaderFailed):  # never written: not a reading
            raise CacheCorrupt(f"Lecture illisible dans le cache ({path.name}).")
        return answer

    def put_reading(
        self,
        reader: str,
        digest: str,
        result: ParsedDocument | ReadError,
        *,
        seconds: float | None = None,
    ) -> None:
        if isinstance(result, ParsedDocument):
            data = encode_parsed(result, 0)
        else:
            # The child's answer for a reading error (`reader_process._serve_one`).
            data = _canonical(
                {"kind": "read_error", "reason": result.reason, "blocked_connections": 0}
            )
        path = self._reading_path(reader, digest)
        _write_atomic(path, data)
        if seconds is not None:
            _write_atomic(path.with_suffix(".seconds.json"), _canonical({"seconds": seconds}))

    def reading_seconds(self, reader: str, digest: str) -> float | None:
        path = self._reading_path(reader, digest).with_suffix(".seconds.json")
        if not path.is_file():
            return None
        seconds = json.loads(path.read_text(encoding="utf-8")).get("seconds")
        return float(seconds) if isinstance(seconds, int | float) else None

    # vectors

    def _vector_path(self, model_id: str, text: str) -> Path:
        digest = text_digest(text)
        model = sha256_hex(model_id.encode("utf-8"))[:16]
        return self.root / VECTORS_DIR / model / digest[:2] / f"{digest}.json"

    def has_vector(self, model_id: str, text: str) -> bool:
        return self._vector_path(model_id, text).is_file()

    def vector(self, model_id: str, text: str) -> list[float] | None:
        path = self._vector_path(model_id, text)
        if not path.is_file():
            return None
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            raise CacheCorrupt(f"Vecteur illisible dans le cache ({path.name}).") from None
        if not isinstance(value, list) or not all(
            isinstance(x, int | float) and not isinstance(x, bool) and math.isfinite(x)
            for x in value
        ):
            raise CacheCorrupt(f"Vecteur illisible dans le cache ({path.name}).")
        return [float(x) for x in value]

    def put_vector(self, model_id: str, text: str, vector: Sequence[float]) -> None:
        _write_atomic(self._vector_path(model_id, text), _canonical([float(x) for x in vector]))


# --- The corpus, the reader, the chunking: the index key (T032) ---------------------------------


@dataclass(frozen=True)
class CorpusFile:
    """A file of the corpus as the index sees it: its name (how the dataset designates it), its
    path, its media type (from its extension, as the upload checks it), how long it takes to read
    (`kind`) and its pages (PDF; 1 otherwise). `exported`: the export of a native file of the
    fake Drive, read without its annotations (spec 006, FR-34)."""

    file: str
    path: Path
    media_type: MediaType
    kind: ReadingKind
    pages: int = 1
    exported: bool = False


def _pdf_pages(path: Path) -> int:
    try:
        document = pypdfium2.PdfDocument(path)
    except Exception:  # protected or unreadable: refused before any reading
        return 1
    try:
        return max(1, len(document))
    finally:
        document.close()


def corpus_file(dataset: Dataset, document: DocumentSpec) -> CorpusFile:
    path = dataset.path_of(document)
    extension = PurePosixPath(document.file).suffix.lower()
    media_type = cast(MediaType, MEDIA_TYPES_BY_EXTENSION[extension])
    if document.ocr:
        kind: ReadingKind = "scan"
    elif media_type == "pdf":
        kind = "text_pdf"
    else:
        kind = "other"
    pages = _pdf_pages(path) if media_type == "pdf" else 1
    return CorpusFile(document.id, path, media_type, kind, pages)


def drive_corpus_file(dataset: Dataset, file: DriveFile) -> CorpusFile:
    path = dataset.path_of(file)
    media_type = cast(MediaType, MEDIA_TYPES_BY_EXTENSION[path.suffix.lower()])
    kind: ReadingKind = "text_pdf" if media_type == "pdf" else "other"
    pages = _pdf_pages(path) if media_type == "pdf" else 1
    return CorpusFile(file.id, path, media_type, kind, pages, exported=file.kind != "file")


def document_names(dataset: Dataset) -> dict[str, str]:
    """Spec 011, T014: the name each corpus file gets in Forge ({file: name}): the name of its
    upload, or its name in the fake Drive (a native file has no extension). The contextual
    vectors carry it."""
    drive = dataset.world.drive
    names = {document.id: document.upload_name for document in dataset.world.documents}
    names |= {file.id: file.name for file in (drive.mounted_files if drive else ())}
    return names


def corpus_files(dataset: Dataset) -> tuple[CorpusFile, ...]:
    """Every document of the dataset's world, in the order of `world.toml`, then the files of the
    mounted folders of its fake Drive (spec 006): what a campaign reads."""
    drive = dataset.world.drive
    return (
        *(corpus_file(dataset, document) for document in dataset.world.documents),
        *(drive_corpus_file(dataset, file) for file in (drive.mounted_files if drive else ())),
    )


@functools.lru_cache(maxsize=128)
def _cleaned_digest(content: bytes) -> str:
    return sha256_hex(ooxml_annotations.strip(content))


def reading_digest(
    path: Path, media_type: MediaType, limits: ReadLimits, *, exported: bool = False
) -> str:
    """What a reading is cached under: the SHA-256 of the content the reader is given. For an
    export, the content without its annotations, as `checked_read` leaves it: the reading of the
    same file with its comments is another entry. The prechecks come first (`ReadError`), as in the
    reading child: a package they refuse is never opened to be cleaned."""
    if not exported:
        return file_digest(path)
    precheck(path, media_type, limits)
    return _cleaned_digest(Path(path).read_bytes())


def corpus_digests(files: Iterable[CorpusFile], limits: ReadLimits | None = None) -> dict[str, str]:
    """{file: SHA-256 of the content its reader is given}; `limits`: those of the prechecks, which
    an export needs (`reading_digest`)."""
    digests = {}
    for file in files:
        if not file.exported:
            digests[file.file] = file_digest(file.path)
            continue
        if limits is None:
            raise ValueError(f"{file.file} is an export: its prechecks need the reading limits")
        digests[file.file] = reading_digest(file.path, file.media_type, limits, exported=True)
    return digests


def code_digests(names: Iterable[str]) -> dict[str, str]:
    """{path relative to `backend/`: SHA-256 of the file}."""
    return {name: file_digest(BACKEND_DIR / name) for name in names}


def _installed(package: str) -> str:
    try:
        return importlib.metadata.version(package)
    except importlib.metadata.PackageNotFoundError:
        return "absent"


def reader_identity(
    settings: Settings,
    *,
    versions: Mapping[str, str] | None = None,
    code: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """What makes a reading (plan « Clé d'index »): the version of Docling (and of `docling-core`,
    which maps its document to blocks), read in the package metadata (nothing imported); the
    revisions of its artefacts; the reading limits of `Settings`; the SHA-256 of the reader's
    code. `versions` and `code` replace the measured values (tests)."""
    return {
        "packages": dict(versions)
        if versions is not None
        else {package: _installed(package) for package in READER_PACKAGES},
        "artifacts": {
            "heron": local_models.HERON_REVISION,
            "tableformer": local_models.TABLEFORMER_FOLDER,
            "rapidocr": list(local_models.RAPIDOCR_MODELS),
        },
        "limits": asdict(ReadLimits.from_settings(settings)),
        "code": dict(code) if code is not None else code_digests(READER_CODE),
    }


def reader_fingerprint(
    settings: Settings,
    *,
    versions: Mapping[str, str] | None = None,
    code: Mapping[str, str] | None = None,
) -> str:
    """The SHA-256 of `reader_identity`: a reading is cached under it."""
    return sha256_hex(_canonical(reader_identity(settings, versions=versions, code=code)))


class TokenCount(Protocol):
    """A token counter that can include the model's special tokens (bge-m3's `TokenCounter`,
    `FakeEmbedder.count_tokens`): the contextual input is bounded with them (spec 011)."""

    def __call__(self, text: str, *, add_special_tokens: bool = False) -> int: ...


@dataclass(frozen=True)
class Chunking:
    """What makes the passages of a reading: `CHUNK_MAX_TOKENS`, `CHUNK_OVERLAP_TOKENS` and the
    SHA-256 of the chunker's code ({file: digest}, sorted)."""

    max_tokens: int
    overlap_tokens: int
    code: tuple[tuple[str, str], ...]

    @classmethod
    def of(cls, settings: Settings, *, code: Mapping[str, str] | None = None) -> "Chunking":
        digests = dict(code) if code is not None else code_digests(CHUNKING_CODE)
        return cls(
            settings.chunk_max_tokens, settings.chunk_overlap_tokens, tuple(sorted(digests.items()))
        )

    @property
    def code_files(self) -> tuple[str, ...]:
        return tuple(name for name, _ in self.code)


def index_key(
    *,
    corpus: Mapping[str, str],
    reader: str,
    chunking: Chunking,
    embedding_model: str,
    embedding_input_policy: EmbeddingInputPolicy = "raw-v1",
    document_names: Mapping[str, str] | None = None,
) -> str:
    """FR-40, AC-37: the fingerprint of an index: the SHA-256 of each corpus file ({file:
    digest}), the reader's fingerprint, the chunking, and the embedding model with its revision
    (`EMBEDDING_MODEL@EMBEDDING_MODEL_REVISION`). It enters the confirmation code.

    Spec 011, T014: under `raw-v1` the key is the historical one (the indexes of spec 007 stay
    valid); under `context-v1` it also holds the policy and the effective name of each document
    ({file: name}), which enter its vectors."""
    fields: dict[str, Any] = {
        "corpus": dict(sorted(corpus.items())),
        "reader": reader,
        "chunking": asdict(chunking),
        "embedding_model": embedding_model,
    }
    if embedding_input_policy != "raw-v1":
        if document_names is None:
            raise ValueError("the contextual index needs the effective names of the documents")
        fields["embedding_input_policy"] = embedding_input_policy
        fields["document_names"] = dict(sorted(document_names.items()))
    return sha256_hex(_canonical(fields))


def index_state(
    cache: IndexCache,
    files: Sequence[CorpusFile],
    *,
    reader: str,
    chunking: Chunking,
    embedding_model: str,
    count_tokens: Callable[[str], int],
    limits: ReadLimits,
    queries: Iterable[str] = (),
    embedding_input_policy: EmbeddingInputPolicy = "raw-v1",
    document_names: Mapping[str, str] | None = None,
    count_input_tokens: Callable[[str], int] | None = None,
) -> IndexState:
    """What phase A must compute (FR-38, FR-40), computed before the announcement and without
    indexing anything: a file refused by the prechecks (`archive_limits.precheck`: a protected
    PDF…) needs no reading, the worker refuses it the same way; a file whose reading is not in the
    cache is to read; each reading in the cache is cut by the real `chunker.chunk` and each
    passage whose vector is missing (one per distinct text) is to embed, as is each question of
    `queries` whose vector is missing. Nothing to compute: the index is reused.

    Spec 011, T014: a passage's vector is looked up under the exact input the worker embeds,
    prepared by `prepare_embedding_input` with the policy, the document's effective name
    (`document_names`) and `count_input_tokens` (special tokens included)."""
    contextual = embedding_input_policy != "raw-v1"
    if contextual and (document_names is None or count_input_tokens is None):
        raise ValueError("the contextual index needs the names and the input token counter")
    to_read: list[DocumentToRead] = []
    missing: set[str] = set()
    passages = 0
    for file in files:
        try:
            precheck(file.path, file.media_type, limits)
        except ReadError:
            continue
        digest = reading_digest(file.path, file.media_type, limits, exported=file.exported)
        reading = cache.reading(reader, digest)
        if reading is None:
            to_read.append(DocumentToRead(file.file, file.kind, file.pages))
            continue
        if isinstance(reading, ReadError) or reading.page_count > limits.max_pages:
            continue
        drafts = chunk(
            reading,
            count_tokens,
            max_tokens=chunking.max_tokens,
            overlap_tokens=chunking.overlap_tokens,
        )
        if contextual:
            assert document_names is not None and count_input_tokens is not None
            inputs = [
                prepare_embedding_input(
                    embedding_input_policy,
                    document_names[file.file],
                    d.heading_path,
                    d.text,
                    count_input_tokens,
                ).text
                for d in drafts
            ]
        else:
            inputs = [d.text for d in drafts]
        passages += len(inputs)
        missing.update(text for text in inputs if not cache.has_vector(embedding_model, text))
    missing.update(q for q in queries if not cache.has_vector(embedding_model, q))
    return IndexState(
        documents_to_read=tuple(to_read), passages_to_embed=len(missing), passages=passages
    )


# --- Effective settings of a campaign (T033) ------------------------------------------------------

# Plan « Fidélité au système réel », point 1: the closed list of what a campaign changes in the
# settings of `.env`, to isolate itself; nothing else (`test_campaign_settings_differ_only_…`).
ISOLATION_OVERRIDES: Final = frozenset(
    {
        "database_url",  # `forge_eval` (`forge_test` at level 1), as `forge_app`
        "database_worker_url",  # the same database, as `forge_worker`
        "originals_dir",  # the campaign's temporary folder (`temporary_originals`)
        "staging_dir",
        "google_client_id",  # the fake Google of the tests: the people sign in without Google
        "google_client_secret",
        "oidc_redirect_uri",
        "app_base_url",
        "cookie_secure",  # the test client speaks https
        "embedding_service_host",  # the campaign's own service (`embedding_service_child`)
        "embedding_service_port",
        "embedding_service_key",
        "rerank_enabled",  # the existing diagnostic measures the hybrid ranking
        "drive_token_encryption_key",  # the fake Drive (`CampaignDriveAccess`), never Google
        "drive_oauth_redirect_uri",
        "organization_monthly_cap_usd",  # `SPENDING_CAPS`: only its own cap stops a campaign
        "platform_monthly_cap_usd",
    }
)
# Spec 013: the highest caps the settings take. The limits of the organizations are raised with the
# world (`campaign.level1_personas`).
SPENDING_CAPS: Final[dict[str, Any]] = {
    "organization_monthly_cap_usd": 1_000_000,
    "platform_monthly_cap_usd": 1_000_000,
}
# Below level 3 no real chat model is built: the providers are those of the tests, recognizable
# fake keys and a loopback Ollama URL (`settings_for_tests`), whatever `.env` holds.
TEST_PROVIDER_OVERRIDES: Final = frozenset({*TEST_KEYS, "ollama_base_url"})


@dataclass(frozen=True)
class LocalServiceAddress:
    """Where a campaign's local model service listens, with an ephemeral key."""

    host: str
    port: int
    key: SecretStr


class EmbeddingServiceAddress(LocalServiceAddress):
    def overrides(self) -> dict[str, Any]:
        return {
            "embedding_service_host": self.host,
            "embedding_service_port": self.port,
            "embedding_service_key": self.key,
        }


@dataclass(frozen=True)
class CampaignDriveAccess:
    """What makes Drive available to a campaign with a fake Drive (spec 006): a key drawn for this
    campaign, which encrypts the fake refresh tokens, and the redirect URI of the test origin. In
    memory only: never written, never in a report nor a log (a `SecretStr`)."""

    key: SecretStr

    @classmethod
    def drawn(cls) -> "CampaignDriveAccess":
        return cls(SecretStr(Fernet.generate_key().decode("ascii")))

    def overrides(self) -> dict[str, Any]:
        return {
            "drive_token_encryption_key": self.key,
            "drive_oauth_redirect_uri": f"{TEST_BASE_URL}/api/drive/callback",
        }


def campaign_settings(
    level: int,
    base: Settings,
    *,
    urls: Mapping[str, str],
    originals: Path,
    service: EmbeddingServiceAddress | None = None,
    drive: CampaignDriveAccess | None = None,
) -> Settings:
    """FR-10: the settings of a campaign of `level`: `base` (`Settings()` at levels 2 and 3, the
    tests' settings at level 1) plus the isolation overrides only: the database URLs of `urls`
    (`TEST_DATABASE_URL`, `TEST_DATABASE_WORKER_URL`; refused by the database guard unless they
    name the database of the level), the folders under `originals`, the fake Google, https,
    the caps of the spending (`SPENDING_CAPS`), the address and key of `service` and, below level
    3, the test providers. Drive is available with `drive` only: the user's own key and redirect
    URI never serve a campaign. Validated again as `Settings` (a key too short is refused)."""
    expected_database(level)
    used = {var: urls.get(var, "") for var in ("TEST_DATABASE_URL", "TEST_DATABASE_WORKER_URL")}
    campaign_database_guard(level, used)
    overrides: dict[str, Any] = {
        "database_url": used["TEST_DATABASE_URL"],
        "database_worker_url": used["TEST_DATABASE_WORKER_URL"],
        "originals_dir": Path(originals) / "originals",
        "staging_dir": Path(originals) / "staging",
        "google_client_id": CLIENT_ID,
        "google_client_secret": SecretStr(CLIENT_SECRET),
        "oidc_redirect_uri": f"{TEST_BASE_URL}/api/auth/callback",
        "app_base_url": TEST_BASE_URL,
        "cookie_secure": True,
        "rerank_enabled": False,
        "drive_token_encryption_key": None,
        "drive_oauth_redirect_uri": None,
        **SPENDING_CAPS,
    }
    if drive is not None:
        overrides |= drive.overrides()
    if service is not None:
        overrides |= service.overrides()
    if level != LIVE_LEVEL:
        overrides |= {name: SecretStr(key) for name, key in TEST_KEYS.items()}
        overrides["ollama_base_url"] = TEST_OLLAMA_BASE_URL
    assert overrides.keys() <= ISOLATION_OVERRIDES | TEST_PROVIDER_OVERRIDES
    # Every field is given, so neither the environment nor a `.env` file can override one; no
    # `.env` is read here (`_env_file=None`, as `settings_for_tests` does).
    values = base.model_dump() | overrides
    return Settings(_env_file=None, **values)  # type: ignore[call-arg]  # pydantic-settings


@contextmanager
def campaign_environment() -> Iterator[None]:
    """FR-26, FR-48: LangSmith tracing off in this process for the whole campaign (it would send
    the passages out), whatever the shell or `.env` says (`LANGSMITH_TRACING=false` and its legacy
    names); the children started meanwhile inherit it. Restored afterwards."""
    try:
        with pytest.MonkeyPatch.context() as patch:
            for variable, value in TRACING_DISABLED.items():
                patch.setenv(variable, value)
            clear_tracing_cache()
            yield
    finally:
        clear_tracing_cache()  # the restored environment is read again


# --- The campaign's world, through the API (T033) -------------------------------------------------


class CampaignWorldError(CampaignRefused):
    """A route refused a step of the campaign's world: the step, the status and the error code,
    never a content."""


def _expect(response: Any, status: int, step: str) -> Any:
    """The JSON of `response` (an `httpx` response of the test client) if its status is `status`."""
    if response.status_code != status:
        code = None
        try:
            body = response.json()
            code = body.get("code") if isinstance(body, dict) else None
        except ValueError:
            pass
        raise CampaignWorldError(
            f"Monde de la campagne : {step} refusé (statut {response.status_code}, code {code})."
        )
    return response.json() if response.content else None


@dataclass(frozen=True)
class CampaignWorld:
    """What the campaign built: the id of each base by name, the model rules by organization."""

    bases: Mapping[str, UUID]
    rules: Mapping[str, ResolvedModelRules]


def build_campaign_world(
    world_spec: WorldSpec, clients: Mapping[str, TestClient], *, models: Sequence[ModelEntry]
) -> CampaignWorld:
    """FR-27 (plan « Monde fictif »): complete the `kb_world` of spec 004 into the world of
    `world.toml`, through the public routes only, as its people would: each base is created by its
    first member if it does not exist yet (`POST /api/knowledge-bases`), then that member adds the
    others with their role (`POST /api/knowledge-bases/{id}/members`); each organization's owner
    sets its model rules for the campaign's `models` (`PUT /api/organization/models`). `clients`
    holds a signed-in browser per person of `world.toml`, its organization active. What already
    holds is left as it is; a base of another level, or a member with another role, is an error."""
    missing = [person.id for person in world_spec.persons if person.id not in clients]
    if missing:
        raise CampaignWorldError(f"Monde de la campagne : personnes sans session ({missing}).")
    emails = {
        person: _expect(client.get("/api/auth/session"), 200, "lecture de la session")["user"][
            "email"
        ]
        for person, client in clients.items()
    }
    bases: dict[str, UUID] = {}
    for base in world_spec.bases:
        creator = clients[base.members[0][0]]
        step = f"base « {base.name} »"
        visible = _expect(creator.get("/api/knowledge-bases"), 200, f"{step} : liste")
        found = next((kb for kb in visible if kb["name"] == base.name), None)
        if found is None:
            found = _expect(
                creator.post("/api/knowledge-bases", json={"name": base.name, "level": base.level}),
                201,
                f"{step} : création",
            )
        elif found["level"] != base.level:
            raise CampaignWorldError(
                f"Monde de la campagne : {step} de niveau {found['level']}, {base.level} attendu."
            )
        kb_id = UUID(found["id"])
        path = f"/api/knowledge-bases/{kb_id}/members"
        roles = {
            m["email"]: m["role"] for m in _expect(creator.get(path), 200, f"{step} : membres")
        }
        for person, role in base.members:
            current = roles.get(emails[person])
            if current is None:
                body = {"email": emails[person], "role": role}
                _expect(creator.post(path, json=body), 201, f"{step} : ajout de {person}")
            elif current != role:
                raise CampaignWorldError(
                    f"Monde de la campagne : {step} : {person} a le rôle {current}, {role} attendu."
                )
        bases[base.name] = kb_id
    rules: dict[str, ResolvedModelRules] = {}
    for rule in world_spec.model_rules:
        resolved = rule.resolve(models)
        owner = clients[rule.set_by]
        step = f"règles de modèles de {rule.organization}"
        current = _expect(owner.get("/api/organization/models"), 200, f"{step} : lecture")
        now = (
            sorted(m["id"] for m in current["models"] if m["allowed"]),
            current["default_model_id"],
            sorted(m["id"] for m in current["models"] if m["confidential"]),
        )
        if now != (sorted(resolved.allowed), resolved.default, sorted(resolved.confidential)):
            body = {
                "allowed_model_ids": list(resolved.allowed),
                "default_model_id": resolved.default,
                "confidential_model_ids": list(resolved.confidential),
            }
            _expect(owner.put("/api/organization/models", json=body), 200, step)
        rules[rule.organization] = resolved
    return CampaignWorld(bases, rules)


# --- The worker of the campaign (T034) ------------------------------------------------------------


@contextmanager
def campaign_worker(
    level: int,
    settings: Settings,
    *,
    store: OriginalStore,
    reader: DocumentReader | ReaderFactory,
    embedder: Embedder,
    clock: Clock,
    poll_seconds: float | None = None,
    tick_seconds: float = TICK_SECONDS,
    drive_transport: httpx.AsyncBaseTransport | None = None,
) -> Iterator[WorkerSession]:
    """FR-10, FR-40: the production `Worker`, on the campaign's database as `forge_worker`
    (`settings.database_worker_url`, refused by the database guard unless it names the database of
    `level`), with the campaign's settings (chunking of `.env`), its originals (`store`), and the
    reader and embedder given: `CachedReader` (run in a thread of this process) and
    `CachedEmbedder` when phase A is replayed; a `ReaderFactory` (the Docling child, `spawn`) for
    a real reading. Driven step by step (`until_idle`); closed at the end (its reading child, if
    any, stopped; its engine disposed). `drive_transport`: the fake Drive (spec 006), without which
    a worker that has Drive available is refused: it would ask Google."""
    if settings.drive_available() and drive_transport is None:
        raise CampaignRefused(
            "Worker de la campagne refusé : Drive est disponible sans le faux Drive."
        )
    url = settings.database_worker_url or ""
    campaign_database_guard(level, {"DATABASE_WORKER_URL": url})
    runner: Runner = "process" if isinstance(reader, ReaderFactory) else "inline"
    with asyncio.Runner(loop_factory=selector_loop_factory) as loop:

        async def build() -> Worker:
            engine = create_engine(
                settings.model_copy(update={"database_url": url}), poolclass=NullPool
            )
            return Worker(
                engine=engine,
                store=store,
                reader=reader,
                embedder=embedder,
                settings=settings,
                clock=clock,
                runner=runner,
                poll_seconds=poll_seconds,
                tick_seconds=tick_seconds,
                drive_transport=drive_transport,
            )

        worker = loop.run(build())
        try:
            yield WorkerSession(loop, worker)
        finally:
            loop.run(worker.aclose())
            loop.run(worker.engine.dispose())


# --- The embedding service in a child process (T034) ----------------------------------------------

EMBEDDING_SERVICE_TARGET: Final = "tests.evaluations.chain:real_embedding_service"
FAKE_EMBEDDING_SERVICE_TARGET: Final = "tests.evaluations.chain:fake_embedding_service"
RERANK_SERVICE_TARGET: Final = "app.ingestion.rerank_service:main"
SERVICE_KEY_BYTES: Final = 48  # `token_urlsafe(48)`: 64 characters
SERVICE_READY_SECONDS: Final = 300.0  # bge-m3 loads in ≈ 25 s on the workstation (spec 004)
SERVICE_POLL_SECONDS: Final = 0.2
SERVICE_STOP_SECONDS: Final = 5.0
_TARGET: Final = re.compile(r"^[A-Za-z_][\w.]*:[A-Za-z_]\w*$")


def real_embedding_service(settings: Settings) -> int:
    """Levels 2 and 3: the real service, `python -m app.ingestion.embedding_service` with the
    campaign's settings (its port and key); it loads bge-m3, in the child only."""
    from app.ingestion import embedding_service

    return embedding_service.main(settings)


def fake_embedding_service(settings: Settings) -> int:
    """Level 1: the real `EmbeddingService` (challenge, bounded JSON) on a `FakeEmbedder` serving
    the expected model id, until the child is killed."""
    key = settings.embedding_service_key
    if key is None:
        return 1
    embedder = FakeEmbedder(model_id=expected_model_id(settings))
    listener = listen(settings.embedding_service_host, settings.embedding_service_port)
    service = EmbeddingService(embedder, key.get_secret_value().encode("utf-8"), listener).start()
    while service.running:
        time.sleep(SERVICE_POLL_SECONDS)
    return 0


def _probe_guard() -> bool:
    """Whether a connection attempt is refused by the guard (the discard port of the loopback)."""
    try:
        socket.create_connection(("127.0.0.1", 9), timeout=0.5).close()
    except ConnectionRefusedError as refused:
        return type(refused).__name__ == "NetworkBlocked"
    except OSError:
        return False
    return False


def _service_child_main(target: str, settings: Settings, status: Any) -> None:
    """Entry point of the service child: offline variables, LangSmith off and the reading child's
    network guard first, then a status for the parent (no key, no text), then the target."""
    os.environ.update(OFFLINE_ENVIRONMENT)
    os.environ.update(TRACING_DISABLED)
    _install_network_guard()
    import socket as guarded

    report = {
        "network_guarded": bool(getattr(guarded.socket.connect, "forge_network_guard", False)),
        "connection_refused": _probe_guard(),
        "offline": {name: os.environ.get(name) for name in OFFLINE_ENVIRONMENT},
        "tracing": {name: os.environ.get(name) for name in TRACING_DISABLED},
    }
    status.send_bytes(json.dumps(report).encode("utf-8"))
    status.close()
    module_name, function_name = target.split(":")
    function = getattr(importlib.import_module(module_name), function_name)
    try:
        code = function(settings)
    except KeyboardInterrupt:
        code = 0
    sys.exit(code)


def free_loopback_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


class LocalServiceChild[Address: LocalServiceAddress]:
    """The campaign's local service while it runs: its address and key, its process id, what
    its child reported once guarded (`status`), its exit code once killed."""

    def __init__(self, process: Any, address: Address) -> None:
        self._process = process
        self.address = address
        self.pid = int(process.pid)
        self.status: dict[str, Any] = {}
        self.exitcode: int | None = None

    @property
    def running(self) -> bool:
        return self.exitcode is None and bool(self._process.is_alive())

    def kill(self) -> None:
        """`terminate`, then `kill` (both `TerminateProcess` under Windows): the memory of the
        model goes back to the system (R4)."""
        if self.exitcode is not None:
            return
        if self._process.is_alive():
            self._process.terminate()
            self._process.join(SERVICE_STOP_SECONDS)
        if self._process.is_alive():
            self._process.kill()
            self._process.join()
        self.exitcode = self._process.exitcode
        self._process.close()


class ServiceFailed(CampaignRefused):
    """A local model service for the campaign did not start."""


@contextmanager
def embedding_service_child(
    target: str,
    settings: Settings,
    *,
    ready_timeout: float = SERVICE_READY_SECONDS,
) -> Iterator[LocalServiceChild[EmbeddingServiceAddress]]:
    """Plan « Réutilisation de l'index », phase A: the embedding service of `target`
    (`"module:function"`, called with the campaign's settings) in a `spawn` child, on a free port
    of the loopback, with a key drawn here (`secrets`, never `.env`'s; it crosses the pipe of
    `spawn`, never a command line nor a file). Yields once the service answers the challenge
    (`EmbeddingClient.available`); the child is killed when the block ends, error or not."""
    key = secrets.token_urlsafe(SERVICE_KEY_BYTES)
    assert len(key) >= EMBEDDING_SERVICE_KEY_MIN_LENGTH
    address = EmbeddingServiceAddress("127.0.0.1", free_loopback_port(), SecretStr(key))
    served = settings.model_copy(update=address.overrides())
    with _local_service_child(
        target,
        served,
        address,
        available=EmbeddingClient(served).available,
        name="embeddings",
        description="d'embeddings",
        ready_timeout=ready_timeout,
    ) as child:
        yield child


@contextmanager
def rerank_service_child(
    settings: Settings,
    *,
    target: str = RERANK_SERVICE_TARGET,
    ready_timeout: float = SERVICE_READY_SECONDS,
) -> Iterator[RerankClient]:
    """Keep the pinned reranker in one offline child with its own loopback port and key."""
    address = LocalServiceAddress(
        "127.0.0.1", free_loopback_port(), SecretStr(secrets.token_urlsafe(SERVICE_KEY_BYTES))
    )
    served = settings.model_copy(
        update={
            "rerank_enabled": True,
            "rerank_service_port": address.port,
            "rerank_service_key": address.key,
        }
    )
    probe = RerankClient(served.model_copy(update={"rerank_timeout_seconds": 1.0}))
    with (
        asyncio.Runner(loop_factory=selector_loop_factory) as loop,
        _local_service_child(
            target,
            served,
            address,
            available=lambda: loop.run(probe.available()),
            name="rerank",
            description="de reclassement",
            ready_timeout=ready_timeout,
        ),
    ):
        yield RerankClient(served)


@contextmanager
def _local_service_child[Address: LocalServiceAddress](
    target: str,
    settings: Settings,
    address: Address,
    *,
    available: Callable[[], bool],
    name: str,
    description: str,
    ready_timeout: float,
) -> Iterator[LocalServiceChild[Address]]:
    if not _TARGET.match(target):
        raise ValueError(f"a service target is 'package.module:function', got {target!r}")
    context = multiprocessing.get_context("spawn")
    status_end, child_end = context.Pipe(duplex=False)
    process = context.Process(
        target=_service_child_main,
        args=(target, settings, child_end),
        name=f"forge-eval-{name}",
        daemon=True,  # never outlives the campaign
    )
    process.start()
    child_end.close()
    child = LocalServiceChild(process, address)
    try:
        deadline = time.monotonic() + ready_timeout
        if not status_end.poll(ready_timeout):
            raise ServiceFailed(
                f"Le service {description} n'a pas démarré après {ready_timeout:g} s."
            )
        try:
            child.status = json.loads(status_end.recv_bytes(4096).decode("utf-8"))
        except EOFError:
            raise ServiceFailed(f"Le service {description} s'est arrêté au démarrage.") from None
        while not available():
            if not child.running:
                raise ServiceFailed(
                    f"Le service {description} de la campagne s'est arrêté au démarrage "
                    f"(code {process.exitcode})."
                )
            if time.monotonic() > deadline:
                raise ServiceFailed(
                    f"Le service {description} de la campagne ne répond pas après "
                    f"{ready_timeout:g} s."
                )
            time.sleep(SERVICE_POLL_SECONDS)
        yield child
    finally:
        status_end.close()
        child.kill()


# --- Lock, temporary originals, migration (T034) --------------------------------------------------

# A fixed key of the campaigns (signed 64-bit, as `pg_try_advisory_lock(bigint)` takes it); an
# advisory lock is scoped to its database: a campaign on `forge_eval` never blocks `forge_test`.
CAMPAIGN_LOCK_KEY: Final = int.from_bytes(
    hashlib.sha256(b"forge-evaluation-campaign").digest()[:8], "big", signed=True
)


@contextmanager
def campaign_lock(level: int, urls: Mapping[str, str]) -> Iterator[None]:
    """R11: a campaign holds `pg_try_advisory_lock` on a dedicated connection (as `forge_owner`,
    `TEST_DATABASE_OWNER_URL` of `urls`) for its whole duration. Taken: another campaign runs on
    this database, refused with a message. Released (and the connection closed) at the end; a
    process that dies releases it with its connection."""
    url = urls.get("TEST_DATABASE_OWNER_URL", "")
    campaign_database_guard(level, {"TEST_DATABASE_OWNER_URL": url})
    connection = psycopg.connect(libpq_url(url), connect_timeout=5, autocommit=True)
    try:
        row = connection.execute("SELECT pg_try_advisory_lock(%s)", (CAMPAIGN_LOCK_KEY,)).fetchone()
        if row is None or row[0] is not True:
            raise CampaignRefused(
                f"Une autre campagne tourne déjà sur la base « {expected_database(level)} » : "
                "attendez sa fin (une seule campagne à la fois par base)."
            )
        try:
            yield
        finally:
            connection.execute("SELECT pg_advisory_unlock(%s)", (CAMPAIGN_LOCK_KEY,))
    finally:
        connection.close()


ORIGINALS_PREFIX: Final = "forge-eval-"
REMOVE_ATTEMPTS: Final = 5
UNDER_DATA: Final = "Les originaux d'une campagne ne vont jamais sous data/ : dossier refusé."


@contextmanager
def temporary_originals(parent: Path | None = None) -> Iterator[Path]:
    """FR-12, ADR-0006 decision 6: a temporary folder for the campaign's originals
    (`tempfile.mkdtemp(prefix="forge-eval-")`, in the system's temporary folder unless `parent`
    is given), never under `data/` (refused before anything is created); removed at the end, even
    after an error (a file still in use under Windows is retried a few times)."""
    data = DATA_DIR.resolve()
    if parent is not None and Path(parent).resolve().is_relative_to(data):
        raise CampaignRefused(UNDER_DATA)
    folder = Path(tempfile.mkdtemp(prefix=ORIGINALS_PREFIX, dir=parent))
    try:
        if folder.resolve().is_relative_to(data):
            raise CampaignRefused(UNDER_DATA)
        yield folder
    finally:
        for attempt in range(REMOVE_ATTEMPTS):
            try:
                shutil.rmtree(folder)
                break
            except FileNotFoundError:
                break
            except OSError:
                if attempt == REMOVE_ATTEMPTS - 1:
                    raise
                time.sleep(0.2 * (attempt + 1))


def migrate_to_head(urls: Mapping[str, str], *, level: int) -> str:
    """Plan « Où tournent les campagnes »: migrate the campaign's database to `head` before each
    campaign, with Alembic as `forge_owner` (`TEST_DATABASE_OWNER_URL` of `urls`, refused by the
    database guard unless it names the database of `level`; never `DATABASE_OWNER_URL`). Returns
    the head revision, read back from `alembic_version`."""
    url = urls.get("TEST_DATABASE_OWNER_URL", "")
    campaign_database_guard(level, {"TEST_DATABASE_OWNER_URL": url})
    config = AlembicConfig(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))  # configparser escaping
    config.attributes["configure_logger"] = False  # keep the process's logging untouched
    alembic_command.upgrade(config, "head")
    head = ScriptDirectory.from_config(config).get_current_head()
    with psycopg.connect(libpq_url(url), connect_timeout=5) as connection:
        row = connection.execute("SELECT version_num FROM alembic_version").fetchone()
    if head is None or row is None or row[0] != head:
        raise CampaignRefused(
            f"La base « {expected_database(level)} » n'est pas à la dernière migration après "
            "`alembic upgrade head`."
        )
    return head
