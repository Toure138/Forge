import uuid

import pytest

from app.core.authz import OrgContext, Role, permissions_for
from app.services.answer_access import AnswerReferences, CitationRef, SourceKey, check_answers
from app.services.drive_access import FileAccess
from tests.factories import SeededFile
from tests.services.test_drive_access import checked as drive_checked
from tests.services.test_drive_access import checking, principal_of, shared_files
from tests.services.test_search import as_user, statements


def ref(document, n=1):
    return CitationRef(n, SourceKey(document.knowledge_base.id, document.id, document.chunks[0]))


async def checked(world, factory, person, answers, *, role=Role.MEMBER, access=None):
    ctx = OrgContext(principal_of(person), world.acme, "Acme", role, permissions_for(role))
    async with factory() as db:
        await as_user(db, person, world.acme)
        return await check_answers(db, ctx, answers, access)


@pytest.mark.parametrize("cause", ["membership", "document", "base", "chunk", "admin"])
async def test_each_cause_hides(kb_world, request_db_factory, cause):
    world = kb_world
    base = world.kb("Private", world.acme, members={world.carole: "owner", world.eve: "reader"})
    first = world.indexed_document(world.contrats, ["First"])
    missing = world.indexed_document(base, ["Second"])
    person = world.eve
    role = Role.MEMBER
    if cause == "membership":
        world.execute(
            world.acme,
            "DELETE FROM knowledge_base_members WHERE knowledge_base_id = %s AND user_id = %s",
            base.id,
            person.id,
        )
    elif cause == "document":
        world.execute(world.acme, "DELETE FROM documents WHERE id = %s", missing.id)
    elif cause == "base":
        world.execute(world.acme, "DELETE FROM knowledge_bases WHERE id = %s", base.id)
    elif cause == "chunk":
        world.worker_execute(world.acme, "DELETE FROM chunks WHERE id = %s", missing.chunks[0])
    else:
        person, role = world.alice, Role.OWNER
    answers = [AnswerReferences((ref(first), ref(missing, 2))), AnswerReferences()]
    result = await checked(world, request_db_factory, person, answers, role=role)
    assert result == [None, []]


async def test_analysis_unread_document_hides(kb_world, request_db_factory):
    world = kb_world
    first = world.indexed_document(world.contrats, ["First"])
    second = world.indexed_document(world.contrats, ["Second"])
    third = world.indexed_document(world.rh, ["Uncited private document"])
    answer = AnswerReferences((ref(first), ref(second, 2)), (SourceKey(world.rh.id, third.id),))
    assert await checked(world, request_db_factory, world.eve, [answer]) == [None]


async def test_access_back_shows_again(kb_world, request_db_factory):
    world = kb_world
    doc = world.indexed_document(world.rh, ["Secret"])
    answer = AnswerReferences((ref(doc),))
    assert await checked(world, request_db_factory, world.eve, [answer]) == [None]
    world.execute(
        world.acme,
        "INSERT INTO knowledge_base_members (organization_id, knowledge_base_id, user_id, role, "
        "created_at, updated_at) VALUES (%s, %s, %s, 'reader', now(), now())",
        world.acme,
        world.rh.id,
        world.eve.id,
    )
    result = await checked(world, request_db_factory, world.eve, [answer])
    assert result[0] is not None
    assert result[0][0].text == "Secret"


async def test_no_source_shown_unchecked(kb_world, request_db_factory):
    world = kb_world
    ctx = OrgContext(
        principal_of(world.eve), world.acme, "Acme", Role.MEMBER, permissions_for(Role.MEMBER)
    )
    async with request_db_factory() as db:
        await as_user(db, world.eve, world.acme)
        with statements(db.connection) as seen:
            assert await check_answers(db, ctx, [AnswerReferences()], None) == [[]]
        assert seen == []


async def test_mismatched_citation_cannot_read_other_passage(kb_world, request_db_factory):
    world = kb_world
    first = world.indexed_document(world.contrats, ["First"])
    second = world.indexed_document(world.contrats, ["Second"])
    malformed = CitationRef(1, SourceKey(world.contrats.id, first.id, second.chunks[0]))
    assert await checked(
        world, request_db_factory, world.eve, [AnswerReferences((malformed,))]
    ) == [None]
    unknown = SourceKey(world.contrats.id, uuid.uuid4())
    assert await checked(
        world, request_db_factory, world.eve, [AnswerReferences((), (unknown,))]
    ) == [None]


def seed_drive_refs(world, fake_drive, count):
    mount = world.mount(world.contrats, world.drive.shared_folder, world.carole)
    items = shared_files(world, fake_drive, count)
    refs = []
    for item in items:
        (seeded,) = world.seed_drive_documents(
            mount, SeededFile(item.name, blocks=("Text",), file=item)
        )
        refs.append(SourceKey(world.contrats.id, seeded.document_id))
    return items, refs


@pytest.mark.parametrize("cause", ["revoked", "error", "late", "guest"])
async def test_drive_refused_failed_or_late(drive_world, fake_drive, request_db_factory, cause):
    world = drive_world
    world.connect_drive(world.eve)
    items, refs = seed_drive_refs(world, fake_drive, 1)
    if cause == "revoked":
        fake_drive.revoke_access(items[0].id, world.eve.email)
    elif cause == "error":
        fake_drive.fail("server_error", operation="files.get", status=503)
    elif cause == "late":
        fake_drive.fail("delay", operation="files.get", seconds=3.1)
    async with checking(world) as check:
        access = FileAccess(check.engine, check.drive, check.settings, world.clock)
        fake_drive.clear_requests()
        result = await checked(
            world,
            request_db_factory,
            world.eve,
            [AnswerReferences((), tuple(refs))],
            role=Role.GUEST if cause == "guest" else Role.MEMBER,
            access=access,
        )
        assert result == [None]
        if cause == "guest":
            assert drive_checked(fake_drive) == []


async def test_twenty_checks_at_most(drive_world, fake_drive, request_db_factory):
    world = drive_world
    world.connect_drive(world.eve)
    items, refs = seed_drive_refs(world, fake_drive, 25)
    async with checking(world) as check:
        access = FileAccess(check.engine, check.drive, check.settings, world.clock)
        fake_drive.clear_requests()
        result = await checked(
            world,
            request_db_factory,
            world.eve,
            [AnswerReferences((), (ref,)) for ref in refs],
            access=access,
        )
        assert result == [[]] * 20 + [None] * 5
        assert {file for _, file in drive_checked(fake_drive)} == {item.id for item in items[:20]}
