"""Members of a knowledge base: list, add, change the role, remove (spec 004, T023).

FR-6 (only the people of the active organization whose role allows using the bases can be added;
anyone else gets the same refusal), FR-7 (a base keeps at least one base Owner), FR-8 (a change
takes effect at the next request; nobody raises their own role), FR-66 (audited), AC-2, AC-9,
AC-13. Fixture `kb_world`: « Contrats » (Acme: Carole owner, Eve reader), « RH » (Acme: Alice
owner), « Ventes » (Globex: Gina owner).
"""

import asyncio
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

import pytest

from app.auth.dependencies import Principal
from app.core.authz import (
    KbContext,
    KnowledgeBaseRole,
    OrgContext,
    Role,
    kb_permissions_for,
    permissions_for,
)
from app.core.errors import ApiError
from app.services import knowledge_bases
from tests.conftest import RequestDbFactory, settings_for_tests
from tests.factories import KnowledgeBase, Person, World

KB_NOT_FOUND = {"code": "knowledge_base_not_found", "message": "Knowledge base not found."}
PERMISSION_DENIED = {"code": "permission_denied", "message": "Permission denied."}
NOT_ELIGIBLE = {
    "code": "member_not_eligible",
    "message": "This person cannot be a member of this knowledge base.",
}
ALREADY_A_MEMBER = {
    "code": "already_a_member",
    "message": "This person is already a member of this knowledge base.",
}
LAST_OWNER = {
    "code": "last_knowledge_base_owner",
    "message": "A knowledge base must keep at least one owner.",
}
MEMBER_NOT_FOUND = {"code": "member_not_found", "message": "Member not found."}


def entries_since(world: World, org: uuid.UUID, before: list[dict[str, Any]]) -> list[Any]:
    return [
        (
            e["actor_user_id"],
            e["action"],
            e["outcome"],
            e["target_type"],
            e["target_id"],
            e["details"],
        )
        for e in world.audit(org)[len(before) :]
    ]


def members_of(world: World, org: uuid.UUID, kb_id: uuid.UUID) -> dict[uuid.UUID, str]:
    rows = world.query(
        org,
        "SELECT user_id, role FROM knowledge_base_members"
        " WHERE organization_id = %s AND knowledge_base_id = %s",
        org,
        kb_id,
    )
    return {row["user_id"]: row["role"] for row in rows}


def member_json(person: Person, role: str) -> dict[str, Any]:
    return {
        "user_id": str(person.id),
        "name": person.name,
        "email": person.email,
        "role": role,
        "added_as_admin_at": None,
    }


def test_owner_adds_lists_changes_and_removes_members(kb_world: World) -> None:
    """FR-6, FR-66: Carole adds Bob (by his email, case changed) as reader, lists the
    members, makes Bob an editor, then removes him; each change is audited with Carole as author,
    the base as target and Bob in the details. Eve, reader, can list the members too."""
    world = kb_world
    before = world.audit(world.acme)
    carole = world.client_as(world.carole, world.acme)
    members = f"/api/knowledge-bases/{world.contrats.id}/members"
    target = str(world.contrats.id)

    added = carole.post(members, json={"email": "Bob@ACME.example", "role": "reader"})
    assert added.status_code == 201, added.text
    assert added.json() == member_json(world.bob, "reader")

    listed = world.client_as(world.eve, world.acme).get(members)
    assert listed.status_code == 200, listed.text
    assert listed.json() == [  # by name
        member_json(world.bob, "reader"),
        member_json(world.carole, "owner"),
        member_json(world.eve, "reader"),
    ]

    changed = carole.put(f"{members}/{world.bob.id}", json={"role": "editor"})
    assert changed.status_code == 200, changed.text
    assert changed.json() == member_json(world.bob, "editor")
    assert members_of(world, world.acme, world.contrats.id)[world.bob.id] == "editor"

    removed = carole.delete(f"{members}/{world.bob.id}")
    assert removed.status_code == 204, removed.text
    assert world.bob.id not in members_of(world, world.acme, world.contrats.id)

    bob = str(world.bob.id)
    assert entries_since(world, world.acme, before) == [
        (
            world.carole.id,
            "kb_member.added",
            "success",
            "knowledge_base",
            target,
            {"user_id": bob, "role": "reader"},
        ),
        (
            world.carole.id,
            "kb_member.role_changed",
            "success",
            "knowledge_base",
            target,
            {"user_id": bob, "from_role": "reader", "to_role": "editor"},
        ),
        (
            world.carole.id,
            "kb_member.removed",
            "success",
            "knowledge_base",
            target,
            {"user_id": bob, "role": "editor"},
        ),
    ]


