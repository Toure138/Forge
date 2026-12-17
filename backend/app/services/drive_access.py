"""What a person may read of the Drive documents, now (spec 006, plan P12, « Recherche avec
intersection »; FR-35, FR-38 to FR-44, FR-57).

The search (`services/search.py`) only lets out the Drive passages that the rights copied from
Drive do not rule out for the reader (P11). Whether the reader may open each of these files NOW is
asked to Google, with the reader's own access token, never the holder's nor anybody else's:

- `open_reader` reads the person's OWN connection (personal RLS: their row only) and gets an
  access token of it. Without a usable connection, it tells why, and no Drive passage comes out.
- `LiveChecks` decides, for one question, which files the reader may read. The cache
  `drive_access_checks` first: a frank answer of Google (yes or no) serves
  `DRIVE_ACCESS_CACHE_SECONDS` to the same person, in the same organization, for the same
  connection (a new connection asks again). Otherwise Google is asked, `files.get` with the file's
  identifier only (FR-44), at most `MAX_PARALLEL_CHECKS` at a time; at most
  `DRIVE_MAX_CHECKS_PER_QUESTION` distinct files per question, in the order of the search; an
  answer counts only if it comes within `DRIVE_CHECK_BUDGET_SECONDS` of the injected clock from the
  first check, and the real wait is bounded by the same budget. Only « allowed » keeps a file:
  a refusal, an error, a late or missing answer, a file beyond the bound exclude it (FR-39), and
  only the frank answers are cached.
- No database connection is held while Google is asked: every read and write is a short
  transaction of its own (`organization_transaction`).

`readable_passages` is the search of a question (spec 006, plan « Vérification en direct et
remplacement »): the passages of the search, the Drive ones only once their file is allowed; the
passages of the other files are replaced by the next ones, in the order of the search, until `k`
passages or no candidate are left. A page of the search excludes, in the SQL, the files already
left out; once no other file may be checked, a last page keeps the allowed files only: at most
1 + `DRIVE_MAX_CHECKS_PER_QUESTION` + 1 searches per question. With the passages come the usage of
Drive (FR-57: counts only, for the usage log, never shown to the person) and the notice of FR-43,
which depends on the person's connection and on a mount in the bases of the question, never on
the question (FR-42, precision 3): an access token is asked whenever both hold.

Nothing of a file (name, path) ever reaches Google, a log or the person through these functions:
the log `access_checks` has counters and a duration only (FR-58).
"""

import asyncio
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Final, Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as upsert
from sqlalchemy.ext.asyncio import AsyncEngine

from app.auth.dependencies import Principal
from app.auth.users import normalize_email
from app.core.clock import Clock
from app.core.config import Settings
from app.core.errors import ApiError
from app.db import tables
from app.db.context import organization_transaction
from app.drive.client import AccessDecision, DriveClient, DriveError
from app.drive.log import log_event
from app.drive.tokens import ConnectionGone, ReconnectRequired
from app.schemas.audit import AuditDetailValue
from app.schemas.drive import DriveNotice
from app.services import drive_connections, search
from app.services.drive_connections import Connection, DriveConnections

MAX_PARALLEL_CHECKS: Final = 4

# Why a person has no Drive document now (`open_reader`).
NoReader = Literal["not_connected", "reconnect_required", "unavailable", "unreachable"]
# The state of the person's connection, in the usage log (FR-57).
ConnectionUse = Literal["usable", "not_connected", "reconnect_required", "unavailable"]
_NOTICES: Final[dict[NoReader, DriveNotice]] = {
    "not_connected": "drive_not_connected",
    "reconnect_required": "drive_reconnect_required",
    "unavailable": "drive_unavailable",
    "unreachable": "drive_unreachable",
}

_checks = tables.drive_access_checks


