"""The live check of a reader's access to Drive files (spec 006, T044 and T045; plan P12,
« Recherche avec intersection »; FR-38 to FR-44, FR-57).

`open_reader` reads the person's OWN Drive connection (personal RLS) and gets an access token of
it; `LiveChecks` decides, for one question, which Drive files this person may read now: the cache
`drive_access_checks` first (5 minutes, same person, same connection), then Google, with the
person's token only, at most 4 at a time, at most 20 distinct files and 3 seconds of the injected
clock per question. Only a frank answer is cached; anything else excludes.

The real `DriveConnections` of the application, on the fake Google and the fake Drive, and the
`forge_app` engine of `forge_test`.
"""

import asyncio
import inspect
import logging
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator, Sequence
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from typing import Any

import httpx
import pytest
from psycopg.rows import dict_row
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncEngine

from app.auth.dependencies import Principal
from app.db.context import request_transaction
from app.drive.transport import GoogleOnlyTransport
from app.services import drive_access, search
from app.services.drive_connections import DriveConnections
from tests.conftest import create_test_engine, drive_test_settings
from tests.db.conftest import set_context
from tests.factories import KnowledgeBase, Person, SeededFile, World
from tests.fakes.drive import DRIVE_HOST, DriveItem, FakeDrive
from tests.fakes.embedder import FakeEmbedder
from tests.fakes.google import TOKEN_ENDPOINT, FakeGoogle
from tests.services.test_search import unit

Handler = Callable[[httpx.Request], httpx.Response | Awaitable[httpx.Response]]


def principal_of(person: Person) -> Principal:
    return Principal(
        user_id=person.id,
        email=person.email,
        email_normalized=person.email,
        name=person.name,
        picture_url=None,
        csrf_token=person.csrf_token,
        session_token_hash=b"",
    )


@dataclass
class Checking:
    """The application's side of Drive, as a route of the API has it."""

    world: World
    engine: AsyncEngine
    drive: DriveConnections
    settings: Any

    async def reader(self, person: Person) -> drive_access.Reader:
        reader = await drive_access.open_reader(
            self.engine, self.drive, principal_of(person), self.world.acme, permitted=True
        )
        assert isinstance(reader, drive_access.Reader), reader
        return reader

    def checks(self, reader: drive_access.Reader) -> drive_access.LiveChecks:
        return drive_access.LiveChecks(
            self.engine, reader, settings=self.settings, clock=self.world.clock
        )

    async def check(self, person: Person, *files: DriveItem) -> dict[str, bool]:
        return await self.checks(await self.reader(person)).check([f.id for f in files])


@asynccontextmanager
async def checking(
    world: World, handler: Handler | None = None, **settings: Any
) -> AsyncIterator[Checking]:
    assert world.fake_drive is not None
    configured = drive_test_settings(**settings)
    engine = create_test_engine()
    transport = GoogleOnlyTransport(httpx.MockTransport(handler or world.fake_drive.handler))
    async with httpx.AsyncClient(transport=transport) as http:
        try:
            yield Checking(
                world, engine, DriveConnections(engine, configured, http, world.clock), configured
            )
        finally:
            await engine.dispose()


def checked(fake_drive: FakeDrive) -> list[tuple[str | None, str | None]]:
    """The live checks the fake Drive received: (account, file)."""
    return [(r.account, r.file_id) for r in fake_drive.requests if r.operation == "files.get"]


def cached(world: World, person: Person) -> dict[str, dict[str, Any]]:
    """The cache of `person` in Acme, as `forge_app` sees it under their own context."""
    set_context(world.conn, org=world.acme, user=person.id)
    with world.conn.cursor(row_factory=dict_row) as cursor:
        rows = cursor.execute(
            "SELECT * FROM drive_access_checks WHERE organization_id = %s AND user_id = %s",
            (world.acme, person.id),
        ).fetchall()
    world.conn.commit()
    return {row["file_id"]: row for row in rows}


def shared_files(world: World, fake_drive: FakeDrive, count: int) -> list[DriveItem]:
    """`count` files of « Contrats partagés » that Eve may read."""
    folder = world.drive.shared_folder.id
    items = [fake_drive.add_file(f"{i:02}.pdf", parent=folder) for i in range(count)]
    for item in items:
        fake_drive.share(item.id, user=world.eve.email)
    return items


# --- T044 ---


