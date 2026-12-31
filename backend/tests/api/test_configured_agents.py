"""Management of the configured agents (spec 009, phase 2; plan « Contrat API », « Permissions »,
« Effet des suppressions », « Verrous »): creation, change, shares, administration, departures.

Who may do what, for each scope, is in `test_configured_agent_access.py`.
"""

import asyncio
import threading
import time
import uuid
from collections.abc import Callable
from typing import Any

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient

from app.services import agent_drafts, audit, knowledge_bases, people
from tests.agent_drafts import change, draft_of, save, shown
from tests.api.test_require_kb import KB_NOT_FOUND, NOT_A_MEMBER, PERMISSION_DENIED, snapshot
from tests.conftest import connect_test_database
from tests.db.conftest import DEFAULT_MODEL_ID
from tests.factories import Agent, KnowledgeBase, Person, World

AGENTS = "/api/configured-agents"
AGENT_NOT_FOUND = {"code": "agent_not_found", "message": "Agent not found."}
NOT_ELIGIBLE = {
    "code": "person_not_eligible",
    "message": "This person is not eligible for this agent.",
}


def entries_since(world: World, before: list[dict[str, Any]]) -> list[tuple[Any, ...]]:
    """(author, action, outcome, target, details) of Acme's new audit entries, oldest first."""
    return [
        (e["actor_user_id"], e["action"], e["outcome"], e["target_id"], e["details"])
        for e in world.audit(world.acme)[len(before) :]
        if e["action"].startswith(("agent.", "permission."))
    ]


def agent_rows(world: World) -> list[dict[str, Any]]:
    return world.query(
        world.acme, "SELECT * FROM configured_agents WHERE organization_id = %s", world.acme
    )


def body(*bases: KnowledgeBase | uuid.UUID, **fields: Any) -> dict[str, Any]:
    """The smallest valid creation on `bases`, with `fields`."""
    ids = [str(base.id if isinstance(base, KnowledgeBase) else base) for base in bases]
    return {"kind": "rag", "name": "Juridique", "knowledge_base_ids": ids, **fields}


def other_session_waits(conn: psycopg.Connection) -> bool:
    waiting = conn.execute(
        "SELECT count(*) FROM pg_stat_activity"
        " WHERE datname = current_database() AND wait_event_type = 'Lock'"
    ).fetchone()
    conn.commit()
    return waiting is not None and waiting[0] > 0


def race(
    monkeypatch: pytest.MonkeyPatch,
    moment: str,
    departure: Callable[[], httpx.Response],
    *,
    reads: tuple[Any, str] = (people, "lock_eligible"),
) -> Callable[[], httpx.Response]:
    """Run `departure` (another request) while the next operation reads the person it is about
    (`reads`: a module and its function): « before », it has committed when they are read;
    « after », it starts once they are read, and is given the time to finish unless a lock makes it
    wait. Returns what waits for the departure and gives its answer."""
    real = getattr(*reads)
    answers: list[httpx.Response] = []
    thread = threading.Thread(target=lambda: answers.append(departure()))

    async def lock_eligible(*args: Any, **kwargs: Any) -> Any:
        if moment == "before":
            thread.start()
            thread.join(10)
        found = await real(*args, **kwargs)
        if moment == "after":
            thread.start()
            with connect_test_database("TEST_DATABASE_URL") as conn:
                deadline = time.monotonic() + 30
                while thread.is_alive() and not other_session_waits(conn):
                    assert time.monotonic() < deadline
                    await asyncio.sleep(0.02)
        return found

    def finish() -> httpx.Response:
        thread.join(10)
        return answers[0]

    monkeypatch.setattr(*reads, lock_eligible)
    return finish


# --- creation (T005) ---