@dataclass(frozen=True)
class Reader:
    """A person who may have Drive documents now: their connection, its address and a client on
    their own access token."""

    principal: Principal
    organization_id: UUID
    connection_id: UUID
    email: str = field(repr=False)
    client: DriveClient = field(repr=False)

    @property
    def drive(self) -> search.DriveReader:
        return search.DriveReader(self.email)


async def own_connection(
    engine: AsyncEngine, principal: Principal, organization_id: UUID
) -> Connection | None:
    """The person's own Drive connection, read on their own row (personal RLS)."""
    async with organization_transaction(engine, principal, organization_id) as db:
        return await drive_connections.read_mine(db)


async def open_reader(
    engine: AsyncEngine,
    drive: DriveConnections | None,
    principal: Principal,
    organization_id: UUID,
) -> Reader | NoReader:
    """The reader of a question, or why they have no Drive document now."""
    if drive is None or not drive.available:
        return "unavailable"
    connection = await own_connection(engine, principal, organization_id)
    return await reader_of(drive, principal, organization_id, connection)


async def reader_of(
    drive: DriveConnections,
    principal: Principal,
    organization_id: UUID,
    connection: Connection | None,
) -> Reader | NoReader:
    """`connection`, read by the person for themselves, with an access token of it. No connection
    is held: Google may be asked for the token."""
    if connection is None:
        return "not_connected"
    if connection.status != "connected":
        return "reconnect_required"
    try:
        token = await drive.access_token(principal, connection)
    except ReconnectRequired:
        return "reconnect_required"
    except ConnectionGone:  # disconnected meanwhile
        return "not_connected"
    except DriveError:
        return "unreachable"
    except ApiError:  # `drive_unavailable`: no key to read the stored token
        return "unavailable"
    client = drive.client_for(token, user_id=principal.user_id, organization_id=organization_id)
    email = normalize_email(connection.google_email)
    return Reader(principal, organization_id, connection.connection_id, email, client)