async def test_check_uses_the_readers_own_token(drive_world: World, fake_drive: FakeDrive) -> None:
    """FR-38, AC-36 (service side): the reader's own connection, read on their own row, and their
    own token; never the holder's, nor anybody else's. Google receives the file ids only."""
    world = drive_world
    world.connect_drive(world.carole)
    eve = world.connect_drive(world.eve)
    contract, amendment = world.drive.framework_contract, world.drive.amendment
    async with checking(world) as check:
        reader = await check.reader(world.eve)
        assert reader.connection_id == eve.connection_id
        assert reader.email == world.eve.email
        fake_drive.clear_requests()

        decided = await check.checks(reader).check([contract.id, amendment.id])

        assert decided == {contract.id: True, amendment.id: False}
        assert sorted(checked(fake_drive)) == sorted(
            [(world.eve.email, contract.id), (world.eve.email, amendment.id)]
        )
        assert {r.account for r in fake_drive.requests} == {world.eve.email}
        for request in fake_drive.requests:
            assert request.params == {"fields": "id,trashed", "supportsAllDrives": "true"}
            assert request.body == b""

        # Frank has no connection: Carole's, who holds the mount, is never his.
        frank = await drive_access.open_reader(
            check.engine, check.drive, principal_of(world.frank), world.acme, permitted=True
        )
        assert frank == "not_connected"
        world.connect_drive(world.frank, status="reconnect_required")
        frank = await drive_access.open_reader(
            check.engine, check.drive, principal_of(world.frank), world.acme, permitted=True
        )
        assert frank == "reconnect_required"


async def test_cache_is_per_person_file_and_connection(
    drive_world: World, fake_drive: FakeDrive
) -> None:
    """FR-40, AC-42 (service side): a frank answer, yes or no, serves 5 minutes to the same person,
    for the same file and the same connection; never to another person, nor after a new
    connection."""
    world = drive_world
    contract, amendment = world.drive.framework_contract, world.drive.amendment
    for person in (world.eve, world.frank):
        world.connect_drive(person)
    async with checking(world) as check:
        assert await check.check(world.eve, contract, amendment) == {
            contract.id: True,
            amendment.id: False,
        }
        rows = cached(world, world.eve)
        assert {f: r["allowed"] for f, r in rows.items()} == {
            contract.id: True,
            amendment.id: False,
        }
        assert {r["checked_at"] for r in rows.values()} == {world.now}
        fake_drive.unshare(contract.id, world.eve.email)
        fake_drive.share(amendment.id, user=world.eve.email)

        world.clock.advance(minutes=4, seconds=59)
        fake_drive.clear_requests()
        assert await check.check(world.eve, contract, amendment) == {
            contract.id: True,
            amendment.id: False,
        }
        assert checked(fake_drive) == []

        # Another person: her own check, with her own token.
        assert await check.check(world.frank, contract) == {contract.id: False}
        assert checked(fake_drive) == [(world.frank.email, contract.id)]

        # Five minutes and one second after: asked again, and Drive's new answer applies.
        world.clock.advance(seconds=2)
        fake_drive.clear_requests()
        assert await check.check(world.eve, contract, amendment) == {
            contract.id: False,
            amendment.id: True,
        }
        assert len(checked(fake_drive)) == 2

        # A new connection does not use the decisions of the previous one.
        world.connect_drive(world.eve)
        fake_drive.clear_requests()
        assert await check.check(world.eve, contract) == {contract.id: False}
        assert checked(fake_drive) == [(world.eve.email, contract.id)]


async def test_at_most_twenty_distinct_files_in_search_order(
    drive_world: World, fake_drive: FakeDrive
) -> None:
    """FR-41, AC-43 (service side): of 25 files, the first 20 distinct ones in the order of the
    search are asked; those after are left out, unchecked and not cached, for the whole question."""
    world = drive_world
    world.connect_drive(world.eve)
    items = shared_files(world, fake_drive, 25)
    ids = [item.id for item in items]
    async with checking(world) as check:
        checks = check.checks(await check.reader(world.eve))
        fake_drive.clear_requests()

        first = await checks.check([ids[0], ids[0], *ids[1:12]])
        then = await checks.check([ids[3], *ids[12:]])

        assert first == dict.fromkeys(ids[:12], True)
        assert then == dict.fromkeys([ids[3], *ids[12:20]], True) | dict.fromkeys(ids[20:], False)
        assert sorted(f for _, f in checked(fake_drive)) == sorted(ids[:20])
        assert (checks.checks, checks.exhausted) == (20, True)
        assert set(cached(world, world.eve)) == set(ids[:20])