def test_member_creates_private_agent_guest_refused(kb_world: World) -> None:
    """AC-1 (FR-1, FR-2): Carole creates an agent on « Contrats »: she owns it, it is private, and
    she finds it in her list. Dave, a Guest, is refused, and it is logged."""
    world = kb_world
    before = world.audit(world.acme)
    carole = world.client_as(world.carole, world.acme)

    created = carole.post(
        AGENTS,
        json=body(world.contrats, name=" Suivi ", description="Préavis", instructions="Sois bref."),
    )

    assert created.status_code == 201, created.text
    (row,) = agent_rows(world)
    detail = {
        "id": str(row["id"]),
        "kind": "rag",
        "name": "Suivi",
        "description": "Préavis",
        "instructions": "Sois bref.",
        "default_model_id": None,
        "knowledge_bases": [{"id": str(world.contrats.id), "name": "Contrats"}],
        "suggested_questions": [],
        "version": 1,
        "draft": None,
        "shared_with_organization": False,
        "shares": [],
    }
    assert created.json() == detail
    assert (row["owner_user_id"], row["created_at"]) == (world.carole.id, world.now)
    assert carole.get(f"{AGENTS}/{row['id']}").json() == detail
    assert carole.get(AGENTS).json() == [
        {
            "id": str(row["id"]),
            "name": "Suivi",
            "description": "Préavis",
            "kind": "rag",
            "owner_name": world.carole.name,
            "is_owner": True,
            "readable_knowledge_bases": 1,
            "total_knowledge_bases": 1,
            "suggested_questions": [],
            "has_draft": False,
        }
    ]
    eve = world.client_as(world.eve, world.acme)
    assert eve.get(AGENTS).json() == []
    hidden = eve.get(f"{AGENTS}/{row['id']}")
    assert (hidden.status_code, hidden.json()) == (404, AGENT_NOT_FOUND)

    dave = world.client_as(world.dave, world.acme)
    refused = dave.post(AGENTS, json=body(world.contrats))
    assert (refused.status_code, refused.json()) == (403, PERMISSION_DENIED)
    assert agent_rows(world) == [row]
    assert entries_since(world, before) == [
        (
            world.carole.id,
            "agent.created",
            "success",
            str(row["id"]),
            {"agent_kind": "rag", "knowledge_base_ids": str(world.contrats.id)},
        ),
        (
            world.dave.id,
            "permission.denied",
            "denied",
            str(world.acme),
            {"permission": "configured_agents:create"},
        ),
    ]


@pytest.mark.parametrize(
    "change",
    [
        {"kind": "assistant"},
        {"tools": ["web_search"]},
        {"knowledge_base_ids": []},
        {"instructions": "x" * 4001},
    ],
    ids=["kind", "tool", "no_base", "too_long"],
)
def test_invalid_configuration_creates_nothing(kb_world: World, change: dict[str, Any]) -> None:
    """AC-2 (FR-2, FR-3). The other invalid values: `tests/test_configured_agent_schemas.py`."""
    world = kb_world
    carole = world.client_as(world.carole, world.acme)
    assert carole.post(AGENTS, json=body(world.contrats) | change).status_code == 422
    assert agent_rows(world) == []


@pytest.mark.parametrize("operation", ["create", "update"])
def test_unreadable_bases_answer_alike(kb_world: World, operation: str) -> None:
    """AC-3 (FR-4): a base Eve cannot read, one of Globex and one that does not exist get the same
    answer, next to a base she can read, and nothing is written. Bob, an Admin, knows the bases of
    Acme: he gets the explicit refusal of spec 004 (FR-13)."""
    world = kb_world
    eve, bob = (world.client_as(person, world.acme) for person in (world.eve, world.bob))
    existing = {
        client: world.agent(person, [world.contrats])
        for client, person in ((eve, world.eve), (bob, world.bob))
        if operation == "update"
    }
    before = [world.agent_row(agent) for agent in existing.values()]

    def plug(client: TestClient, base: KnowledgeBase | uuid.UUID) -> httpx.Response:
        request = body(world.contrats, base, name="Autre")
        if operation == "create":
            return client.post(AGENTS, json=request)
        del request["kind"]
        return save(client, existing[client].id, **request)

    answers = [plug(eve, base) for base in (world.rh, world.ventes, uuid.uuid4())]

    assert (answers[0].status_code, answers[0].json()) == (404, KB_NOT_FOUND)
    assert all(snapshot(answer) == snapshot(answers[0]) for answer in answers)
    known = plug(bob, world.rh)
    assert (known.status_code, known.json()) == (403, NOT_A_MEMBER)
    assert [world.agent_row(agent) for agent in existing.values()] == before
    assert len(agent_rows(world)) == len(existing)


