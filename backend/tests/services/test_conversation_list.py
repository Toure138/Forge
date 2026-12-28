import uuid

from sqlalchemy import insert, update

from app.core.authz import OrgContext, Role, permissions_for
from app.db import tables
from app.schemas.conversations import ConversationQuery
from app.services import conversations
from tests.db.conftest import DEFAULT_MODEL_ID
from tests.services.test_drive_access import principal_of
from tests.services.test_search import as_user


def context(world, role=Role.MEMBER):
    return OrgContext(principal_of(world.carole), world.acme, "Acme", role, permissions_for(role))


async def no_assistant(_thread):
    raise AssertionError("No assistant state expected.")


async def seed(db, world, titles, *, agent="rag"):
    now = world.clock.now()
    rows = []
    messages = []
    for title in titles:
        thread = uuid.uuid4()
        rows.append(
            dict(
                id=thread,
                organization_id=world.acme,
                user_id=world.carole.id,
                agent_name=agent,
                model_id=DEFAULT_MODEL_ID,
                created_at=now,
                last_message_at=now,
                title=title,
                title_key=None if title is None else title.casefold(),
            )
        )
        messages.extend(
            [
                dict(
                    id=uuid.uuid4(),
                    organization_id=world.acme,
                    user_id=world.carole.id,
                    conversation_id=thread,
                    seq=0,
                    role="user",
                    content="Été 100% a_b legacy",
                    outcome=None,
                    citations=[],
                    created_at=now,
                ),
                dict(
                    id=uuid.uuid4(),
                    organization_id=world.acme,
                    user_id=world.carole.id,
                    conversation_id=thread,
                    seq=1,
                    role="assistant",
                    content="Internal content marker",
                    outcome="no_source",
                    citations=[],
                    created_at=now,
                ),
            ]
        )
    await db.connection.execute(insert(tables.conversations), rows)
    await db.connection.execute(insert(tables.conversation_messages), messages)
    return [row["id"] for row in rows]


async def test_pages_by_stable_cursor(world, request_db_factory):
    async with request_db_factory() as db:
        await as_user(db, world.carole, world.acme)
        ids = await seed(db, world, [f"Title {n}" for n in range(120)])
        ctx = context(world)
        cursor = None
        found = []
        for count in (50, 50, 20):
            page = await conversations.list_page(
                db, ctx, world.clock.now(), 365, ConversationQuery(after=cursor), no_assistant
            )
            assert len(page.entries) == count
            assert page.deletable_count == 120
            found.extend(entry.id for entry in page.entries)
            cursor = page.next
        assert cursor is None
        assert found == sorted(ids, reverse=True)


async def test_filter_title_only_and_legacy_title_once(world, request_db_factory):
    async with request_db_factory() as db:
        await as_user(db, world.carole, world.acme)
        (legacy,) = await seed(db, world, [None])
        await seed(db, world, ["100x aZb"])
        ctx = context(world)

        async def page(words):
            return await conversations.list_page(
                db, ctx, world.clock.now(), 365, ConversationQuery(words=words), no_assistant
            )

        assert [entry.id for entry in (await page("ETE % _")).entries] == [legacy]
        assert (await page("Internal content marker")).entries == []
        await db.connection.execute(
            update(tables.conversation_messages)
            .where(
                tables.conversation_messages.c.conversation_id == legacy,
                tables.conversation_messages.c.role == "user",
            )
            .values(discarded=True)
        )
        assert [entry.id for entry in (await page("ETE")).entries] == [legacy]
        assert (await page("")).deletable_count == 2


async def test_deletable_count_includes_invisible_agent_kind(world, request_db_factory):
    async with request_db_factory() as db:
        await as_user(db, world.carole, world.acme)
        await seed(db, world, ["private"])
        page = await conversations.list_page(
            db,
            context(world, Role.GUEST),
            world.clock.now(),
            365,
            ConversationQuery(),
            no_assistant,
        )
        assert page.entries == []
        assert page.deletable_count == 1
