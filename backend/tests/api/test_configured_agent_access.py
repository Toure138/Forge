"""Who may do what with a configured agent (spec 009, T009; plan « Actions sur un agent »): every
scope, person and action, and the answers for an agent one may not see.
"""

import logging
import uuid
from collections.abc import Callable

import httpx
import pytest
from fastapi.testclient import TestClient

from app.auth.dependencies import Principal
from app.core.authz import OrgContext, Role, permissions_for
from app.core.errors import ApiError
from app.db import tables
from app.services import configured_agents
from tests.api.test_configured_agents import AGENT_NOT_FOUND, AGENTS, body
from tests.api.test_require_kb import PERMISSION_DENIED, security_events, snapshot
from tests.conftest import RequestDbFactory
from tests.factories import Agent, Person, World

# action -> (permission checked, request on the agent's path)
Action = Callable[[TestClient, str, World], httpx.Response]
ACTIONS: dict[str, tuple[str, Action]] = {
    "read": ("agent:manage", lambda c, path, _: c.get(path)),
    "change": ("agent:manage", lambda c, path, _: c.patch(path, json={"name": "Autre"})),
    "share": (
        "agent:manage",
        lambda c, path, w: c.post(f"{path}/shares", json={"email": w.alice.email}),
    ),
    "unshare": ("agent:manage", lambda c, path, w: c.delete(f"{path}/shares/{w.dave.id}")),
    "delete": ("agent:delete", lambda c, path, _: c.delete(path)),
    "assign": (
        "agent:assign_owner",
        lambda c, path, w: c.put(f"{path}/owner", json={"user_id": str(w.eve.id)}),
    ),
    "models": ("agent:run", lambda c, path, _: c.get(f"{path}/models")),
    "ask": ("agent:run", lambda c, path, _: c.post(f"{path}/stream", json={"message": "Quoi ?"})),
}
MANAGE = {"read", "change", "share", "unshare"}
ADMINISTER = {"delete", "assign"}
RUN = {"models", "ask"}  # for exactly those who find the agent in their list

# FR-5, FR-6, FR-15, FR-16, written out: (scope, person) -> (finds it in their list, may do). The
# agent is Carole's. Eve and Dave are named in « people » and « organization », Hugo (a Member), Bob
# and Alice never are; nobody is in « organization_only ». Dave is a Guest: only being named opens
# an agent to him, shared with the organization or not (P2).
EXPECTED: dict[tuple[str, str], tuple[bool, set[str]]] = {
    ("private", "carole"): (True, MANAGE | {"delete"}),
    ("private", "eve"): (False, set()),
    ("private", "hugo"): (False, set()),
    ("private", "bob"): (False, ADMINISTER),
    ("private", "alice"): (False, ADMINISTER),
    ("private", "dave"): (False, set()),
    ("people", "carole"): (True, MANAGE | {"delete"}),
    ("people", "eve"): (True, set()),
    ("people", "hugo"): (False, set()),
    ("people", "bob"): (False, ADMINISTER),
    ("people", "alice"): (False, ADMINISTER),
    ("people", "dave"): (True, set()),
    ("organization", "carole"): (True, MANAGE | {"delete"}),
    ("organization", "eve"): (True, set()),
    ("organization", "hugo"): (True, set()),
    ("organization", "bob"): (True, ADMINISTER),
    ("organization", "alice"): (True, ADMINISTER),
    ("organization", "dave"): (True, set()),
    ("organization_only", "eve"): (True, set()),
    ("organization_only", "dave"): (False, set()),
}


@pytest.mark.parametrize(("scope", "key"), EXPECTED, ids=["-".join(case) for case in EXPECTED])
def test_scope_person_action_matrix(kb_world: World, scope: str, key: str) -> None:
    """AC-4: each action on an agent of its own. Refused, it changes nothing: 403, audited, for a
    person who may run the agent; the 404 of a missing agent for anyone else."""
    world = kb_world
    world.add_kb_member(world.contrats, world.dave, "reader")
    world.add_member(
        world.acme, world.add_person("hugo", "Hugo Faure", "hugo@acme.example"), "member"
    )
    person = world.people[key]
    client = world.client_as(person, world.acme)
    listed, allowed = EXPECTED[scope, key]
    allowed = allowed | (RUN if listed else set())
    reads_the_base = key in {"carole", "eve", "dave"}

    def agent() -> Agent:
        return world.agent(
            world.carole,
            [world.contrats],
            shared_with=[world.eve, world.dave] if scope in ("people", "organization") else [],
            shared_with_organization=scope in ("organization", "organization_only"),
        )

    found = agent()
    assert [a["id"] for a in client.get(AGENTS).json()] == ([str(found.id)] if listed else [])

    for action, (permission, call) in ACTIONS.items():
        target = agent()
        row, entries = world.agent_row(target), len(world.audit(world.acme))
        answer = call(client, f"{AGENTS}/{target.id}", world)
        if action in RUN and listed and not reads_the_base:
            # The agent opens, never its base (FR-8).
            assert (answer.status_code, answer.json()["code"]) == (
                409,
                "no_readable_agent_knowledge_base",
            )
            continue
        if action in allowed:
            nobody_named = scope == "private" and action == "unshare"
            assert answer.is_success or (nobody_named and "share_not_found" in answer.text), action
            continue
        assert world.agent_row(target) == row, action
        denials = [
            (e["action"], e["target_id"], e["details"]) for e in world.audit(world.acme)[entries:]
        ]
        if listed:
            assert (answer.status_code, answer.json()) == (403, PERMISSION_DENIED), action
            assert denials == [
                ("permission.denied", str(target.id), {"permission": permission}),
            ]
        else:
            assert (answer.status_code, answer.json()) == (404, AGENT_NOT_FOUND), action
            assert denials == []