class LiveChecks:
    """The live checks of ONE question (module docstring). `check` may be called once per page
    of the search: the bounds hold for the whole question, and a file keeps its decision."""

    def __init__(
        self, engine: AsyncEngine, reader: Reader, *, settings: Settings, clock: Clock
    ) -> None:
        self._engine = engine
        self._reader = reader
        self._clock = clock
        self._cache = timedelta(seconds=settings.drive_access_cache_seconds)
        self._max_checks = settings.drive_max_checks_per_question
        self._budget = timedelta(seconds=settings.drive_check_budget_seconds)
        self._decided: dict[str, bool] = {}
        self._deadline: datetime | None = None
        self._real_deadline = 0.0
        self.checks = 0  # files asked to Google
        self.duration_ms = 0  # their time, on the injected clock

    @property
    def exhausted(self) -> bool:
        """No other file can be asked to Google for this question."""
        if self.checks >= self._max_checks:
            return True
        return self._deadline is not None and self._clock.now() >= self._deadline

    @property
    def allowed(self) -> set[str]:
        return {file_id for file_id, allowed in self._decided.items() if allowed}

    async def check(self, file_ids: Sequence[str]) -> dict[str, bool]:
        """Whether the reader may read each of `file_ids` now (True only on a frank yes)."""
        wanted = list(dict.fromkeys(file_ids))
        new = [file_id for file_id in wanted if file_id not in self._decided]
        if new:
            known = await self._cached(new)
            self._decided |= known
            answers = await self._ask([file_id for file_id in new if file_id not in known])
            for file_id in new:
                self._decided.setdefault(file_id, answers.get(file_id) == "allowed")
            await self._remember({f: a for f, a in answers.items() if a in ("allowed", "denied")})
        return {file_id: self._decided[file_id] for file_id in wanted}

    async def _cached(self, file_ids: list[str]) -> dict[str, bool]:
        reader = self._reader
        since = self._clock.now() - self._cache
        async with organization_transaction(
            self._engine, reader.principal, reader.organization_id
        ) as db:
            rows = await db.connection.execute(
                select(_checks.c.file_id, _checks.c.allowed)
                .where(_checks.c.organization_id == reader.organization_id)
                .where(_checks.c.user_id == reader.principal.user_id)
                .where(_checks.c.connection_id == reader.connection_id)
                .where(_checks.c.file_id.in_(file_ids))
                .where(_checks.c.checked_at > since)
            )
            return {row.file_id: row.allowed for row in rows}

    async def _ask(self, file_ids: list[str]) -> dict[str, AccessDecision]:
        """Google's answers that came in time; a file without one is left out."""
        file_ids = file_ids[: max(self._max_checks - self.checks, 0)]
        if not file_ids:
            return {}
        began = self._clock.now()
        if self._deadline is None:
            self._deadline = began + self._budget
            self._real_deadline = time.monotonic() + self._budget.total_seconds()
        deadline = self._deadline
        answers: dict[str, AccessDecision] = {}
        gate = asyncio.Semaphore(MAX_PARALLEL_CHECKS)

        async def ask(file_id: str) -> None:
            async with gate:
                if self._clock.now() >= deadline:
                    return  # the budget is spent: not asked
                self.checks += 1
                decision = await self._reader.client.check_access(file_id)
                if self._clock.now() <= deadline:
                    answers[file_id] = decision

        tasks = [asyncio.ensure_future(ask(file_id)) for file_id in file_ids]
        wait = max(self._real_deadline - time.monotonic(), 0.0)
        _, late = await asyncio.wait(tasks, timeout=wait)
        for task in late:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self.duration_ms += round((self._clock.now() - began).total_seconds() * 1000)
        return {file_id: answers[file_id] for file_id in file_ids if file_id in answers}

    async def _remember(self, answers: dict[str, AccessDecision]) -> None:
        if not answers:
            return
        reader, now = self._reader, self._clock.now()
        rows = [
            {
                "organization_id": reader.organization_id,
                "user_id": reader.principal.user_id,
                "connection_id": reader.connection_id,
                "file_id": file_id,
                "allowed": decision == "allowed",
                "checked_at": now,
            }
            for file_id, decision in answers.items()
        ]
        statement = upsert(_checks).values(rows)
        statement = statement.on_conflict_do_update(
            index_elements=[_checks.c.organization_id, _checks.c.user_id, _checks.c.file_id],
            set_={
                "connection_id": statement.excluded.connection_id,
                "allowed": statement.excluded.allowed,
                "checked_at": statement.excluded.checked_at,
            },
        )
        async with organization_transaction(
            self._engine, reader.principal, reader.organization_id
        ) as db:
            await db.connection.execute(statement)


# --- the passages of a question ---


@dataclass(frozen=True)
class DriveUsage:
    """FR-57: what Drive did for one question, in numbers. For the usage log only."""

    passages: int  # Drive passages given
    prefiltered: int  # Drive documents of the bases left out by the filter in the SQL
    excluded_live: int  # Drive documents left out by the live check
    checks: int
    checks_ms: int
    connection: ConnectionUse


def usage_details(usage: DriveUsage) -> dict[str, AuditDetailValue]:
    """The flat details of `usage` in a usage entry (FR-57): numbers and a closed state only."""
    return {
        "drive_passages": usage.passages,
        "drive_prefiltered": usage.prefiltered,
        "drive_excluded_live": usage.excluded_live,
        "drive_checks": usage.checks,
        "drive_checks_ms": usage.checks_ms,
        "drive_connection": usage.connection,
    }


@dataclass(frozen=True)
class Retrieval:
    """The passages a person may read for a question, nearest first; the reader and the files
    allowed for this question (to check the citations again, `search.still_citable`); the usage;
    the notice to show, if any."""

    passages: list[search.Passage]
    usage: DriveUsage
    notice: DriveNotice | None
    reader: search.DriveReader | None
    allowed_files: frozenset[str]