def test_base_deleted_while_it_is_plugged_in(
    kb_world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The base is deleted once found readable, before it is written: the 404 of a missing base
    (foreign key), never a 500, and no agent."""
    world = kb_world
    real = knowledge_bases.require_readable

    async def readable_then_deleted(*args: Any, **kwargs: Any) -> Any:
        found = await real(*args, **kwargs)
        world.execute(world.acme, "DELETE FROM knowledge_bases WHERE id = %s", world.contrats.id)
        return found

    monkeypatch.setattr(knowledge_bases, "require_readable", readable_then_deleted)
    created = world.client_as(world.carole, world.acme).post(AGENTS, json=body(world.contrats))
    assert (created.status_code, created.json()) == (404, KB_NOT_FOUND)
    assert agent_rows(world) == []


@pytest.mark.parametrize("operation", ["create", "update"])
def test_default_model_is_allowed_and_available_when_chosen(
    kb_world: World, operation: str
) -> None:
    """FR-13: a default model outside the rules of the organization, and one allowed whose provider
    is no longer configured, get the same refusal, audited; an allowed one is kept. Once it is no
    longer allowed, nothing is published with it any more (spec 015, FR-8), until it is removed."""
    world = kb_world
    world.execute(
        world.acme,
        "UPDATE organizations SET allowed_model_ids = %s WHERE id = %s",
        [DEFAULT_MODEL_ID, "google_genai:gemini-test"],
        world.acme,
    )
    agent = world.agent(world.carole, [world.contrats]) if operation == "update" else None
    carole = world.client_as(world.carole, world.acme, settings={"google_api_key": None})
    before = world.audit(world.acme)

    def choose(model_id: str) -> httpx.Response:
        if agent is None:
            return carole.post(AGENTS, json=body(world.contrats, default_model_id=model_id))
        return change(carole, agent.id, default_model_id=model_id)

    refused = [choose(model_id) for model_id in ("openai:gpt-test", "google_genai:gemini-test")]
    assert (refused[0].status_code, refused[0].json()["code"]) == (403, "model_not_allowed")
    assert snapshot(refused[0]) == snapshot(refused[1])
    action = "agent.published" if agent else "agent.created"
    assert entries_since(world, before)[0] == (
        world.carole.id,
        action,
        "denied",
        str(agent.id) if agent else None,
        {"reason": "model_not_allowed", "model_id": "openai:gpt-test"},
    )

    chosen = choose(DEFAULT_MODEL_ID)
    assert chosen.is_success
    assert chosen.json()["default_model_id"] == DEFAULT_MODEL_ID
    world.execute(
        world.acme,
        "UPDATE organizations SET allowed_model_ids = %s, default_model_id = %s,"
        " confidential_model_ids = %s WHERE id = %s",
        ["openai:gpt-test"],
        "openai:gpt-test",
        [],
        world.acme,
    )
    agent_id = chosen.json()["id"]
    renamed = change(carole, agent_id, name="Suivi")
    assert (renamed.status_code, renamed.json()["code"]) == (403, "model_not_allowed")
    assert shown(carole, agent_id)["name"] == "Juridique"
    assert change(carole, agent_id, default_model_id=None).json()["name"] == "Suivi"


@pytest.mark.parametrize("moment", ["before", "after"])
def test_creation_during_demotion_leaves_no_guest_owner(
    kb_world: World, monkeypatch: pytest.MonkeyPatch, moment: str
) -> None:
    """Plan « Verrous »: Eve becomes a Guest while she creates an agent. Demoted first, she is
    refused; demoted afterwards, the demotion waits for the creation and releases the agent."""
    world = kb_world
    eve, alice = (world.client_as(person, world.acme) for person in (world.eve, world.alice))
    path = f"/api/organization/members/{world.eve.id}"
    finish = race(monkeypatch, moment, lambda: alice.patch(path, json={"role": "guest"}))

    created = eve.post(AGENTS, json=body(world.contrats))

    assert finish().status_code == 200
    assert world.role_of(world.acme, world.eve) == "guest"
    if moment == "before":
        assert (created.status_code, created.json()) == (403, PERMISSION_DENIED)
        assert agent_rows(world) == []
    else:
        assert created.status_code == 201
        assert [row["owner_user_id"] for row in agent_rows(world)] == [None]


# --- change (T006) ---


def test_owner_changes_configuration_and_scope(kb_world: World) -> None:
    """FR-5, FR-6, FR-22: Carole changes some fields and the bases, then shares the agent with the
    organization and takes the share back. The audit log names the fields, never their values."""
    world = kb_world
    projets = world.kb("Projets", world.acme, members={world.carole: "editor"})
    agent = world.agent(world.carole, [world.contrats], description="Avant")
    carole = world.client_as(world.carole, world.acme)
    path = f"{AGENTS}/{agent.id}"
    before = world.audit(world.acme)

    changed = change(
        carole,
        agent.id,
        name="Juridique",  # unchanged
        description="Après",
        instructions="Sois bref.",
        knowledge_base_ids=[str(projets.id)],
    )

    assert changed.status_code == 200, changed.text
    assert changed.json() == carole.get(path).json()
    row = world.agent_row(agent)
    assert row is not None
    assert (row["name"], row["description"], row["instructions"], row["bases"]) == (
        "Juridique",
        "Après",
        "Sois bref.",
        {projets.id},
    )
    for shared in (True, False):
        scoped = carole.patch(path, json={"shared_with_organization": shared})
        assert scoped.json()["shared_with_organization"] is shared
    organization = {"scope": "organization"}
    assert entries_since(world, before) == [
        (
            world.carole.id,
            action,
            "success",
            str(agent.id),
            details,
        )
        for action, details in (
            (
                "agent.published",
                {"version": 2, "fields": "description,instructions,knowledge_base_ids"},
            ),
            ("agent.shared", organization),
            ("agent.unshared", organization),
        )
    ]


def test_owner_keeps_and_unplugs_inaccessible_base(kb_world: World) -> None:
    """AC-20 (FR-19): Eve no longer reads « Contrats »: it stays plugged into her agent, without
    its name; she may change the rest, unplug it, and not plug it in again."""
    world = kb_world
    projets = world.kb("Projets", world.acme, members={world.eve: "owner"})
    agent = world.agent(world.eve, [world.contrats, projets])
    world.execute(
        world.acme,
        "DELETE FROM knowledge_base_members WHERE knowledge_base_id = %s AND user_id = %s",
        world.contrats.id,
        world.eve.id,
    )
    eve = world.client_as(world.eve, world.acme)
    path = f"{AGENTS}/{agent.id}"
    both = [str(world.contrats.id), str(projets.id)]

    seen = eve.get(path)
    assert seen.json()["knowledge_bases"] == [
        {"id": str(projets.id), "name": "Projets"},
        {"id": str(world.contrats.id), "name": None},
    ]
    (summary,) = eve.get(AGENTS).json()
    assert (summary["readable_knowledge_bases"], summary["total_knowledge_bases"]) == (1, 2)
    renamed = change(eve, agent.id, name="Suivi", knowledge_base_ids=both)
    assert renamed.json() == seen.json() | {"name": "Suivi", "version": 2}
    assert "Contrats" not in seen.text + renamed.text

    unplugged = change(eve, agent.id, knowledge_base_ids=both[1:])
    assert unplugged.json()["knowledge_bases"] == [{"id": str(projets.id), "name": "Projets"}]
    again = save(eve, agent.id, knowledge_base_ids=both)
    assert (again.status_code, again.json()) == (404, KB_NOT_FOUND)


def test_unchanged_update_writes_nothing(kb_world: World) -> None:
    """Plan « Audit et usage »: the same values, the bases in another order, the same share. No
    draft is made of it (spec 015, FR-4)."""
    world = kb_world
    projets = world.kb("Projets", world.acme, members={world.carole: "owner"})
    agent = world.agent(world.carole, [world.contrats, projets], instructions="Sois bref.")
    row, before = world.agent_row(agent), world.audit(world.acme)
    carole = world.client_as(world.carole, world.acme)
    path = f"{AGENTS}/{agent.id}"
    detail = carole.get(path).json()
    world.clock.advance(minutes=1)

    bases = [base["id"] for base in reversed(detail["knowledge_bases"])]
    for answer in (
        carole.put(f"{path}/draft", json=draft_of(detail, knowledge_base_ids=bases)),
        carole.patch(path, json={"shared_with_organization": False}),
    ):
        assert (answer.status_code, answer.json()) == (200, detail)

    assert world.agent_row(agent) == row
    assert world.audit(world.acme) == before


# --- shares by name (T007) ---


def test_share_with_foreign_or_unknown_person(kb_world: World) -> None:
    """AC-5 (FR-7): Gina, of Globex, and an unknown address get the same answer and nothing is
    shared. Eve, of Acme, gets the agent until it is taken back."""
    world = kb_world
    agent = world.agent(world.carole, [world.contrats])
    carole, eve = (world.client_as(person, world.acme) for person in (world.carole, world.eve))
    path = f"{AGENTS}/{agent.id}/shares"
    before = world.audit(world.acme)

    refused = [
        carole.post(path, json={"email": email})
        for email in (world.gina.email, "personne@example.com")
    ]
    assert (refused[0].status_code, refused[0].json()) == (422, NOT_ELIGIBLE)
    assert all(snapshot(answer) == snapshot(refused[0]) for answer in refused)
    assert world.agent_row(agent)["shares"] == set()  # type: ignore[index]
    assert world.audit(world.acme) == before

    shared = carole.post(path, json={"email": world.eve.email.upper()})
    share = {"user_id": str(world.eve.id), "name": world.eve.name, "email": world.eve.email}
    assert (shared.status_code, shared.json()) == (201, share)
    assert carole.get(f"{AGENTS}/{agent.id}").json()["shares"] == [share]
    (summary,) = eve.get(AGENTS).json()
    assert (summary["id"], summary["is_owner"]) == (str(agent.id), False)
    for email in (world.eve.email, world.carole.email):  # already shared, and its own owner
        again = carole.post(path, json={"email": email})
        assert (again.status_code, again.json()["code"]) == (409, "agent_already_shared")

    assert carole.delete(f"{path}/{world.eve.id}").status_code == 204
    assert eve.get(AGENTS).json() == []
    missing = [carole.delete(f"{path}/{user}") for user in (world.eve.id, world.gina.id)]
    assert (missing[0].status_code, missing[0].json()["code"]) == (404, "share_not_found")
    assert snapshot(missing[0]) == snapshot(missing[1])
    details = {"scope": "person", "user_id": str(world.eve.id)}
    assert entries_since(world, before) == [
        (world.carole.id, action, "success", str(agent.id), details)
        for action in ("agent.shared", "agent.unshared")
    ]


def test_sharing_never_adds_a_base_member(kb_world: World) -> None:
    """FR-8 (ADR-0012): shared with Bob by name, then with the organization, the agent gives him no
    right on « Contrats »: he is told that he reads none of its bases, and which one is not told."""
    world = kb_world
    members = "SELECT * FROM knowledge_base_members ORDER BY knowledge_base_id, user_id"
    before = world.query(world.acme, members)
    agent = world.agent(world.carole, [world.contrats])
    carole, bob = (world.client_as(person, world.acme) for person in (world.carole, world.bob))

    shared = carole.post(f"{AGENTS}/{agent.id}/shares", json={"email": world.bob.email})
    assert shared.status_code == 201
    scoped = carole.patch(f"{AGENTS}/{agent.id}", json={"shared_with_organization": True})
    assert scoped.status_code == 200

    mine = bob.get(AGENTS)
    assert [(a["readable_knowledge_bases"], a["total_knowledge_bases"]) for a in mine.json()] == [
        (0, 1)
    ]
    assert "Contrats" not in mine.text and str(world.contrats.id) not in mine.text
    assert world.query(world.acme, members) == before


@pytest.mark.parametrize("moment", ["before", "after"])
def test_share_during_departure(
    kb_world: World, monkeypatch: pytest.MonkeyPatch, moment: str
) -> None:
    """Plan « Verrous »: Eve is removed from Acme while Carole shares an agent with her. Removed
    first, she is not eligible; removed afterwards, her removal waits for the share and takes it
    away: it neither fails nor leaves a share behind."""
    world = kb_world
    agent = world.agent(world.carole, [world.contrats])
    carole, alice = (world.client_as(person, world.acme) for person in (world.carole, world.alice))
    removal = f"/api/organization/members/{world.eve.id}"
    finish = race(monkeypatch, moment, lambda: alice.delete(removal))

    shared = carole.post(f"{AGENTS}/{agent.id}/shares", json={"email": world.eve.email})

    assert finish().status_code == 204
    if moment == "before":
        assert (shared.status_code, shared.json()) == (422, NOT_ELIGIBLE)
    else:
        assert shared.status_code == 201
    assert world.agent_row(agent)["shares"] == set()  # type: ignore[index]


def test_operator_limit_of_bases_applies(kb_world: World) -> None:
    """`RAG_MAX_KNOWLEDGE_BASES`, below the bound of the contract, limits an agent as it limits a
    request to `rag`: neither created nor extended above it (422, nothing written). An agent made
    before the limit was lowered can still be renamed, and lose bases one at a time."""
    world = kb_world
    carole_owns = {world.carole: "owner"}
    bases = [
        world.contrats,
        *(world.kb(f"Base {i}", world.acme, members=carole_owns) for i in range(3)),
    ]
    old = world.agent(world.carole, bases)
    small = world.agent(world.carole, bases[:2], name="Petit")
    carole = world.client_as(world.carole, world.acme, settings={"rag_max_knowledge_bases": 2})
    refusal = {
        "code": "knowledge_bases_required",
        "message": "This agent needs 1 to 2 distinct knowledge bases.",
    }
    before = world.audit(world.acme)

    def plug(agent: Agent, *wanted: KnowledgeBase, **fields: Any) -> httpx.Response:
        given = {"knowledge_base_ids": [str(base.id) for base in wanted], **fields}
        return change(carole, agent.id, **given)

    for refused in (
        carole.post(AGENTS, json=body(*bases[:3])),
        plug(small, *bases[:3], name="Grand"),
        plug(old, *bases[:2], world.kb("Autre", world.acme, members=carole_owns)),
    ):
        assert (refused.status_code, refused.json()) == (422, refusal)
    assert entries_since(world, before) == []
    assert {row["name"] for row in agent_rows(world)} == {old.name, "Petit"}

    assert carole.post(AGENTS, json=body(*bases[:2])).status_code == 201
    assert change(carole, old.id, name="Ancien").status_code == 200
    assert plug(old, *bases[:3]).status_code == 200


# --- administration (T008) ---


def test_new_owner_loses_the_share_they_had(kb_world: World) -> None:
    """The share by name of the person designated as owner ends with the designation, audited: the
    agent is not said to be shared, and they keep nothing if it changes hands again. The shares of
    the others stay."""
    world = kb_world
    agent = world.agent(world.alice, [world.contrats], shared_with=[world.eve])
    paie = world.agent(
        world.alice, [world.contrats], name="Paie", shared_with=[world.eve, world.dave]
    )
    bob, eve = (world.client_as(person, world.acme) for person in (world.bob, world.eve))
    before = world.audit(world.acme)

    def designate(target: Agent, person: Person) -> dict[str, Any]:
        path = f"{AGENTS}/{target.id}/owner"
        answer = bob.put(path, json={"user_id": str(person.id)})
        assert answer.status_code == 200
        item: dict[str, Any] = answer.json()
        return item

    assert designate(agent, world.eve)["scope"] == "private"
    assert eve.get(f"{AGENTS}/{agent.id}").json()["shares"] == []
    assert designate(paie, world.eve)["scope"] == "people"
    assert world.agent_row(paie)["shares"] == {world.dave.id}  # type: ignore[index]
    taken = [e for e in entries_since(world, before) if e[1] == "agent.unshared"]
    details = {"scope": "person", "user_id": str(world.eve.id), "reason": "became_owner"}
    assert taken == [
        (world.bob.id, "agent.unshared", "success", str(target.id), details)
        for target in (agent, paie)
    ]

    designate(agent, world.carole)
    assert eve.get(f"{AGENTS}/{agent.id}").status_code == 404
    assert str(agent.id) not in {found["id"] for found in eve.get(AGENTS).json()}


def test_administrator_manages_without_reading(kb_world: World) -> None:
    """AC-17 (FR-16, P4): Bob, an Admin with whom nothing is shared, sees every agent of Acme with
    exactly the planned fields, and may not read one. He designates Carole, not Dave (a Guest) nor
    Gina; then himself, which opens the instructions to him and is audited; then deletes it."""
    world = kb_world
    texts = {"description": "Réservé au service", "instructions": "Consigne privée"}
    agent = world.agent(world.alice, [world.contrats, world.rh], **texts)
    ownerless = world.agent(None, [world.rh], name="Paie", shared_with=[world.eve])
    shared = world.agent(
        world.carole, [world.contrats], name="Suivi", shared_with_organization=True
    )
    world.agent(world.gina, [world.ventes])
    alice, bob = (world.client_as(person, world.acme) for person in (world.alice, world.bob))
    path = f"{AGENTS}/{agent.id}"
    before = world.audit(world.acme)

    def item(of: Agent, owner: Person | None, scope: str) -> dict[str, Any]:
        return {
            "id": str(of.id),
            "name": of.name,
            "kind": "rag",
            "owner": owner and {"user_id": str(owner.id), "name": owner.name},
            "scope": scope,
            "created_at": world.now.isoformat().replace("+00:00", "Z"),
        }

    assert bob.get(f"{AGENTS}/administration").json() == [
        item(agent, world.alice, "private"),
        item(ownerless, None, "people"),
        item(shared, world.carole, "organization"),
    ]
    unread = bob.get(path)
    assert (unread.status_code, unread.json()) == (404, AGENT_NOT_FOUND)
    assert [found["id"] for found in bob.get(AGENTS).json()] == [str(shared.id)]

    def designate(user_id: uuid.UUID) -> httpx.Response:
        return bob.put(f"{path}/owner", json={"user_id": str(user_id)})

    refused = [designate(user) for user in (world.dave.id, world.gina.id, uuid.uuid4())]
    assert (refused[0].status_code, refused[0].json()) == (422, NOT_ELIGIBLE)
    assert all(snapshot(answer) == snapshot(refused[0]) for answer in refused)
    assert entries_since(world, before) == []
    for _ in range(2):  # the second time, she already owns it: nothing is written
        assert designate(world.carole.id).json() == item(agent, world.carole, "private")
    assert alice.get(path).status_code == 404
    assert bob.get(path).status_code == 404

    assert designate(world.bob.id).json() == item(agent, world.bob, "private")
    assert {field: bob.get(path).json()[field] for field in texts} == texts
    assert bob.delete(path).status_code == 204
    assert world.agent_row(agent) is None
    assert bob.delete(f"{AGENTS}/{ownerless.id}").status_code == 204

    people = {key: str(person.id) for key, person in world.people.items()}
    assert entries_since(world, before) == [
        (world.bob.id, action, "success", str(target.id), details)
        for action, target, details in (
            (
                "agent.owner_changed",
                agent,
                {"from_user_id": people["alice"], "user_id": people["carole"]},
            ),
            (
                "agent.owner_changed",
                agent,
                {"from_user_id": people["carole"], "user_id": people["bob"]},
            ),
            ("agent.admin_access", agent, {"user_id": people["bob"]}),
            ("agent.deleted", agent, {"by_administrator": False}),  # he owned it by then
            ("agent.deleted", ownerless, {"by_administrator": True}),
        )
    ]


@pytest.mark.parametrize("moment", ["before", "after"])
def test_designation_during_demotion(
    kb_world: World, monkeypatch: pytest.MonkeyPatch, moment: str
) -> None:
    """Plan « Verrous »: Eve becomes a Guest while Bob designates her. Demoted first, she is not
    eligible; demoted afterwards, the demotion waits, then releases the agent she was given."""
    world = kb_world
    agent = world.agent(world.carole, [world.contrats])
    bob, alice = (world.client_as(person, world.acme) for person in (world.bob, world.alice))
    role = f"/api/organization/members/{world.eve.id}"
    finish = race(monkeypatch, moment, lambda: alice.patch(role, json={"role": "guest"}))

    designated = bob.put(f"{AGENTS}/{agent.id}/owner", json={"user_id": str(world.eve.id)})

    assert finish().status_code == 200
    owner = world.agent_row(agent)["owner_user_id"]  # type: ignore[index]
    if moment == "before":
        assert (designated.status_code, designated.json()) == (422, NOT_ELIGIBLE)
        assert owner == world.carole.id
    else:
        assert designated.status_code == 200
        assert owner is None


def test_owner_replaced_during_a_change_is_refused(
    kb_world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The owner is read again on the locked agent: Bob replaces Carole after the gate let her
    change in, and she gets the 404 of an agent she has no access to; nothing changes."""
    world = kb_world
    agent = world.agent(world.carole, [world.contrats])
    bob, carole = (world.client_as(person, world.acme) for person in (world.bob, world.carole))
    real_save = agent_drafts.save
    opened = draft_of(shown(carole, agent.id), name="Autre")

    async def replaced_then_save(*args: Any, **kwargs: Any) -> Any:
        owner = {"user_id": str(world.eve.id)}
        assert bob.put(f"{AGENTS}/{agent.id}/owner", json=owner).status_code == 200
        return await real_save(*args, **kwargs)

    monkeypatch.setattr(agent_drafts, "save", replaced_then_save)
    refused = carole.put(f"{AGENTS}/{agent.id}/draft", json=opened)

    assert (refused.status_code, refused.json()) == (404, AGENT_NOT_FOUND)
    row = world.agent_row(agent)
    assert row is not None
    assert (row["name"], row["owner_user_id"]) == (agent.name, world.eve.id)


# --- departures (T004) ---


def depart(world: World, operation: str) -> httpx.Response:
    """Eve leaves Acme, is removed from it, or becomes a Guest."""
    if operation == "leave":
        return world.client_as(world.eve, world.acme).post("/api/organization/leave")
    alice = world.client_as(world.alice, world.acme)
    path = f"/api/organization/members/{world.eve.id}"
    if operation == "remove":
        return alice.delete(path)
    return alice.patch(path, json={"role": "guest"})


@pytest.mark.parametrize("operation", ["leave", "remove", "demote"])
def test_departure_releases_agents_and_shares(
    kb_world: World, monkeypatch: pytest.MonkeyPatch, operation: str
) -> None:
    """AC-20 (FR-19): when Eve leaves Acme, is removed or becomes a Guest, her agent is left
    « ownerless », still shared with Alice, and she loses the shares she received; nothing else
    changes, in Acme nor in Globex. When the operation fails afterwards, everything is undone."""
    world = kb_world
    world.add_member(world.globex, world.eve, "member")
    hers = world.agent(world.eve, [world.contrats], name="Suivi", shared_with=[world.alice])
    received = world.agent(
        world.alice, [world.contrats, world.rh], shared_with=[world.eve, world.carole]
    )
    elsewhere = [
        world.agent(world.eve, [world.ventes]),
        world.agent(world.gina, [world.ventes], shared_with=[world.eve]),
    ]
    agents = [hers, received, *elsewhere]
    rows = [world.agent_row(agent) for agent in agents]
    before = world.audit(world.acme)
    real_record = audit.record

    async def failing_record(db: Any, **entry: Any) -> int:
        if entry["action"].startswith("member."):
            raise RuntimeError("failure after the release")
        return await real_record(db, **entry)

    with monkeypatch.context() as patch:
        patch.setattr(audit, "record", failing_record)
        with pytest.raises(RuntimeError, match="after the release"):
            depart(world, operation)
    assert [world.agent_row(agent) for agent in agents] == rows
    assert world.audit(world.acme) == before
    assert world.role_of(world.acme, world.eve) == "member"

    assert depart(world, operation).is_success

    assert world.agent_row(hers) == rows[0] | {"owner_user_id": None, "updated_at": world.now}
    assert world.agent_row(received) == rows[1] | {"shares": {world.carole.id}}
    assert [world.agent_row(agent) for agent in elsewhere] == rows[2:]
    actor = world.eve if operation == "leave" else world.alice
    eve = str(world.eve.id)
    reason = "role_changed" if operation == "demote" else "left_organization"
    lost = {"scope": "person", "user_id": eve, "reason": reason}
    assert entries_since(world, before) == [
        (actor.id, "agent.unshared", "success", str(received.id), lost),
        (actor.id, "agent.ownerless", "success", str(hers.id), {"user_id": eve}),
    ]