def test_unchanged_role_is_not_audited(kb_world: World) -> None:
    world = kb_world
    before = world.audit(world.acme)
    carole = world.client_as(world.carole, world.acme)
    path = f"/api/knowledge-bases/{world.contrats.id}/members/{world.eve.id}"
    response = carole.put(path, json={"role": "reader"})
    assert (response.status_code, response.json()) == (200, member_json(world.eve, "reader"))
    assert world.audit(world.acme) == before


def test_guest_cannot_be_added(kb_world: World) -> None:
    """AC-2 (FR-6): Carole cannot add Dave, Guest of Acme: refused, and Dave is not a member."""
    world = kb_world
    carole = world.client_as(world.carole, world.acme)
    response = carole.post(
        f"/api/knowledge-bases/{world.contrats.id}/members",
        json={"email": world.dave.email, "role": "reader"},
    )
    assert (response.status_code, response.json()) == (422, NOT_ELIGIBLE)
    assert world.dave.id not in members_of(world, world.acme, world.contrats.id)


def test_other_org_and_unknown_get_same_refusal(kb_world: World) -> None:
    """AC-13 (FR-6): Gina (Globex), an unknown address and Dave (Guest) get exactly the same
    answer (status, headers, body), and none of them becomes a member."""
    world = kb_world
    carole = world.client_as(world.carole, world.acme)
    path = f"/api/knowledge-bases/{world.contrats.id}/members"

    answers = [
        carole.post(path, json={"email": email, "role": "reader"})
        for email in (world.gina.email, "personne@inconnu.example", world.dave.email)
    ]

    first = answers[0]
    assert (first.status_code, first.json()) == (422, NOT_ELIGIBLE)
    for other in answers[1:]:
        assert other.status_code == first.status_code
        assert other.headers.multi_items() == first.headers.multi_items()
        assert other.content == first.content
    assert set(members_of(world, world.acme, world.contrats.id)) == {world.carole.id, world.eve.id}


def test_last_owner_cannot_leave_or_be_demoted(kb_world: World) -> None:
    """AC-9 (FR-7): Carole, sole base Owner of « Contrats », can neither remove herself nor demote
    herself (409, refusal audited, nothing changed). Once she has made Eve a base Owner, she can
    demote herself to editor."""
    world = kb_world
    before = world.audit(world.acme)
    carole = world.client_as(world.carole, world.acme)
    members = f"/api/knowledge-bases/{world.contrats.id}/members"
    me = f"{members}/{world.carole.id}"

    left = carole.delete(me)
    demoted = carole.put(me, json={"role": "editor"})

    assert (left.status_code, left.json()) == (409, LAST_OWNER)
    assert (demoted.status_code, demoted.json()) == (409, LAST_OWNER)
    assert members_of(world, world.acme, world.contrats.id)[world.carole.id] == "owner"
    target, carole_id = str(world.contrats.id), str(world.carole.id)
    assert entries_since(world, world.acme, before) == [
        (
            world.carole.id,
            "kb_member.removed",
            "denied",
            "knowledge_base",
            target,
            {"user_id": carole_id, "role": "owner", "reason": "last_knowledge_base_owner"},
        ),
        (
            world.carole.id,
            "kb_member.role_changed",
            "denied",
            "knowledge_base",
            target,
            {
                "user_id": carole_id,
                "from_role": "owner",
                "to_role": "editor",
                "reason": "last_knowledge_base_owner",
            },
        ),
    ]

    named = carole.put(f"{members}/{world.eve.id}", json={"role": "owner"})
    assert named.status_code == 200, named.text
    now_editor = carole.put(me, json={"role": "editor"})
    assert now_editor.status_code == 200, now_editor.text
    assert members_of(world, world.acme, world.contrats.id) == {
        world.carole.id: "editor",
        world.eve.id: "owner",
    }
    # Eve is now the last base Owner: she cannot leave either.
    eve = world.client_as(world.eve, world.acme)
    assert eve.delete(f"{members}/{world.eve.id}").json() == LAST_OWNER