def test_guest_who_still_owns_an_agent_neither_reads_nor_changes_it(kb_world: World) -> None:
    """Were a Guest ever left as the owner of an agent (`release_person` and the locks prevent it),
    he could not read its instructions, change it nor share it: `agent:manage` needs
    `configured_agents:create`. The plan leaves an owner `agent:run`, on the bases he reads (none
    here), and `agent:delete`."""
    world = kb_world
    agent = world.agent(world.dave, [world.contrats], instructions="Consigne SECRETE")
    row = world.agent_row(agent)
    dave = world.client_as(world.dave, world.acme)

    answers = {
        action: call(dave, f"{AGENTS}/{agent.id}", world)
        for action, (_, call) in ACTIONS.items()
        if action != "delete"
    }
    answers["create"] = dave.post(AGENTS, json=body(world.contrats))
    assert world.agent_row(agent) == row

    texts = [answer.text for answer in answers.values()] + [dave.get(AGENTS).text]
    assert not [text for text in texts if "SECRETE" in text]
    for action in RUN:
        code = answers.pop(action).json()["code"]
        assert code == "no_readable_agent_knowledge_base", action
    for action, answer in answers.items():
        assert (answer.status_code, answer.json()) == (403, PERMISSION_DENIED), action
    assert dave.delete(f"{AGENTS}/{agent.id}").status_code == 204


@pytest.mark.parametrize("key", ["eve", "bob"], ids=["member", "admin"])
def test_foreign_and_private_agents_look_missing(
    kb_world: World, caplog: pytest.LogCaptureFixture, key: str
) -> None:
    """AC-6 (FR-9, FR-21): for every action, Gina's agent in Globex, shared there with everyone, and
    for Eve the private agent of Alice, answer exactly as an agent that does not exist; the platform
    log tells them apart no more, and nothing is audited nor changed. Bob, an Admin, administers
    Alice's agent: Globex's looks missing to him too."""
    world = kb_world
    person = world.people[key]
    foreign = world.agent(world.gina, [world.ventes], shared_with_organization=True)
    private = world.agent(world.alice, [world.contrats, world.rh])
    hidden = [foreign, private] if key == "eve" else [foreign]
    state = [world.agent_row(agent) for agent in hidden]
    audits = world.audit(world.acme), world.audit(world.globex)
    client = world.client_as(person, world.acme)

    for action, (_, call) in ACTIONS.items():
        caplog.clear()
        with caplog.at_level(logging.INFO, logger="forge.security"):
            missing = call(client, f"{AGENTS}/{uuid.uuid4()}", world)
            answers = [call(client, f"{AGENTS}/{agent.id}", world) for agent in hidden]
        assert (missing.status_code, missing.json()) == (404, AGENT_NOT_FOUND), action
        assert all(snapshot(answer) == snapshot(missing) for answer in answers), action
        assert security_events(caplog) == [
            {
                "name": "configured_agent_access_denied",
                "user_id": str(person.id),
                "organization_id": str(world.acme),
                "reason": None,
            }
        ] * (1 + len(hidden))

    assert client.get(AGENTS).json() == []
    assert [world.agent_row(agent) for agent in hidden] == state
    assert (world.audit(world.acme), world.audit(world.globex)) == audits


def org_context(person: Person, organization_id: uuid.UUID) -> OrgContext:
    """The context `require` would give `person`, an Owner of the organization."""
    principal = Principal(
        user_id=person.id,
        email=person.email,
        email_normalized=person.email,
        name=person.name,
        picture_url=None,
        csrf_token=person.csrf_token,
        session_token_hash=b"",
    )
    return OrgContext(principal, organization_id, "?", Role.OWNER, permissions_for(Role.OWNER))


async def test_queries_filter_the_organization_explicitly(
    kb_world: World, request_db_factory: RequestDbFactory
) -> None:
    """Constitution X: under Acme's RLS context, where Alice's agent is visible, a request on
    Globex finds neither the agent nor a person of Acme: each query filters by itself."""
    world = kb_world
    agent = world.agent(world.alice, [world.contrats], shared_with=[world.eve])
    here, crossed = (org_context(world.alice, org) for org in (world.acme, world.globex))
    async with request_db_factory() as db:
        await db.set_user(world.alice.id, world.alice.email)
        await db.set_organization(world.acme)
        assert (await configured_agents.get(db, here, agent.id)).name == agent.name
        configuration = await configured_agents.run_configuration(db, here, agent.id)
        assert configuration.knowledge_base_ids == [world.contrats.id]
        for ctx, count in ((here, 1), (crossed, 0)):
            organization_id = ctx.organization_id
            bases = await configured_agents._knowledge_bases(db, ctx, [agent.id])
            who = tables.users.c.id == world.eve.id
            person = await configured_agents._lock_eligible(db, organization_id, who, "agents:use")
            assert len(await configured_agents.list_mine(db, ctx)) == count
            assert len(await configured_agents.admin_list(db, organization_id)) == count
            assert len(await configured_agents._shares(db, organization_id, agent.id)) == count
            assert len(bases[agent.id]) == count
            assert (person is not None) == bool(count)
        for read in (
            configured_agents.run_configuration(db, crossed, agent.id),
            configured_agents.get(db, crossed, agent.id),
            configured_agents.authorize(db, crossed, agent.id, "agent:manage", now=world.now),
        ):
            with pytest.raises(ApiError, match="agent_not_found"):
                await read