async def test_budget_of_three_seconds_excludes_late_answers(
    drive_world: World, fake_drive: FakeDrive
) -> None:
    """FR-41, AC-43 (service side): each answer takes one second of the test clock. What comes
    within 3 seconds counts; a later answer, and what is not asked any more, is left out and not
    cached. The real wait is bounded too: an answer that never comes does not hold the question."""
    world = drive_world
    world.connect_drive(world.eve)
    items = shared_files(world, fake_drive, 5)
    ids = [item.id for item in items]
    async with checking(world) as check:
        checks = check.checks(await check.reader(world.eve))
        fake_drive.clear_requests()
        fake_drive.fail("delay", operation="files.get", seconds=1.2)

        decided = await checks.check(ids)

        # Answers at 1.2 s and 2.4 s; the third, asked at 2.4 s, comes at 3.6 s: too late; the
        # others are not asked any more.
        assert decided == dict.fromkeys(ids[:2], True) | dict.fromkeys(ids[2:], False)
        assert len(checked(fake_drive)) == 3
        assert set(cached(world, world.eve)) == set(ids[:2])
        assert checks.duration_ms == 3_600
        assert checks.exhausted

    fake_drive.clear_faults()
    late = shared_files(world, fake_drive, 2)

    async def never_answers(request: httpx.Request) -> httpx.Response:
        if request.url.host == DRIVE_HOST and late[0].id in request.url.path:
            await asyncio.sleep(30)
        return fake_drive.handler(request)

    async with checking(world, never_answers, drive_check_budget_seconds=0.3) as check:
        checks = check.checks(await check.reader(world.eve))
        began = time.monotonic()
        decided = await checks.check([item.id for item in late])
        assert time.monotonic() - began < 5
    assert decided == {late[0].id: False, late[1].id: True}
    assert late[0].id not in cached(world, world.eve)


async def test_two_searches_share_the_time_of_the_checks(
    drive_world: World, fake_drive: FakeDrive
) -> None:
    """FR-41, spec 008 (T024): the 3 seconds are those of the checks of the whole question. What a
    model takes to write between two searches does not count."""
    world = drive_world
    world.connect_drive(world.eve)
    ids = [item.id for item in shared_files(world, fake_drive, 5)]
    async with checking(world) as check:
        reader, budget = await check.reader(world.eve), drive_access.CheckBudget()
        fake_drive.clear_requests()
        fake_drive.fail("delay", operation="files.get", seconds=1.2)
        first, second = (
            drive_access.LiveChecks(
                check.engine, reader, settings=check.settings, clock=world.clock, budget=budget
            )
            for _ in range(2)
        )

        assert await first.check(ids[:1]) == {ids[0]: True}
        world.clock.advance(seconds=30)  # the model writes another wording
        decided = await second.check(ids[1:])

        # 1.2 s spent, then answers at 2.4 s (in time) and 3.6 s (too late), the others not asked.
        assert decided == {ids[1]: True} | dict.fromkeys(ids[2:], False)
        assert len(checked(fake_drive)) == 3
        assert (first.duration_ms, second.duration_ms) == (1_200, 2_400)
        assert second.exhausted


async def test_unverified_files_are_not_cached(drive_world: World, fake_drive: FakeDrive) -> None:
    """FR-39: an error of Google excludes, like a refusal, but only the frank answers are kept: the
    file that failed is asked again at the next question."""
    world = drive_world
    world.connect_drive(world.eve)
    failing, allowed = shared_files(world, fake_drive, 2)
    denied = world.drive.amendment
    fake_drive.fail("server_error", operation="files.get", file_id=failing.id, times=1)
    async with checking(world) as check:
        assert await check.check(world.eve, failing, allowed, denied) == {
            failing.id: False,
            allowed.id: True,
            denied.id: False,
        }
        assert {f: r["allowed"] for f, r in cached(world, world.eve).items()} == {
            allowed.id: True,
            denied.id: False,
        }
        fake_drive.clear_requests()

        assert await check.check(world.eve, failing, allowed, denied) == {
            failing.id: True,
            allowed.id: True,
            denied.id: False,
        }
        assert checked(fake_drive) == [(world.eve.email, failing.id)]


def token_requests(fake_google: FakeGoogle) -> int:
    return fake_google.count(TOKEN_ENDPOINT)