def test_already_a_member_conflict(kb_world: World) -> None:
    """Adding a member twice is a conflict (409): the role in place does not change."""
    world = kb_world
    before = world.audit(world.acme)
    carole = world.client_as(world.carole, world.acme)
    response = carole.post(
        f"/api/knowledge-bases/{world.contrats.id}/members",
        json={"email": world.eve.email, "role": "owner"},
    )
    assert (response.status_code, response.json()) == (409, ALREADY_A_MEMBER)
    assert members_of(world, world.acme, world.contrats.id)[world.eve.id] == "reader"
    assert world.audit(world.acme) == before


def test_person_leaving_while_being_added_is_not_eligible(
    kb_world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Race « add a base member / leave the organization » (found in T026): Bob is found eligible,
    then his departure from Acme commits before the base membership is written. The insert then
    meets the foreign key to `memberships`: the answer is the 422 of any person who is not
    eligible (same body), never a 500; nothing is written nor audited."""
    world = kb_world
    before = world.audit(world.acme)
    real_find_eligible = knowledge_bases.find_eligible

    async def find_then_departure_commits(*args: Any, **kwargs: Any) -> uuid.UUID | None:
        found = await real_find_eligible(*args, **kwargs)
        assert found == world.bob.id
        world.execute(  # another connection: the departure, committed meanwhile
            world.acme,
            "DELETE FROM memberships WHERE organization_id = %s AND user_id = %s",
            world.acme,
            world.bob.id,
        )
        return found

    monkeypatch.setattr(knowledge_bases, "find_eligible", find_then_departure_commits)
    carole = world.client_as(world.carole, world.acme)

    response = carole.post(
        f"/api/knowledge-bases/{world.contrats.id}/members",
        json={"email": world.bob.email, "role": "reader"},
    )

    assert (response.status_code, response.json()) == (422, NOT_ELIGIBLE)
    assert set(members_of(world, world.acme, world.contrats.id)) == {world.carole.id, world.eve.id}
    assert world.audit(world.acme) == before


@pytest.mark.parametrize("method", ["PUT", "DELETE"])
def test_change_or_remove_a_non_member_is_not_found(kb_world: World, method: str) -> None:
    """Bob (Acme, not a member of « Contrats »), Gina (Globex) and an unknown id: the same 404."""
    world = kb_world
    carole = world.client_as(world.carole, world.acme)
    members = f"/api/knowledge-bases/{world.contrats.id}/members"
    body = {"role": "editor"} if method == "PUT" else None

    answers = [
        carole.request(method, f"{members}/{user_id}", json=body)
        for user_id in (world.bob.id, world.gina.id, uuid.uuid4())
    ]

    for answer in answers:
        assert (answer.status_code, answer.json()) == (404, MEMBER_NOT_FOUND)
        assert answer.content == answers[0].content
    assert set(members_of(world, world.acme, world.contrats.id)) == {world.carole.id, world.eve.id}


def test_role_change_effective_next_request(kb_world: World) -> None:
    """FR-8: Eve's next request, in the same session, sees her new base role; once removed, the
    base answers to her as a base that does not exist."""
    world = kb_world
    carole = world.client_as(world.carole, world.acme)
    eve = world.client_as(world.eve, world.acme)
    base = f"/api/knowledge-bases/{world.contrats.id}"
    assert eve.get(base).json()["permissions"] == ["kb:read"]

    assert carole.put(f"{base}/members/{world.eve.id}", json={"role": "editor"}).status_code == 200
    assert eve.get(base).json()["permissions"] == ["kb:read", "kb:write"]
    assert eve.get("/api/knowledge-bases").json()[0]["my_role"] == "editor"

    assert carole.delete(f"{base}/members/{world.eve.id}").status_code == 204
    gone = eve.get(base)
    assert (gone.status_code, gone.json()) == (404, KB_NOT_FOUND)
    assert eve.get(f"{base}/members").json() == KB_NOT_FOUND
    assert eve.get("/api/knowledge-bases").json() == []


@pytest.mark.parametrize("action", ["raise_own_role", "add_someone", "remove_someone"])
def test_member_cannot_raise_own_role(kb_world: World, action: str) -> None:
    """FR-8: Eve, reader, cannot make herself an owner, nor manage the members: 403, audited with
    the base, nothing changed."""
    world = kb_world
    before = world.audit(world.acme)
    eve = world.client_as(world.eve, world.acme)
    members = f"/api/knowledge-bases/{world.contrats.id}/members"

    if action == "raise_own_role":
        response = eve.put(f"{members}/{world.eve.id}", json={"role": "owner"})
    elif action == "add_someone":
        response = eve.post(members, json={"email": world.bob.email, "role": "owner"})
    else:
        response = eve.delete(f"{members}/{world.carole.id}")

    assert (response.status_code, response.json()) == (403, PERMISSION_DENIED)
    assert members_of(world, world.acme, world.contrats.id) == {
        world.carole.id: "owner",
        world.eve.id: "reader",
    }
    assert entries_since(world, world.acme, before) == [
        (
            world.eve.id,
            "permission.denied",
            "denied",
            "knowledge_base",
            str(world.contrats.id),
            {"permission": "kb:manage", "knowledge_base_id": str(world.contrats.id)},
        )
    ]


def test_members_of_a_base_one_cannot_see_are_not_found(kb_world: World) -> None:
    """FR-4: Eve asks for the members of « RH » (not a member) and of « Ventes » (Globex): the
    answer of a base that does not exist, identical."""
    world = kb_world
    eve = world.client_as(world.eve, world.acme)
    answers = [
        eve.get(f"/api/knowledge-bases/{kb_id}/members")
        for kb_id in (world.rh.id, world.ventes.id, uuid.uuid4())
    ]
    for answer in answers:
        assert (answer.status_code, answer.json()) == (404, KB_NOT_FOUND)
        assert answer.content == answers[0].content


async def test_eligibility_filters_the_organization_explicitly(
    kb_world: World, request_db_factory: RequestDbFactory
) -> None:
    """Constitution X: the person added is looked for among the members of the active
    organization with an explicit filter, in addition to RLS. Under Acme's context, Eve is
    eligible in Acme and not found when Globex is asked for (RLS alone would find her)."""
    world = kb_world
    async with request_db_factory() as db:
        await db.set_user(world.carole.id, world.carole.email)
        await db.set_organization(world.acme)
        found = await knowledge_bases.find_eligible(db, world.acme, world.eve.email)
        crossed = await knowledge_bases.find_eligible(db, world.globex, world.eve.email)
        guest = await knowledge_bases.find_eligible(db, world.acme, world.dave.email)
    assert found == world.eve.id
    assert crossed is None
    assert guest is None


def kb_context(person: Person, kb: KnowledgeBase, role: KnowledgeBaseRole) -> KbContext:
    """The context `require_kb` would give `person`, a Member of the base's organization."""
    principal = Principal(
        user_id=person.id,
        email=person.email,
        email_normalized=person.email,
        name=person.name,
        picture_url=None,
        csrf_token=person.csrf_token,
        session_token_hash=b"",
    )
    org = OrgContext(principal, kb.organization_id, "?", Role.MEMBER, permissions_for(Role.MEMBER))
    return KbContext(org, kb.id, kb.name, kb.level, role, kb_permissions_for(role), "member")


@pytest.fixture
def widened_race(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pause each transaction right after it has read (and locked) the base Owners, so that the
    other one reaches the same step before anything is written. Without the lock, both read two
    Owners and both demotions go through; with it, the second waits for the first."""
    real: Callable[..., Awaitable[set[uuid.UUID]]] = knowledge_bases._lock_owners

    async def slow_lock_owners(db: object, ctx: object) -> set[uuid.UUID]:
        owners = await real(db, ctx)
        await asyncio.sleep(0.05)
        return owners

    monkeypatch.setattr(knowledge_bases, "_lock_owners", slow_lock_owners)


@pytest.mark.usefixtures("widened_race")
@pytest.mark.parametrize("action", ["demote", "remove"])
async def test_concurrent_owner_changes_keep_one_base_owner(
    kb_world: World, request_db_factory: RequestDbFactory, action: str
) -> None:
    """FR-7 (plan: base Owners read `FOR UPDATE`): Carole and Eve, both base Owners of
    « Projets », demote (or remove) each other at the same time on two connections: one change
    goes through, the other is refused with `last_knowledge_base_owner`, one Owner remains."""
    world = kb_world
    owner = KnowledgeBaseRole.OWNER
    projets = world.kb("Projets", world.acme, members={world.carole: "owner", world.eve: "owner"})

    async def change(actor: Person, target: Person) -> None:
        async with request_db_factory() as db:
            await db.set_user(actor.id, actor.email)
            await db.set_organization(world.acme)
            ctx = kb_context(actor, projets, owner)
            if action == "demote":
                await knowledge_bases.change_member_role(
                    db,
                    ctx,
                    user_id=target.id,
                    role=KnowledgeBaseRole.READER,
                    settings=settings_for_tests(),
                    now=world.now,
                )
            else:
                await knowledge_bases.remove_member(
                    db, ctx, user_id=target.id, settings=settings_for_tests(), now=world.now
                )

    results = await asyncio.gather(
        change(world.carole, world.eve), change(world.eve, world.carole), return_exceptions=True
    )

    errors = [r for r in results if isinstance(r, BaseException)]
    assert len(errors) == 1, results
    assert isinstance(errors[0], ApiError)
    assert (errors[0].status_code, errors[0].code) == (409, "last_knowledge_base_owner")
    roles = members_of(world, world.acme, projets.id)
    assert list(roles.values()).count("owner") == 1


# --- T026: leaving the organization (FR-9) ---


def kb_memberships_of(world: World, org: uuid.UUID, person: Person) -> dict[uuid.UUID, str]:
    """{base id: base role} of `person` in `org`."""
    rows = world.query(
        org,
        "SELECT knowledge_base_id, role FROM knowledge_base_members"
        " WHERE organization_id = %s AND user_id = %s",
        org,
        person.id,
    )
    return {row["knowledge_base_id"]: row["role"] for row in rows}


def ownerless_names(world: World, admin: Person) -> list[str]:
    """The bases of Acme flagged « ownerless » in the administration view (FR-9, FR-10)."""
    view = world.client_as(admin, world.acme).get("/api/knowledge-bases/administration")
    assert view.status_code == 200, view.text
    return [item["name"] for item in view.json() if item["ownerless"]]


def lost_entries(person: Person, actor: Person, bases: dict[KnowledgeBase, str]) -> list[Any]:
    """The `kb_member.lost` entries of `person`'s base memberships, by base id."""
    return [
        (
            actor.id,
            "kb_member.lost",
            "success",
            "knowledge_base",
            str(kb.id),
            {"user_id": str(person.id), "role": role},
        )
        for kb, role in sorted(bases.items(), key=lambda item: item[0].id)
    ]


def ownerless_entry(actor: Person, kb: KnowledgeBase, last_owner: Person) -> Any:
    return (
        actor.id,
        "knowledge_base.ownerless",
        "success",
        "knowledge_base",
        str(kb.id),
        {"user_id": str(last_owner.id)},
    )


def test_departure_removes_memberships_and_base_becomes_ownerless(kb_world: World) -> None:
    """AC-11 (FR-9, FR-11, FR-66): Eve, sole base Owner of « Projets » (Carole reader) and reader
    of « Contrats », is removed from Acme by Bob: all her base memberships are gone, each loss is
    audited, « Projets » becomes ownerless (audited, flagged to Bob); Carole still reads
    « Projets ». Bob designates Carole base Owner: audited, the flag goes."""
    world = kb_world
    projets = world.kb("Projets", world.acme, members={world.eve: "owner", world.carole: "reader"})
    before = world.audit(world.acme)
    bob = world.client_as(world.bob, world.acme)

    removed = bob.delete(f"/api/organization/members/{world.eve.id}")

    assert removed.status_code == 204, removed.text
    assert world.role_of(world.acme, world.eve) is None
    assert kb_memberships_of(world, world.acme, world.eve) == {}
    assert members_of(world, world.acme, projets.id) == {world.carole.id: "reader"}
    assert entries_since(world, world.acme, before) == [
        *lost_entries(world.eve, world.bob, {world.contrats: "reader", projets: "owner"}),
        ownerless_entry(world.bob, projets, world.eve),
        (
            world.bob.id,
            "member.removed",
            "success",
            "member",
            str(world.eve.id),
            {"role": "member"},
        ),
    ]
    carole = world.client_as(world.carole, world.acme)
    still = carole.get(f"/api/knowledge-bases/{projets.id}")
    assert (still.status_code, still.json()["my_role"]) == (200, "reader")
    assert ownerless_names(world, world.bob) == ["Projets"]

    before = world.audit(world.acme)
    designated = bob.put(
        f"/api/knowledge-bases/{projets.id}/members/{world.carole.id}", json={"role": "owner"}
    )
    assert designated.status_code == 200, designated.text
    assert entries_since(world, world.acme, before) == [
        (
            world.bob.id,
            "knowledge_base.owner_designated",
            "success",
            "knowledge_base",
            str(projets.id),
            {"user_id": str(world.carole.id), "from_role": "reader", "to_role": "owner"},
        )
    ]
    assert ownerless_names(world, world.bob) == []
    assert carole.get(f"/api/knowledge-bases/{projets.id}").json()["my_role"] == "owner"


def test_ownerless_base_cannot_get_an_owner_from_its_members(kb_world: World) -> None:
    """FR-9: once « Projets » is ownerless, only the Owners and Admins of the organization can
    designate a base Owner: Carole, its reader, cannot make herself one (403)."""
    world = kb_world
    projets = world.kb("Projets", world.acme, members={world.eve: "owner", world.carole: "reader"})
    removed = world.client_as(world.bob, world.acme).delete(
        f"/api/organization/members/{world.eve.id}"
    )
    assert removed.status_code == 204, removed.text

    response = world.client_as(world.carole, world.acme).put(
        f"/api/knowledge-bases/{projets.id}/members/{world.carole.id}", json={"role": "owner"}
    )

    assert (response.status_code, response.json()) == (403, PERMISSION_DENIED)
    assert members_of(world, world.acme, projets.id) == {world.carole.id: "reader"}


def test_demotion_to_guest_removes_memberships(kb_world: World) -> None:
    """AC-12 (FR-9): Carole, sole base Owner of « Contrats », is made a Guest by Alice: her next
    request on « Contrats » is refused, her base memberships are gone (audited), « Contrats »
    is ownerless; Eve still reads it."""
    world = kb_world
    carole = world.client_as(world.carole, world.acme)
    contrats = f"/api/knowledge-bases/{world.contrats.id}"
    assert carole.get(contrats).status_code == 200
    before = world.audit(world.acme)

    demoted = world.client_as(world.alice, world.acme).patch(
        f"/api/organization/members/{world.carole.id}", json={"role": "guest"}
    )

    assert demoted.status_code == 200, demoted.text
    assert kb_memberships_of(world, world.acme, world.carole) == {}
    assert entries_since(world, world.acme, before) == [
        *lost_entries(world.carole, world.alice, {world.contrats: "owner"}),
        ownerless_entry(world.alice, world.contrats, world.carole),
        (
            world.alice.id,
            "member.role_changed",
            "success",
            "member",
            str(world.carole.id),
            {"from_role": "member", "to_role": "guest"},
        ),
    ]
    refused = carole.get(contrats)  # same session: no reconnection
    assert (refused.status_code, refused.json()) == (403, PERMISSION_DENIED)
    assert ownerless_names(world, world.alice) == ["Contrats"]
    eve = world.client_as(world.eve, world.acme).get(contrats)
    assert (eve.status_code, eve.json()["my_role"]) == (200, "reader")


def test_role_change_keeping_kb_use_keeps_memberships(kb_world: World) -> None:
    """FR-9 applies to a role WITHOUT `knowledge_bases:use` only: Carole made Admin keeps her
    base memberships, and nothing is lost in the audit log."""
    world = kb_world
    before = world.audit(world.acme)

    promoted = world.client_as(world.alice, world.acme).patch(
        f"/api/organization/members/{world.carole.id}", json={"role": "admin"}
    )

    assert promoted.status_code == 200, promoted.text
    assert kb_memberships_of(world, world.acme, world.carole) == {world.contrats.id: "owner"}
    assert [e[1] for e in entries_since(world, world.acme, before)] == ["member.role_changed"]


def test_leave_organization_revokes_memberships(kb_world: World) -> None:
    """FR-9: Eve leaves Acme herself: her memberships of « Contrats » (reader), « Projets » (sole
    base Owner) and « Archives » (base Owner with Alice) are gone, each loss audited with Eve as
    author; only « Projets » is ownerless; « Contrats » keeps Carole as base Owner."""
    world = kb_world
    projets = world.kb("Projets", world.acme, members={world.eve: "owner", world.carole: "editor"})
    archives = world.kb("Archives", world.acme, members={world.eve: "owner", world.alice: "owner"})
    before = world.audit(world.acme)

    left = world.client_as(world.eve, world.acme).post("/api/organization/leave")

    assert left.status_code == 204, left.text
    assert kb_memberships_of(world, world.acme, world.eve) == {}
    assert members_of(world, world.acme, world.contrats.id) == {world.carole.id: "owner"}
    assert members_of(world, world.acme, archives.id) == {world.alice.id: "owner"}
    lost = {world.contrats: "reader", projets: "owner", archives: "owner"}
    assert entries_since(world, world.acme, before) == [
        *lost_entries(world.eve, world.eve, lost),
        ownerless_entry(world.eve, projets, world.eve),
        (world.eve.id, "member.left", "success", "member", str(world.eve.id), {"role": "member"}),
    ]
    assert ownerless_names(world, world.bob) == ["Projets"]


def test_departure_keeps_memberships_in_other_organizations(kb_world: World) -> None:
    """FR-9 is about the bases of the organization left: Eve, also Member of Globex and reader of
    « Ventes », removed from Acme, keeps « Ventes »; nothing is written in Globex's audit log."""
    world = kb_world
    world.add_member(world.globex, world.eve, "member")
    world.execute(
        world.globex,
        "INSERT INTO knowledge_base_members (organization_id, knowledge_base_id, user_id, role,"
        " created_at, updated_at) VALUES (%s, %s, %s, 'reader', %s, %s)",
        world.globex,
        world.ventes.id,
        world.eve.id,
        world.now,
        world.now,
    )
    globex_before = world.audit(world.globex)

    removed = world.client_as(world.bob, world.acme).delete(
        f"/api/organization/members/{world.eve.id}"
    )

    assert removed.status_code == 204, removed.text
    assert kb_memberships_of(world, world.acme, world.eve) == {}
    assert kb_memberships_of(world, world.globex, world.eve) == {world.ventes.id: "reader"}
    assert world.audit(world.globex) == globex_before
