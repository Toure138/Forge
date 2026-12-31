"""What a person may read of the Drive documents, now (spec 006, plan P12, « Recherche avec
intersection »; FR-35, FR-38 to FR-44, FR-57).

The search (`services/search.py`) only lets out the Drive passages that the rights copied from
Drive do not rule out for the reader (P11). Whether the reader may open each of these files NOW is
asked to Google, with the reader's own access token, never the holder's nor anybody else's:

- `open_reader` reads the person's OWN connection (personal RLS: their row only) and gets an
  access token of it. Without a usable connection, it tells why, and no Drive passage comes out.
- `ReaderToken` is that token, for one question. Drive refuses it (401): it is dropped and
  renewed once, for all the checks, and the file is asked again (T077). Google refuses to renew
  it: the access was withdrawn there; the connection is « to be renewed », no Drive passage comes
  out, the cached answers included, and the notice says so from this very question.
- `LiveChecks` decides, for one question, which files the reader may read. The cache
  `drive_access_checks` first: a frank answer of Google (yes or no) serves
  `DRIVE_ACCESS_CACHE_SECONDS` to the same person, in the same organization, for the same
  connection (a new connection asks again), from the moment the question left.
  Otherwise Google is asked, `files.get` with the file's identifier only (FR-44), at most
  `MAX_PARALLEL_CHECKS` at a time; at most
  `DRIVE_MAX_CHECKS_PER_QUESTION` distinct files per question, in the order of the search; an
  answer counts only if the checks of the question have not yet taken
  `DRIVE_CHECK_BUDGET_SECONDS` on the injected clock, and the real wait is bounded by the same
  budget. The searches of one question (spec 008: two at most) share both bounds (`CheckBudget`,
  held by its `DriveScope`). Only « allowed » keeps a file:
  a refusal, an error, a late or missing answer, a file beyond the bound exclude it (FR-39), and
  only the frank answers are cached.
- No database connection is held while Google is asked: every read and write is a short
  transaction of its own (`organization_transaction`).

`readable_passages` is the search of a question (spec 006, plan « Vérification en direct et
remplacement »; spec 007, plan P10 amended, decision 6). With a reader, it makes two searches:

1. the candidates (`search.drive_candidates`): the Drive files among the 50 first of EITHER
   ranking of the hybrid search, on the passages the filter of the copied rights lets through, in
   the order of their best place in the fusion;
2. the live check of these files, in that order (`LiveChecks`: cache, 20 files, 3 s);
3. the final hybrid search on the uploaded documents and the CONFIRMED files only
   (`allowed_files`): a file refused, in doubt, or not checked (bounds) never enters it.

The set ranked is thus fixed before the final ranking, without any reference to `k`: a Drive file
the reader may not open never moves anybody's rank, and the first passages do not depend on the
limit asked (FR-13, FR-14). Without a reader, one search, which gives no Drive passage. With the
passages come the usage of Drive (FR-57: counts only, for the usage log, never shown to the
person) and the notice of FR-43, which depends on the person's connection and on a mount in the
bases of the question, never on the question (FR-42, precision 3): an access token is asked
whenever both hold. For the same reason, Drive is asked whether it accepts this token when no
file of the question had to be asked (`LiveChecks.test_token`): otherwise the notice of a
withdrawn access would tell that a file was there to check.

Spec 009 (ADR-0012, decision 3): every reading needs `drive:connect` in the ACTIVE organization,
which each caller tells (`permitted`, never optional). A Guest may be connected, through another
organization or from before they became one: without it, the connection is not read, Google is not
asked, and the notice says so.

Spec 012: `CheckBounds` replaces the two bounds of a question for the Analyst
(`services/document_access.py`), which lists and reads whole documents.

Nothing of a file (name, path) ever reaches Google, a log or the person through these functions:
the log `access_checks` has counters and a duration only (FR-58).
"""

import asyncio
import time
from collections.abc import Awaitable, Callable, Coroutine, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any, Final, Literal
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
from app.services import drive_connections, organizations, search
from app.services.drive_connections import Connection, DriveConnections
from app.services.rerank import CANDIDATE_LIMIT, Reranker, rerank_passages

MAX_PARALLEL_CHECKS: Final = 4