async def test_refused_token_is_renewed_once_for_parallel_checks(
    drive_world: World, fake_drive: FakeDrive, fake_google: FakeGoogle
) -> None:
    """T077: four checks at once, for two questions at once, are refused a token that no longer
    works: it is renewed once, for all of them, and every file has its answer. A file asked twice
    counts once."""
    world = drive_world
    world.connect_drive(world.eve)
    items = [item.id for item in shared_files(world, fake_drive, 12)]
    waiting = asyncio.Barrier(8)

    async def together(request: httpx.Request) -> httpx.Response:
        response = fake_drive.handler(request)
        if response.status_code == 401:
            await waiting.wait()  # the eight refusals come together
        return response

    async with checking(world, together) as check:
        first, second = [check.checks(await check.reader(world.eve)) for _ in range(2)]
        fake_google.forget_access_tokens()
        before = token_requests(fake_google)

        decided = await asyncio.gather(first.check(items[:6]), second.check(items[6:]))

        assert decided == [dict.fromkeys(items[:6], True), dict.fromkeys(items[6:], True)]
        assert token_requests(fake_google) == before + 1
        assert (first.checks, second.checks) == (6, 6)


async def test_renewed_token_refused_again_is_a_doubt(
    drive_world: World, fake_google: FakeGoogle, fake_drive: FakeDrive
) -> None:
    """T077: Drive refuses the renewed token too: one renewal, not a loop; the file is left out,
    nothing is cached, and the connection, whose grant is valid, stays as it is."""
    world = drive_world
    world.connect_drive(world.eve)
    contract = world.drive.framework_contract

    def refusing(request: httpx.Request) -> httpx.Response:
        if request.url.host == DRIVE_HOST:
            return httpx.Response(401, json={"error": {"code": 401}})
        return fake_drive.handler(request)

    async with checking(world, refusing) as check:
        reader = await check.reader(world.eve)
        before = token_requests(fake_google)
        assert await check.checks(reader).check([contract.id]) == {contract.id: False}
        assert token_requests(fake_google) == before + 1
        assert cached(world, world.eve) == {}
        assert isinstance(await check.reader(world.eve), drive_access.Reader)


@pytest.mark.parametrize("answer", ["refus", "panne", "silence"])
async def test_token_that_cannot_be_renewed_excludes_everything(
    drive_world: World, fake_drive: FakeDrive, fake_google: FakeGoogle, answer: str
) -> None:
    """T077, FR-39: the token is refused and Google does not give another one: every file is left
    out, those allowed a minute ago included, within the time of the checks, and no connection is
    held meanwhile. Only a frank refusal makes the connection « to be renewed »."""
    world = drive_world
    world.connect_drive(world.eve)
    known, new = shared_files(world, fake_drive, 2)
    held: list[int] = []
    engines: list[AsyncEngine] = []

    async def google(request: httpx.Request) -> httpx.Response:
        if engines:
            held.append(engines[0].sync_engine.pool.checkedout())  # type: ignore[attr-defined]
            if answer == "silence" and str(request.url) == TOKEN_ENDPOINT:
                await asyncio.sleep(60)
        return fake_drive.handler(request)

    async with checking(world, google, drive_check_budget_seconds=1) as check:
        assert await check.check(world.eve, known) == {known.id: True}
        reader = await check.reader(world.eve)
        fake_google.forget_access_tokens()
        if answer == "refus":
            fake_google.revoke_grants_of(world.google_account(world.eve))
        elif answer == "panne":
            fake_google.refresh_failure = "server_error"
        engines.append(check.engine)
        world.clock.advance(minutes=1)
        checks = check.checks(reader)
        began = time.monotonic()

        decided = await checks.check([known.id, new.id])

        assert time.monotonic() - began < 5
        assert new.id not in cached(world, world.eve)
        assert decided == {known.id: False, new.id: False} and checks.allowed == set()
        assert len(held) >= 2 and set(held) == {0}
        connection = await drive_access.own_connection(
            check.engine, principal_of(world.eve), world.acme
        )
        assert connection is not None
        assert connection.status == ("reconnect_required" if answer == "refus" else "connected")


@pytest.mark.parametrize(
    ("reason", "kept"),
    [
        ("insufficientFilePermissions", True),
        ("appNotAuthorizedToFile", True),
        ("dailyLimitExceeded", False),
        ("accessNotConfigured", False),
        ("domainPolicy", False),
        ("aNewReasonOfGoogle", False),
        (None, False),
    ],
)
async def test_only_a_frank_refusal_is_kept(
    drive_world: World, fake_drive: FakeDrive, reason: str | None, kept: bool
) -> None:
    """T078, FR-28, FR-39: every 403 leaves the file out; only a loss of access is kept in the
    cache. A quota, a setting or an unknown reason is asked again at the next question."""
    world = drive_world
    world.connect_drive(world.eve)
    contract = world.drive.framework_contract
    async with checking(world) as check:
        fake_drive.fail("refused", file_id=contract.id, reason=reason, times=1)
        assert await check.check(world.eve, contract) == {contract.id: False}
        rows = {file_id: row["allowed"] for file_id, row in cached(world, world.eve).items()}
        assert rows == ({contract.id: False} if kept else {})
        assert await check.check(world.eve, contract) == {contract.id: not kept}