@dataclass(frozen=True)
class DriveScope:
    """What a question may have of Drive, known before any passage is searched: whether a folder is
    mounted on its bases, and the reader (or why there is none). The notice depends on these only,
    never on the question (FR-42, precision 3)."""

    has_mount: bool
    state: "Reader | NoReader | None"  # None: usable, with nothing of Drive to read

    @property
    def reader(self) -> Reader | None:
        return self.state if isinstance(self.state, Reader) else None

    @property
    def notice(self) -> DriveNotice | None:
        return notice_of(self.state) if self.has_mount else None

    @property
    def connection(self) -> ConnectionUse:
        return _use(self.state)


async def drive_scope(
    engine: AsyncEngine,
    principal: Principal,
    organization_id: UUID,
    kb_ids: Sequence[UUID],
    *,
    drive: DriveConnections | None,
) -> DriveScope:
    """The Drive side of a question on the bases `kb_ids`. When a folder is mounted on one of them
    and the person's connection is usable, an access token is asked now, whatever the question
    (precision 3). No connection is held meanwhile."""
    available = drive is not None and drive.available
    async with organization_transaction(engine, principal, organization_id) as db:
        has_mount = await search.mounted(db, principal.user_id, kb_ids)
        connection = await drive_connections.read_mine(db) if available else None
    state: Reader | NoReader | None = None
    if drive is None or not available:
        state = "unavailable"
    elif has_mount:
        state = await reader_of(drive, principal, organization_id, connection)
    elif connection is None:
        state = "not_connected"
    elif connection.status != "connected":
        state = "reconnect_required"
    return DriveScope(has_mount, state)


async def readable_passages(
    engine: AsyncEngine,
    principal: Principal,
    organization_id: UUID,
    kb_ids: Sequence[UUID],
    vector: Sequence[float],
    model_id: str,
    k: int,
    *,
    drive: DriveConnections | None,
    settings: Settings,
    clock: Clock,
) -> Retrieval:
    """The `k` passages of the bases `kb_ids` that the person may read now (module docstring)."""
    scope = await drive_scope(engine, principal, organization_id, kb_ids, drive=drive)
    return await passages_in(
        engine,
        principal,
        organization_id,
        kb_ids,
        vector,
        model_id,
        k,
        scope=scope,
        settings=settings,
        clock=clock,
    )


async def passages_in(
    engine: AsyncEngine,
    principal: Principal,
    organization_id: UUID,
    kb_ids: Sequence[UUID],
    vector: Sequence[float],
    model_id: str,
    k: int,
    *,
    scope: DriveScope,
    settings: Settings,
    clock: Clock,
) -> Retrieval:
    """`readable_passages`, the Drive side of the question known (`drive_scope`)."""
    user_id, reader = principal.user_id, scope.reader
    checks = LiveChecks(engine, reader, settings=settings, clock=clock) if reader else None
    pages = _Pages(engine, principal, organization_id, kb_ids, vector, model_id, k, reader)
    passages = await pages.read(checks, max_pages=1 + settings.drive_max_checks_per_question)
    async with organization_transaction(engine, principal, organization_id) as db:
        left_out = await search.count_left_out(
            db, user_id, kb_ids, drive=None if reader is None else reader.drive
        )
    usage = DriveUsage(
        passages=sum(p.drive_file_id is not None for p in passages),
        prefiltered=left_out,
        excluded_live=len(pages.excluded_documents),
        checks=0 if checks is None else checks.checks,
        checks_ms=0 if checks is None else checks.duration_ms,
        connection=scope.connection,
    )
    if checks is not None:
        log_event(
            "access_checks",
            organization_id=organization_id,
            user_id=user_id,
            checks=usage.checks,
            items=usage.excluded_live,
            duration_ms=usage.checks_ms,
        )
    allowed = frozenset() if checks is None else frozenset(checks.allowed)
    return Retrieval(
        passages, usage, scope.notice, None if reader is None else reader.drive, allowed
    )