# Why a person has no Drive document now (`open_reader`).
NoReader = Literal[
    "not_connected", "reconnect_required", "unavailable", "unreachable", "not_permitted"
]
# The state of the person's connection, in the usage log (FR-57).
ConnectionUse = Literal[
    "usable", "not_connected", "reconnect_required", "unavailable", "not_permitted"
]
_NOTICES: Final[dict[NoReader, DriveNotice]] = {
    "not_connected": "drive_not_connected",
    "reconnect_required": "drive_reconnect_required",
    "unavailable": "drive_unavailable",
    "unreachable": "drive_unreachable",
    "not_permitted": "drive_not_permitted",
}

_checks = tables.drive_access_checks


class ReaderToken:
    """The person's own access token, for one question (module docstring): `ask` and `test` put a
    question to Drive, and renew the token once if Drive refuses it, whatever the number of
    questions asked at the same time. `lost`: why there is no token any more; nothing more is then
    asked, and no Drive file may be read. `tested`: Drive has been asked something with it."""

    def __init__(
        self, client: DriveClient, renew: Callable[[str], Awaitable[DriveClient | NoReader]]
    ) -> None:
        self._client = client
        self._renew = renew  # drops the refused token given, and gets another one
        self._renewing = asyncio.Lock()
        self._renewed = False
        self.tested = False
        self.lost: NoReader | None = None

    @property
    def client(self) -> DriveClient:
        """To download a file that Drive has just let this person open (spec 035)."""
        return self._client

    async def ask(self, file_id: str) -> AccessDecision:
        """Drive's answer for one file."""
        return await self._put(lambda client: client.check_access(file_id))

    async def test(self) -> None:
        """Whether Drive accepts the token, without any file."""
        await self._put(lambda client: client.check_token())

    async def _put(
        self, question: Callable[[DriveClient], Awaitable[AccessDecision]]
    ) -> AccessDecision:
        if self.lost is not None:
            return "token_refused"
        client, self.tested = self._client, True
        decision = await question(client)
        if decision != "token_refused":
            return decision
        async with self._renewing:
            if self._client is client and not self._renewed:
                await self._renew_once(client)
        if self.lost is not None or self._client is client:
            return "token_refused"
        return await question(self._client)

    async def _renew_once(self, refused: DriveClient) -> None:
        self._renewed = True
        try:
            renewed = await self._renew(refused.access_token)
        except BaseException:  # no answer within the time of the checks (cancelled), or a failure
            self.lost = "unreachable"
            raise
        if isinstance(renewed, DriveClient):
            self._client = renewed
        else:
            self.lost = renewed


@dataclass(frozen=True)
class Reader:
    """A person who may have Drive documents now: their connection, its address and their own
    access token."""

    principal: Principal
    organization_id: UUID
    connection_id: UUID
    email: str = field(repr=False)
    token: ReaderToken = field(repr=False)

    @property
    def drive(self) -> search.DriveReader:
        return search.DriveReader(self.email)


async def own_connection(
    engine: AsyncEngine, principal: Principal, organization_id: UUID
) -> Connection | None:
    """The person's own Drive connection, read on their own row (personal RLS). Not for an
    organization whose deletion is asked: nothing is asked of Google for it any more (spec 030)."""
    async with organization_transaction(engine, principal, organization_id) as db:
        await organizations.require_open(db)
        return await drive_connections.read_mine(db)


async def open_reader(
    engine: AsyncEngine,
    drive: DriveConnections | None,
    principal: Principal,
    organization_id: UUID,
    *,
    permitted: bool,
) -> Reader | NoReader:
    """The person as a reader of Drive, or why they have no Drive document now. `permitted`: they
    hold `drive:connect` in this organization."""
    if not permitted:
        return "not_permitted"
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

    async def client(refused: str | None = None) -> DriveClient | NoReader:
        if refused is not None:
            drive.tokens.forget(principal.user_id, refused)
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
        return drive.client_for(token, user_id=principal.user_id, organization_id=organization_id)

    opened = await client()
    if not isinstance(opened, DriveClient):
        return opened
    email = normalize_email(connection.google_email)
    token = ReaderToken(opened, client)
    return Reader(principal, organization_id, connection.connection_id, email, token)


@dataclass(frozen=True)
class CheckBounds:
    """The files asked to Google and the time they may take, for the checks that share a budget."""

    files: int
    seconds: float


@dataclass
class CheckBudget:
    """What the live checks of ONE question have used of its bounds (FR-41), all its searches
    together: the time between two searches, when a model writes, is not counted."""

    checks: int = 0  # files asked to Google
    spent: timedelta = timedelta(0)  # on the injected clock
    real_seconds: float = 0.0