async def test_answer_is_dated_from_its_question(drive_world: World, fake_drive: FakeDrive) -> None:
    """T079 (M1, FR-40): Google takes 2 s to answer: its yes serves five minutes from the moment
    the question left, not from the moment it is written."""
    world = drive_world
    world.connect_drive(world.eve)
    contract = world.drive.framework_contract
    async with checking(world) as check:
        asked_at = world.now
        fake_drive.fail("delay", seconds=2, times=1)
        assert await check.check(world.eve, contract) == {contract.id: True}
        assert cached(world, world.eve)[contract.id]["checked_at"] == asked_at
        fake_drive.clear_requests()
        world.clock.advance(minutes=4, seconds=58)  # five minutes after the question
        await check.check(world.eve, contract)
        assert checked(fake_drive) == [(world.eve.email, contract.id)]


async def test_at_most_four_checks_in_parallel(drive_world: World, fake_drive: FakeDrive) -> None:
    """Plan P12: the checks of a question go 4 at a time, never more."""
    world = drive_world
    world.connect_drive(world.eve)
    items = shared_files(world, fake_drive, 10)
    in_flight, most = 0, 0

    async def slow(request: httpx.Request) -> httpx.Response:
        nonlocal in_flight, most
        if request.url.host != DRIVE_HOST:
            return fake_drive.handler(request)
        in_flight += 1
        most = max(most, in_flight)
        try:
            await asyncio.sleep(0.02)
            return fake_drive.handler(request)
        finally:
            in_flight -= 1

    async with checking(world, slow) as check:
        decided = await check.check(world.eve, *items)

    assert decided == {item.id: True for item in items}
    assert most == 4


async def test_no_database_connection_is_held_during_google_calls(
    drive_world: World, fake_drive: FakeDrive
) -> None:
    """Constitution, plan « Conception de l'agent »: while Google is asked (the access token, every
    check), the API holds no connection of its pool: no transaction waits for Google."""
    world = drive_world
    world.connect_drive(world.eve)
    items = shared_files(world, fake_drive, 6)
    held: list[int] = []
    engines: list[AsyncEngine] = []

    def watching(request: httpx.Request) -> httpx.Response:
        held.append(engines[0].sync_engine.pool.checkedout())  # type: ignore[attr-defined]
        return fake_drive.handler(request)

    async with checking(world, watching) as check:
        engines.append(check.engine)
        await check.check(world.eve, *items[:3])
        world.clock.advance(minutes=1)
        await check.check(world.eve, *items)  # three from the cache, three asked

    assert len(checked(fake_drive)) == 3 + 3
    assert len(held) > 6  # the token (discovery, then `/token`), then the checks
    assert set(held) == {0}


# --- T045: the passages a person may read, the usage, the notice ---

MODEL = "fake-embedder@1"
QUESTION = "Question de test"


def near(rank: int) -> list[float]:
    """The vector of the passage that comes `rank`-th for `QUESTION` (1 = nearest)."""
    return unit((0, 1.0), (1, rank / 100))


async def retrieve(
    check: Checking,
    person: Person,
    k: int,
    *,
    bases: Sequence[KnowledgeBase] = (),
    available: bool = True,
    permitted: bool = True,
) -> drive_access.Retrieval:
    world = check.world
    return await drive_access.readable_passages(
        check.engine,
        principal_of(person),
        world.acme,
        [kb.id for kb in bases or [world.contrats]],
        near(0),
        MODEL,
        k,
        question=QUESTION,
        drive=check.drive if available else None,
        permitted=permitted,
        settings=check.settings,
        clock=world.clock,
    )


