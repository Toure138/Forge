"""The links between a browser and a person (spec 042, ADR-0027; FR-16, FR-18; AC-11, AC-12)."""

import asyncio
from datetime import timedelta
from uuid import UUID, uuid4

import pytest

from app.auth import copilot_links
from app.auth.copilot_links import LinkRejection, NewLink, TooManyLinks, ValidLink
from app.auth.sessions import new_token
from tests.conftest import RequestDbFactory
from tests.copilot import VERIFIER, challenge_of
from tests.factories import World

CHALLENGE = copilot_links.challenge_bytes(challenge_of())


async def create(factory: RequestDbFactory, person: UUID, now: object) -> NewLink:
    async with factory() as db:
        return await copilot_links.create(
            db,
            person,
            name="Chrome",
            challenge=CHALLENGE,
            now=now,  # type: ignore[arg-type]
        )


async def claim(
    factory: RequestDbFactory, code: str, now: object, verifier: str = VERIFIER
) -> tuple[UUID, str] | None:
    async with factory() as db:
        return await copilot_links.claim(
            db,
            code=code,
            verifier=verifier,
            now=now,  # type: ignore[arg-type]
        )


async def load(factory: RequestDbFactory, token: str, now: object) -> ValidLink | LinkRejection:
    async with factory() as db:
        found = await copilot_links.load_valid(db, token, now=now)  # type: ignore[arg-type]
        if isinstance(found, ValidLink):
            await copilot_links.touch(db, found, now=now)  # type: ignore[arg-type]
        return found


async def test_a_code_works_once_for_two_minutes_with_its_secret(
    world: World, request_db_factory: RequestDbFactory
) -> None:
    now, carole = world.now, world.carole.id
    link = await create(request_db_factory, carole, now)

    assert await claim(request_db_factory, link.code, now, "x" * 43) is None
    assert await claim(request_db_factory, link.code, now + timedelta(minutes=2)) is None
    assert await claim(request_db_factory, new_token(), now) is None

    claimed = await claim(request_db_factory, link.code, now + timedelta(seconds=119))
    assert claimed is not None and claimed[0] == carole
    assert await claim(request_db_factory, link.code, now) is None  # used
    found = await load(request_db_factory, claimed[1], now)
    assert isinstance(found, ValidLink) and found.principal.user_id == carole


async def test_two_exchanges_at_once_give_one_token(
    world: World, request_db_factory: RequestDbFactory
) -> None:
    now = world.now
    link = await create(request_db_factory, world.carole.id, now)

    results = await asyncio.gather(*(claim(request_db_factory, link.code, now) for _ in range(5)))

    assert len([r for r in results if r is not None]) == 1


async def test_five_links_at_most_even_at_once(
    world: World, request_db_factory: RequestDbFactory
) -> None:
    now, carole = world.now, world.carole.id
    links = [await create(request_db_factory, carole, now) for _ in range(4)]
    results = await asyncio.gather(
        *(create(request_db_factory, carole, now) for _ in range(4)), return_exceptions=True
    )
    assert len([r for r in results if isinstance(r, NewLink)]) == 1
    assert len([r for r in results if isinstance(r, TooManyLinks)]) == 3
    await create(request_db_factory, world.bob.id, now)  # the limit is per person

    async with request_db_factory() as db:
        assert await copilot_links.revoke(db, carole, links[0].id, now=now)
    await create(request_db_factory, carole, now)
    with pytest.raises(TooManyLinks):
        await create(request_db_factory, carole, now)
    # Codes nobody used take no place once they are over.
    await create(request_db_factory, carole, now + timedelta(minutes=3))


async def test_a_link_ends_when_cut_or_unused_for_thirty_days(
    world: World, request_db_factory: RequestDbFactory
) -> None:
    now, carole = world.now, world.carole.id
    link = await create(request_db_factory, carole, now)
    claimed = await claim(request_db_factory, link.code, now)
    assert claimed is not None
    token = claimed[1]

    def last_use() -> object:
        [row] = world.query(world.acme, "SELECT last_used_at FROM copilot_links")
        return row["last_used_at"]

    await load(request_db_factory, token, now + timedelta(minutes=4))
    assert last_use() == now  # written every five minutes at most
    later = now + timedelta(days=29)
    await load(request_db_factory, token, later)
    assert last_use() == later
    idle = await load(request_db_factory, token, later + timedelta(days=30))
    assert idle == LinkRejection("idle_expired", carole)
    async with request_db_factory() as db:
        assert await copilot_links.list_mine(db, carole, now=later + timedelta(days=30)) == []
        assert [i.id for i in await copilot_links.list_mine(db, carole, now=later)] == [link.id]
        # Someone else's link cannot be cut.
        assert not await copilot_links.revoke(db, world.bob.id, link.id, now=later)
        assert not await copilot_links.revoke(db, carole, uuid4(), now=later)
        assert await copilot_links.revoke(db, carole, link.id, now=later)
    assert await load(request_db_factory, token, later) == LinkRejection("revoked", carole)
    assert await load(request_db_factory, new_token(), later) == LinkRejection("unknown", None)


async def test_no_code_nor_token_in_the_database(
    world: World, request_db_factory: RequestDbFactory
) -> None:
    now = world.now
    link = await create(request_db_factory, world.carole.id, now)
    claimed = await claim(request_db_factory, link.code, now)
    assert claimed is not None

    rows = repr(world.query(world.acme, "SELECT to_jsonb(k)::text AS row FROM copilot_links k"))
    assert "Chrome" in rows
    for secret in (link.code, claimed[1], VERIFIER):
        assert secret not in rows and secret.encode().hex() not in rows


@pytest.mark.parametrize("wrong", ["", "abc", "A" * 42, "A" * 44, "é" * 43])
def test_a_challenge_is_a_sha256(wrong: str) -> None:
    with pytest.raises(ValueError):
        copilot_links.challenge_bytes(wrong)