class LiveChecks:
    """The live checks of one search (module docstring). `check` may be called several times: a
    file keeps its decision, and the bounds hold for every search given the same `budget`.
    `bounds`: those of a question unless given."""

    def __init__(
        self,
        engine: AsyncEngine,
        reader: Reader,
        *,
        settings: Settings,
        clock: Clock,
        budget: CheckBudget | None = None,
        bounds: CheckBounds | None = None,
    ) -> None:
        bounds = bounds or CheckBounds(
            settings.drive_max_checks_per_question, settings.drive_check_budget_seconds
        )
        self._engine = engine
        self._reader = reader
        self._clock = clock
        self._cache = timedelta(seconds=settings.drive_access_cache_seconds)
        self._max_checks = bounds.files
        self._max_time = timedelta(seconds=bounds.seconds)
        self._budget = CheckBudget() if budget is None else budget
        self._decided: dict[str, bool] = {}
        self._refused: set[str] = set()
        self._asked_at: dict[str, datetime] = {}  # when the question about a file left
        self.checks = 0  # files asked to Google by this search
        self.duration_ms = 0  # their time and that of `test_token`, on the injected clock

    @property
    def exhausted(self) -> bool:
        """No other file can be asked to Google for this question."""
        used = self._budget
        return used.checks >= self._max_checks or used.spent >= self._max_time

    @property
    def allowed(self) -> set[str]:
        """The files the reader may read; none once their access is lost, whatever was decided."""
        if self._reader.token.lost is not None:
            return set()
        return {file_id for file_id, allowed in self._decided.items() if allowed}

    @property
    def refused(self) -> set[str]:
        """The files that Google frankly refuses to the reader; a doubt is in neither set."""
        return set() if self._reader.token.lost is not None else set(self._refused)

    async def check(self, file_ids: Sequence[str]) -> dict[str, bool]:
        """Whether the reader may read each of `file_ids` now (True only on a frank yes)."""
        wanted = list(dict.fromkeys(file_ids))
        new = [file_id for file_id in wanted if file_id not in self._decided]
        if new:
            known = await self._cached(new)
            self._decided |= known
            answers = await self._ask([file_id for file_id in new if file_id not in known])
            self._refused |= {f for f, allowed in known.items() if not allowed}
            self._refused |= {f for f, answer in answers.items() if answer == "denied"}
            for file_id in new:
                self._decided.setdefault(file_id, answers.get(file_id) == "allowed")
            if self._reader.token.lost is None:
                await self._remember(
                    {f: a for f, a in answers.items() if a in ("allowed", "denied")}
                )
        allowed = self.allowed
        return {file_id: file_id in allowed for file_id in wanted}

    async def test_token(self) -> None:
        """Before telling the person the state of their connection: ask Drive whether it accepts
        their token, unless it was asked something already (FR-42, module docstring). In the same
        time as the checks; not counted among the files."""
        token = self._reader.token
        if not token.tested and self._budget.spent < self._max_time:
            await self._in_time([token.test()])

    async def _cached(self, file_ids: list[str]) -> dict[str, bool]:
        reader = self._reader
        since = self._clock.now() - self._cache
        async with organization_transaction(
            self._engine, reader.principal, reader.organization_id
        ) as db:
            await organizations.require_open(db)  # before each question to Google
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
        budget = self._budget
        file_ids = file_ids[: max(self._max_checks - budget.checks, 0)]
        if not file_ids or self.exhausted:
            return {}
        deadline = self._clock.now() + self._max_time - budget.spent
        answers: dict[str, AccessDecision] = {}
        gate = asyncio.Semaphore(MAX_PARALLEL_CHECKS)

        async def ask(file_id: str) -> None:
            async with gate:
                if self._clock.now() >= deadline:
                    return  # the budget is spent: not asked
                self.checks += 1
                budget.checks += 1
                self._asked_at[file_id] = self._clock.now()
                decision = await self._reader.token.ask(file_id)
                if self._clock.now() <= deadline:
                    answers[file_id] = decision

        await self._in_time([ask(file_id) for file_id in file_ids])
        return {file_id: answers[file_id] for file_id in file_ids if file_id in answers}

    async def _in_time(self, work: Sequence[Coroutine[Any, Any, None]]) -> None:
        """Do `work` in what is left of the time of the checks; what is late is cancelled."""
        budget = self._budget
        began, really_began = self._clock.now(), time.monotonic()
        tasks = [asyncio.ensure_future(each) for each in work]
        wait = max(self._max_time.total_seconds() - budget.real_seconds, 0.0)
        _, late = await asyncio.wait(tasks, timeout=wait)
        for task in late:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        took = self._clock.now() - began
        budget.spent += took
        budget.real_seconds += time.monotonic() - really_began
        self.duration_ms += round(took.total_seconds() * 1000)

    async def _remember(self, answers: dict[str, AccessDecision]) -> None:
        if not answers:
            return
        reader = self._reader
        rows = [
            {
                "organization_id": reader.organization_id,
                "user_id": reader.principal.user_id,
                "connection_id": reader.connection_id,
                "file_id": file_id,
                "allowed": decision == "allowed",
                "checked_at": self._asked_at[file_id],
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


def total_usage(usages: Sequence[DriveUsage], *, passages: int) -> DriveUsage:
    """The usage of a question searched several times (spec 008): the checks and exclusions add up;
    the documents left out by the SQL are those of the last search. The passages given are those
    of the answer shown, which only the caller knows."""
    last = usages[-1]
    return replace(
        last,
        passages=passages,
        excluded_live=sum(usage.excluded_live for usage in usages),
        checks=sum(usage.checks for usage in usages),
        checks_ms=sum(usage.checks_ms for usage in usages),
    )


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
    never on the question (FR-42, precision 3). An access that turns out to be lost during the
    checks leaves the question without a reader (`ReaderToken.lost`), and the notice says so.
    `budget`: what its searches have used so far of the bounds of the live checks (FR-41)."""

    has_mount: bool
    state: "Reader | NoReader | None"  # None: usable, with nothing of Drive to read
    budget: CheckBudget = field(default_factory=CheckBudget, compare=False)

    @property
    def reader(self) -> Reader | None:
        state = _now(self.state)
        return state if isinstance(state, Reader) else None

    @property
    def notice(self) -> DriveNotice | None:
        return notice_of(self.state) if self.has_mount else None

    @property
    def connection(self) -> ConnectionUse:
        return _use(_now(self.state))


async def drive_scope(
    engine: AsyncEngine,
    principal: Principal,
    organization_id: UUID,
    kb_ids: Sequence[UUID],
    *,
    drive: DriveConnections | None,
    permitted: bool,
) -> DriveScope:
    """The Drive side of a question on the bases `kb_ids`. When a folder is mounted on one of them
    and the person's connection is usable, an access token is asked now, whatever the question
    (precision 3). No connection is held meanwhile. `permitted`: the person holds `drive:connect`
    in this organization; otherwise their connection is not read."""
    available = permitted and drive is not None and drive.available
    async with organization_transaction(engine, principal, organization_id) as db:
        has_mount = await search.mounted(db, principal.user_id, kb_ids)
        connection = await drive_connections.read_mine(db) if available else None
    state: Reader | NoReader | None = None
    if not permitted:
        state = "not_permitted"
    elif drive is None or not available:
        state = "unavailable"
    elif has_mount:
        state = await reader_of(drive, principal, organization_id, connection)
    elif connection is None:
        state = "not_connected"
    elif connection.status != "connected":
        state = "reconnect_required"
    return DriveScope(has_mount, state)


async def scope_now(
    engine: AsyncEngine, principal: Principal, organization_id: UUID, scope: DriveScope
) -> DriveScope:
    """`scope` for a later search of the same question (spec 008), after a model wrote: without
    its reader as soon as the connection is gone, replaced or to renew. The access token in memory
    may outlive it when Google could not revoke it (FR-40: a disconnection takes effect at once).
    The bounds already used stay used."""
    if scope.reader is None:
        return scope
    connection = await own_connection(engine, principal, organization_id)
    if connection is None or connection.connection_id != scope.reader.connection_id:
        return replace(scope, state="not_connected")
    if connection.status != "connected":
        return replace(scope, state="reconnect_required")
    return scope


async def readable_passages(
    engine: AsyncEngine,
    principal: Principal,
    organization_id: UUID,
    kb_ids: Sequence[UUID],
    vector: Sequence[float],
    model_id: str,
    k: int,
    *,
    question: str,
    drive: DriveConnections | None,
    permitted: bool,
    settings: Settings,
    clock: Clock,
    reranker: Reranker | None = None,
) -> Retrieval:
    """The `k` passages of the bases `kb_ids` that the person may read now for `question` (its
    vector `vector`; module docstring)."""
    scope = await drive_scope(
        engine, principal, organization_id, kb_ids, drive=drive, permitted=permitted
    )
    return await passages_in(
        engine,
        principal,
        organization_id,
        kb_ids,
        vector,
        model_id,
        k,
        question=question,
        scope=scope,
        settings=settings,
        clock=clock,
        reranker=reranker,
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
    question: str,
    scope: DriveScope,
    settings: Settings,
    clock: Clock,
    reranker: Reranker | None = None,
    bounds: CheckBounds | None = None,
    told: bool = True,
    attached: search.AttachedTo | None = None,
) -> Retrieval:
    """`readable_passages`, the Drive side of the question known (`drive_scope`). `bounds`: those
    of a question unless given. `told`: the person is shown the notice of the `Retrieval`.
    `attached`: the conversation whose files are searched too (spec 017)."""
    user_id, reader = principal.user_id, scope.reader
    checks = (
        LiveChecks(
            engine, reader, settings=settings, clock=clock, budget=scope.budget, bounds=bounds
        )
        if reader
        else None
    )
    allowed: frozenset[str] = frozenset()
    excluded_documents: set[UUID] = set()
    if reader is not None and checks is not None:
        async with organization_transaction(engine, principal, organization_id) as db:
            candidates = await search.drive_candidates(
                db,
                user_id,
                kb_ids,
                vector,
                model_id,
                query_text=question,
                drive=reader.drive,
                attached=attached,
            )
        # No connection held while Google is asked.
        await checks.check([candidate.file_id for candidate in candidates])
        if told:
            await checks.test_token()
        allowed, reader = frozenset(checks.allowed), scope.reader
        excluded_documents = {c.document_id for c in candidates if c.file_id not in allowed}
    async with organization_transaction(engine, principal, organization_id) as db:
        passages = await search.search(
            db,
            user_id,
            kb_ids,
            vector,
            model_id,
            max(k, CANDIDATE_LIMIT) if reranker is not None else k,
            query_text=question,
            drive=None if reader is None else reader.drive,
            allowed_files=None if reader is None else allowed,
            attached=attached,
        )
        left_out = await search.count_left_out(
            db, user_id, kb_ids, drive=None if reader is None else reader.drive
        )
    passages = await rerank_passages(question, passages, k, reranker)
    usage = DriveUsage(
        passages=sum(p.drive_file_id is not None for p in passages),
        prefiltered=left_out,
        excluded_live=len(excluded_documents),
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
    return Retrieval(
        passages, usage, scope.notice, None if reader is None else reader.drive, allowed
    )


def _now(state: "Reader | NoReader | None") -> "Reader | NoReader | None":
    """`state`, or why the reader has lost their access during the checks."""
    return state.token.lost or state if isinstance(state, Reader) else state


def notice_of(state: "Reader | NoReader | None") -> DriveNotice | None:
    """What to tell a person of the Drive side of a base with a mounted folder (FR-43)."""
    state = _now(state)
    return _NOTICES[state] if isinstance(state, str) else None


def _use(state: "Reader | NoReader | None") -> ConnectionUse:
    if state is None or isinstance(state, Reader) or state == "unreachable":
        return "usable"
    return state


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

    async def reader(
        self, principal: Principal, organization_id: UUID, *, permitted: bool
    ) -> Reader | NoReader:
        return await open_reader(
            self.engine, self.drive, principal, organization_id, permitted=permitted
        )

    async def readable(
        self, reader: Reader, file_ids: Sequence[str], *, told: bool = False
    ) -> set[str]:
        """The files of `file_ids` that Google lets the reader open now, from the cache when its
        answer is recent (precision 6): any doubt is a no. The caller has applied the filter of
        the copied rights, and holds no connection. `told`: it then tells the person the state
        of their connection (`notice_of(reader)`; `LiveChecks.test_token`)."""
        checks = LiveChecks(self.engine, reader, settings=self.settings, clock=self.clock)
        await checks.check(file_ids)
        if told:
            await checks.test_token()
        return checks.allowed

    async def may_read(
        self,
        principal: Principal,
        organization_id: UUID,
        file_id: str,
        acl_emails: Sequence[str],
        acl_uncertain: bool,
        *,
        permitted: bool,
    ) -> bool:
        """FR-35, FR-46: `drive:connect` in this organization (`permitted`), the person's own
        usable connection, the rights copied from Drive that name them or cannot tell (the filter
        of the SQL), and Google's yes with their own token. No connection is held: the caller has
        released its own."""
        reader = await self.reader(principal, organization_id, permitted=permitted)
        if not isinstance(reader, Reader):
            return False
        if not acl_uncertain and reader.email not in acl_emails:
            return False
        return file_id in await self.readable(reader, [file_id])