class Ranked:
    """Passages of « Contrats » placed in the order of the search: uploaded documents, and Drive
    files of « Contrats partagés » that Eve may or may not open."""

    def __init__(self, world: World, fake_drive: FakeDrive) -> None:
        self.world, self.fake_drive = world, fake_drive
        self.mount = world.mount(world.contrats, world.drive.shared_folder, world.carole)
        self.overrides: dict[str, list[float]] = {QUESTION: near(0)}

    def _texts(self, ranks: Sequence[int], label: str) -> list[str]:
        texts = [f"{label} rang {rank}" for rank in ranks]
        for rank, text in zip(ranks, texts, strict=True):
            self.overrides[text] = near(rank)
        self.world.embedder = FakeEmbedder(overrides=self.overrides)  # it copies them
        return texts

    def uploaded(self, *ranks: int, label: str = "Déposé") -> uuid.UUID:
        return self.world.indexed_document(
            self.world.contrats, self._texts(ranks, label), name=f"u{ranks[0]}.pdf"
        ).id

    def drive(
        self, *ranks: int, eve: bool, prefiltered: bool = False, label: str = "Drive"
    ) -> DriveItem:
        """A Drive file whose passages come at `ranks`; `eve`: she may open it in Drive;
        `prefiltered`: its copied rights name Carole only. `label`: the start of its texts (the
        words of `QUESTION` in it make it found by the words too)."""
        item = self.fake_drive.add_file(f"d{ranks[0]}.pdf", parent=self.mount.folder_id)
        if eve:
            self.fake_drive.share(item.id, user=self.world.eve.email)
        (seeded,) = self.world.seed_drive_documents(
            self.mount, SeededFile(item.name, blocks=tuple(self._texts(ranks, label)), file=item)
        )
        if prefiltered:
            self.world.worker_execute(
                self.world.acme,
                "UPDATE drive_items SET acl_emails = %s, acl_uncertain = false WHERE id = %s",
                [self.world.carole.email],
                seeded.item_id,
            )
        return item


def ranks(retrieval: drive_access.Retrieval) -> list[int]:
    return [int(p.text.rsplit(" ", 1)[1]) for p in retrieval.passages]


@contextmanager
def searches(engine: AsyncEngine) -> Iterator[list[str]]:
    """The searches (statements ordering by vector distance) sent meanwhile."""
    seen: list[str] = []

    def record(conn: Any, cursor: Any, statement: str, *args: Any) -> None:
        if "<=>" in statement:
            seen.append(statement)

    event.listen(engine.sync_engine, "before_cursor_execute", record)
    try:
        yield seen
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", record)


async def test_excluded_passages_are_replaced_in_search_order(
    drive_world: World, fake_drive: FakeDrive
) -> None:
    """FR-41, AC-43 (service side): the two nearest passages are of a file Eve may not open; she
    gets exactly k passages, the next ones in the order of the search."""
    world = drive_world
    world.connect_drive(world.eve)
    ranked = Ranked(world, fake_drive)
    ranked.drive(1, 2, eve=False)
    ranked.uploaded(3)
    allowed = ranked.drive(4, eve=True)
    ranked.uploaded(5)
    ranked.uploaded(6)
    async with checking(world) as check:
        found = await retrieve(check, world.eve, 3)

    assert ranks(found) == [3, 4, 5]
    assert found.allowed_files == {allowed.id}
    assert found.reader is not None and found.notice is None
    assert [p.drive_file_id for p in found.passages] == [None, allowed.id, None]


async def test_candidates_query_and_checks_are_bounded(
    drive_world: World, fake_drive: FakeDrive
) -> None:
    """FR-41, plan P10 (amended): two searches per question (the candidates, then the final
    ranking), whatever is excluded; at most 20 files asked to Google per question, the others
    left out; a next question asks only the files whose answer is not cached (T013: replaces the
    test of the pages, 1 + 20 + 1 searches at most)."""
    world = drive_world
    world.connect_drive(world.eve)
    ranked = Ranked(world, fake_drive)
    for rank in range(1, 31):
        ranked.drive(rank, eve=False)
    ranked.uploaded(40)
    async with checking(world) as check:
        for asked in (20, 10):
            with searches(check.engine) as seen:
                found = await retrieve(check, world.eve, 1)
            assert ranks(found) == [40]
            assert len(seen) == 2
            assert found.usage.checks == asked
            world.clock.advance(seconds=10)

        with searches(check.engine) as seen:
            found = await retrieve(check, world.eve, 50)
        assert ranks(found) == [40]
        assert len(seen) == 2