def notice_of(state: "Reader | NoReader | None") -> DriveNotice | None:
    """What to tell a person of the Drive side of a base with a mounted folder (FR-43)."""
    return _NOTICES[state] if isinstance(state, str) else None


def _use(state: "Reader | NoReader | None") -> ConnectionUse:
    if state is None or isinstance(state, Reader) or state == "unreachable":
        return "usable"
    return state


class _Pages:
    """The pages of the search of one question."""

    def __init__(
        self,
        engine: AsyncEngine,
        principal: Principal,
        organization_id: UUID,
        kb_ids: Sequence[UUID],
        vector: Sequence[float],
        model_id: str,
        k: int,
        reader: Reader | None,
    ) -> None:
        self._engine = engine
        self._principal = principal
        self._organization_id = organization_id
        self._kb_ids = kb_ids
        self._vector = vector
        self._model_id = model_id
        self._k = k
        self._reader = reader
        self.excluded_files: set[str] = set()
        self.excluded_documents: set[UUID] = set()

    async def _page(self, allowed_only: frozenset[str] | None) -> list[search.Passage]:
        async with organization_transaction(
            self._engine, self._principal, self._organization_id
        ) as db:
            return await search.search(
                db,
                self._principal.user_id,
                self._kb_ids,
                self._vector,
                self._model_id,
                self._k,
                drive=None if self._reader is None else self._reader.drive,
                excluded_files=self.excluded_files,
                allowed_files=allowed_only,
            )

    async def read(self, checks: LiveChecks | None, *, max_pages: int) -> list[search.Passage]:
        pages = 0
        while True:
            last = checks is not None and (checks.exhausted or pages >= max_pages)
            page = await self._page(frozenset(checks.allowed) if last and checks else None)
            pages += 1
            files = [p.drive_file_id for p in page if p.drive_file_id is not None]
            if checks is None or not files:
                return page
            decided = await checks.check(files)
            kept = [p for p in page if p.drive_file_id is None or decided[p.drive_file_id]]
            for passage in page:
                if passage.drive_file_id is not None and not decided[passage.drive_file_id]:
                    self.excluded_files.add(passage.drive_file_id)
                    self.excluded_documents.add(passage.document_id)
            if len(kept) == len(page) or len(page) < self._k or last:
                return kept


# --- one file, outside a question: a citation, a link, a list ---


@dataclass(frozen=True)
class FileAccess:
    """Whether a person may read given Drive files now, outside a question (one per request,
    `app/api/dependencies.py`)."""

    engine: AsyncEngine
    drive: DriveConnections | None
    settings: Settings
    clock: Clock

    @property
    def max_checks(self) -> int:
        """The files that one request may ask Google about (FR-41)."""
        return self.settings.drive_max_checks_per_question

    async def reader(self, principal: Principal, organization_id: UUID) -> Reader | NoReader:
        return await open_reader(self.engine, self.drive, principal, organization_id)

    async def readable(self, reader: Reader, file_ids: Sequence[str]) -> set[str]:
        """The files of `file_ids` that Google lets the reader open now, from the cache when its
        answer is recent (precision 6): any doubt is a no. The caller has applied the filter of
        the copied rights, and holds no connection."""
        checks = LiveChecks(self.engine, reader, settings=self.settings, clock=self.clock)
        decided = await checks.check(file_ids)
        return {file_id for file_id, allowed in decided.items() if allowed}

    async def may_read(
        self,
        principal: Principal,
        organization_id: UUID,
        file_id: str,
        acl_emails: Sequence[str],
        acl_uncertain: bool,
    ) -> bool:
        """FR-35, FR-46: the person's own usable connection, the rights copied from Drive that
        name them or cannot tell (the filter of the SQL), and Google's yes with their own token.
        No connection is held: the caller has released its own."""
        reader = await self.reader(principal, organization_id)
        if not isinstance(reader, Reader):
            return False
        if not acl_uncertain and reader.email not in acl_emails:
            return False
        return file_id in await self.readable(reader, [file_id])