async def test_two_searches_of_a_question_share_the_twenty_checks(
    drive_world: World, fake_drive: FakeDrive
) -> None:
    """FR-41, spec 008 (T024): the second search of a question asks no more file once the first
    has asked 20; the next question has its own bound."""
    world = drive_world
    world.connect_drive(world.eve)
    ranked = Ranked(world, fake_drive)
    for rank in range(1, 31):
        ranked.drive(rank, eve=True)
    fake_drive.clear_requests()
    async with checking(world) as check:
        principal, bases = principal_of(world.eve), [world.contrats.id]
        checks = []
        for searches_made in (2, 1):
            scope = await drive_access.drive_scope(
                check.engine, principal, world.acme, bases, drive=check.drive, permitted=True
            )
            for _ in range(searches_made):
                found = await drive_access.passages_in(
                    check.engine,
                    principal,
                    world.acme,
                    bases,
                    near(0),
                    MODEL,
                    50,
                    question=QUESTION,
                    scope=scope,
                    settings=check.settings,
                    clock=world.clock,
                )
                checks.append((found.usage.checks, len(found.allowed_files)))

    assert checks == [(20, 20), (0, 20), (10, 30)]
    assert len(checked(fake_drive)) == 30


async def test_candidates_are_checked_before_the_final_ranking(
    drive_world: World, fake_drive: FakeDrive
) -> None:
    """FR-12, FR-13, plan P10 (amended), decision 6: the files checked are the Drive files among
    the 50 first of EITHER ranking (one far by the sense, first by the words, included), in the
    order of their best place in the fusion; at most 20; a file not checked never enters the
    final ranking, even one Eve may open; two searches. The final ranking is computed on the
    uploaded documents and the confirmed files only."""
    world = drive_world
    world.connect_drive(world.eve)
    ranked = Ranked(world, fake_drive)
    by_words = ranked.drive(90, eve=True, label="Test")  # « test »: a word of QUESTION
    files = [ranked.drive(rank, eve=rank in (3, 22)) for rank in range(1, 26)]
    ranked.uploaded(*range(26, 61))
    fake_drive.clear_requests()
    async with checking(world) as check:
        with searches(check.engine) as seen:
            found = await retrieve(check, world.eve, 8)

    asked = sorted(file_id for _, file_id in checked(fake_drive))
    assert asked == sorted([by_words.id] + [f.id for f in files[:19]])
    assert len(seen) == 2
    assert found.usage.checks == 20
    assert found.allowed_files == {by_words.id, files[2].id}
    assert ranks(found) == [90, 3, 26, 27, 28, 29, 30, 31]
    assert files[21].id not in {p.drive_file_id for p in found.passages}  # open, not checked
    assert found.usage.excluded_live == 24  # refused, or not checked


async def test_exclusion_recomputes_the_fusion(drive_world: World, fake_drive: FakeDrive) -> None:
    """AC-15, FR-13, plan P10 (amended), point 5: X, nearest by the sense, is a Drive file Eve may
    not open. With X, Q comes before P (equal scores, Q better by the words); without X, P
    (now 1st by the sense) comes before Q. Eve gets the order of a search without X: the fusion
    is computed again, never filtered after the fact."""
    world = drive_world
    world.connect_drive(world.eve)
    ranked = Ranked(world, fake_drive)
    excluded = ranked.drive(1, eve=False)
    ranked.uploaded(2, label="Test autre")  # P: one word of QUESTION, 3rd by the words
    ranked.uploaded(3, label="Test question autre")  # Q: two words, 2nd by the words
    ranked.uploaded(4, 5, 6, 7)
    ranked.uploaded(8, label="Test question")  # R: two words, shorter: 1st by the words
    reader = search.DriveReader(world.eve.email)
    async with checking(world) as check:
        async with request_transaction(check.engine) as db:
            await db.set_user(world.eve.id, world.eve.email)
            await db.set_organization(world.acme)
            with_x = await search.search(
                db,
                world.eve.id,
                [world.contrats.id],
                near(0),
                MODEL,
                4,
                query_text=QUESTION,
                drive=reader,
            )
        found = await retrieve(check, world.eve, 3)

    assert [int(p.text.rsplit(" ", 1)[1]) for p in with_x] == [3, 2, 8, 1]  # with X: Q, P
    assert ranks(found) == [2, 3, 8]
    assert excluded.id not in found.allowed_files


async def test_usage_counts_without_names(
    drive_world: World, fake_drive: FakeDrive, caplog: pytest.LogCaptureFixture
) -> None:
    """FR-57, AC-60 (service side): the Drive passages given, the Drive documents left out by the
    filter in the SQL and by the live check, the checks and their time, the state of the
    connection; numbers only, logged without any name."""
    world = drive_world
    caplog.set_level(logging.DEBUG)
    world.connect_drive(world.eve)
    ranked = Ranked(world, fake_drive)
    ranked.drive(1, eve=False, prefiltered=True)
    ranked.drive(2, eve=True, prefiltered=True)
    ranked.drive(3, eve=False)
    ranked.drive(4, 5, eve=True)
    ranked.uploaded(6)
    fake_drive.fail("delay", operation="files.get", seconds=0.25)
    async with checking(world) as check:
        found = await retrieve(check, world.eve, 4)

    assert ranks(found) == [4, 5, 6]
    assert found.usage == drive_access.DriveUsage(
        passages=2, prefiltered=2, excluded_live=1, checks=2, checks_ms=500, connection="usable"
    )
    records = [r for r in caplog.records if r.getMessage().startswith("access_checks")]
    assert len(records) == 1
    logged = " ".join(f"{r.getMessage()} {r.__dict__!r}" for r in caplog.records)
    assert not [n for n in ("d1.pdf", "d3.pdf", "Drive rang", world.eve.email) if n in logged]

    world.forget_drive(world.eve)
    async with checking(world) as check:
        found = await retrieve(check, world.eve, 4)
    assert ranks(found) == [6]
    assert found.usage == drive_access.DriveUsage(
        passages=0,
        prefiltered=4,
        excluded_live=0,
        checks=0,
        checks_ms=0,
        connection="not_connected",
    )


NOTICES = {
    "non_connecte": ("drive_not_connected", "not_connected"),
    "a_renouveler": ("drive_reconnect_required", "reconnect_required"),
    "indisponible": ("drive_unavailable", "unavailable"),
    "injoignable": ("drive_unreachable", "usable"),
    "aucune": (None, "usable"),
    "non_permis": ("drive_not_permitted", "not_permitted"),
}


@pytest.mark.parametrize("case", NOTICES)
async def test_notice(drive_world: World, fake_drive: FakeDrive, case: str) -> None:
    """FR-42, FR-43, AC-40 (service side), precision 3: a base of the question has a mounted
    folder; Frank gets the uploaded documents, and the notice of his connection, whatever the
    question: an access token is asked even when no Drive passage would come out."""
    world = drive_world
    ranked = Ranked(world, fake_drive)
    ranked.uploaded(1)
    if case in ("a_renouveler", "injoignable", "aucune", "non_permis"):
        status = "reconnect_required" if case == "a_renouveler" else "connected"
        world.connect_drive(world.frank, status=status)
    if case == "injoignable":
        world.fake_google.unavailable = True
    fake_drive.clear_requests()
    async with checking(world) as check:
        found = await retrieve(
            check,
            world.frank,
            3,
            available=case != "indisponible",
            permitted=case != "non_permis",
        )

    notice, connection = NOTICES[case]
    assert (found.notice, found.usage.connection) == (notice, connection)
    assert ranks(found) == [1]
    # No file to check. The token is asked to the fake Google, and Drive only says whether it
    # accepts it: the notice of a withdrawn access does not depend on the question (T077).
    assert [r.file_id for r in fake_drive.requests] == (["root"] if case == "aucune" else [])
    assert (found.reader is None) == (case != "aucune")


def test_permission_cannot_be_forgotten() -> None:
    """Spec 009 (ADR-0012, decision 3): every way to read Drive makes its caller tell whether the
    person holds `drive:connect` in the active organization; none has a default."""
    for read in (
        drive_access.open_reader,
        drive_access.drive_scope,
        drive_access.readable_passages,
        drive_access.FileAccess.reader,
        drive_access.FileAccess.may_read,
    ):
        permitted = inspect.signature(read).parameters["permitted"]
        assert permitted.default is inspect.Parameter.empty, read.__qualname__


async def test_notice_needs_a_base_with_a_mount(drive_world: World, fake_drive: FakeDrive) -> None:
    """FR-43: without a mounted folder in the bases of the question, nothing tells Frank about
    Drive, and no token is asked; a mount in a base he did not ask for changes nothing."""
    world = drive_world
    projets = world.kb("Projets", world.acme, members={world.frank: "owner"})
    world.indexed_document(projets, ["Texte"])
    world.mount(world.contrats, world.drive.shared_folder, world.carole)
    fake_drive.clear_requests()
    async with checking(world) as check:
        found = await retrieve(check, world.frank, 3, bases=[projets])
        assert (found.notice, found.usage.connection) == (None, "not_connected")
        world.connect_drive(world.frank)
        world.fake_google.unavailable = True  # a token would be refused: none is asked
        found = await retrieve(check, world.frank, 3, bases=[projets])
        assert (found.notice, found.usage.connection) == (None, "usable")
        assert len(found.passages) == 1
        found = await retrieve(check, world.frank, 3, bases=[projets], permitted=False)
        assert (found.notice, found.usage.connection) == (None, "not_permitted")
