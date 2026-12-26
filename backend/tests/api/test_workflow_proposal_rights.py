"""Who may ask for a proposal, and what it never tells (spec 021, T012; FR-18 to FR-21; AC-9 to
AC-11). A model knows nothing of what exists: neither do its answers."""

import uuid

import pytest
from langchain_core.messages import AIMessage, BaseMessage

from app.agents.proposal.prompts import proposal_messages
from tests.api.analyst import CLAUDE, GEMINI, allow, data_of, events_of
from tests.api.proposals import (
    BAD,
    GOOD,
    OPTIONS,
    PROPOSALS,
    Counter,
    answering,
    journal,
    logged,
)
from tests.api.spending import USAGE
from tests.api.test_cross_org_ids import snapshot
from tests.api.test_workflow_departures import depart
from tests.api.workflow import WORKFLOWS
from tests.factories import World
from tests.fakes.models import FakeModels

NAMING_RH = "Résumer les nouveautés de la base RH pour Alice."


@pytest.mark.parametrize("person", ["alice", "bob", "carole"])
def test_roles(kb_world: World, person: str) -> None:
    """AC-9 (FR-18): whoever may create a workflow."""
    counter = Counter(kb_world, kb_world.people[person])
    client = counter.client(answering(GOOD))
    assert client.get(OPTIONS).status_code == 200
    assert data_of(events_of(counter.ask(client)), "final")["outcome"] == "proposal"
    assert counter.journal() == [logged(counter.person, "proposal", "success", 1)]


def test_guest_is_refused_and_logged(kb_world: World) -> None:
    """AC-9 (FR-18): Dave asks all the same: refused like anywhere, no call, nothing set aside."""
    world, models = kb_world, answering(GOOD)
    counter = Counter(world, world.dave)
    dave = counter.client(models)
    for refused in (dave.get(OPTIONS), counter.ask(dave)):
        assert (refused.status_code, refused.json()["code"]) == (403, "permission_denied")
    counter.nothing_was_paid(models)
    denied = [e for e in world.audit(world.acme) if e["action"] == "permission.denied"]
    assert [(e["actor_user_id"], e["details"]) for e in denied] == [
        (world.dave.id, {"permission": "workflows:use"})
    ] * 2
    assert counter.journal() == []


def test_other_organization_does_not_exist(kb_world: World) -> None:
    """AC-9: Gina, of Globex, asks in Acme: as in an organization that does not exist, whatever
    the model she names. Nothing is written in Acme."""
    world, models = kb_world, answering(GOOD)
    counter = Counter(world, world.gina)
    before = world.audit(world.acme)
    inside, nowhere = (
        world.client_as(world.gina, org, models=models) for org in (world.acme, uuid.uuid4())
    )
    for model_id in (GEMINI, CLAUDE):
        answers = [
            c.post(PROPOSALS, json=counter.body(model_id=model_id)) for c in (inside, nowhere)
        ]
        assert answers[0].status_code == 404
        assert snapshot(answers[0]) == snapshot(answers[1])
    assert snapshot(inside.get(OPTIONS)) == snapshot(nowhere.get(OPTIONS))
    assert (models.calls, world.audit(world.acme)) == ([], before)


def test_model_receives_the_same_text_for_everyone(kb_world: World) -> None:
    """AC-10 (FR-19, FR-20): Alice owns « RH », Eve does not see it, Gina is elsewhere; then it is
    deleted. Whoever asks, the model gets our text and the need, and nothing more: it cannot tell
    anything of what exists. The answers are alike too."""
    world, models = kb_world, answering(*[GOOD] * 4)
    allow(world, GEMINI, org=world.globex)
    texts = []

    def ask(person: str, org: uuid.UUID) -> None:
        counter = Counter(world, world.people[person])
        client = world.client_as(counter.person, org, models=models)
        texts.append(counter.ask(client, need=NAMING_RH).text)

    world.workflow(world.alice, [world.rh])
    ask("alice", world.acme)
    ask("eve", world.acme)
    ask("gina", world.globex)
    world.execute(world.acme, "DELETE FROM workflows WHERE owner_user_id = %s", world.alice.id)
    world.execute(world.acme, "DELETE FROM knowledge_bases WHERE id = %s", world.rh.id)
    ask("eve", world.acme)

    assert models.received == [proposal_messages(NAMING_RH)] * 4
    assert len(set(texts)) == 1
    around = "".join(str(m.content) for m in models.received[0]).replace("base RH pour Alice", "")
    for name in ("RH", "Contrats", "Ventes", "Acme", "Globex", "Alice", "Eve", "Gina"):
        assert name not in around
    assert [entry["by"] for entry in journal(world, world.globex)] == [world.gina.id]


def test_unreadable_bases_are_refused_alike(kb_world: World) -> None:
    """AC-11 (FR-21): with the proposal, Eve is offered the bases she reads. « RH », a base of
    Globex and one that does not exist get the same answer, and nothing is created."""
    world, counter = kb_world, Counter(kb_world, kb_world.eve)
    eve = counter.client(answering(GOOD))
    final = data_of(events_of(counter.ask(eve, need=NAMING_RH)), "final")
    content = {name: final[name] for name in ("name", "description", "steps")}
    offered = eve.get("/api/knowledge-bases").text
    assert str(world.contrats.id) in offered and str(world.rh.id) not in offered
    answers = [
        eve.post(WORKFLOWS, json=content | {"knowledge_base_ids": [str(base)]})
        for base in (world.rh.id, world.ventes.id, uuid.uuid4())
    ]
    assert answers[0].status_code == 404
    assert snapshot(answers[0]) == snapshot(answers[1]) == snapshot(answers[2])
    assert eve.get(WORKFLOWS).json() == []


def test_confidential_base_restricts_the_launch(kb_world: World) -> None:
    """AC-11 (FR-21): Alice may write a proposal with Gemini, and plug « RH » into it; she cannot
    launch it with Gemini, which may not receive a confidential base."""
    world, counter, models = kb_world, Counter(kb_world, kb_world.alice), answering(GOOD)
    allow(world, GEMINI, CLAUDE, confidential=[CLAUDE])
    alice = counter.client(models)
    final = data_of(events_of(counter.ask(alice)), "final")
    content = {name: final[name] for name in ("name", "description", "steps")}
    made = alice.post(WORKFLOWS, json=content | {"knowledge_base_ids": [str(world.rh.id)]})
    path = f"{WORKFLOWS}/{made.json()['id']}"
    launch = {"model_id": GEMINI, "answers": ["Un contrat", ""], "fingerprint": "0" * 64}
    for refused in (
        alice.get(f"{path}/launch", params={"model_id": GEMINI}),
        alice.post(f"{path}/runs", json=launch),
    ):
        assert (refused.status_code, refused.json()["code"]) == (403, "model_not_confidential")
    assert len(models.calls) == 1  # the proposal


@pytest.mark.parametrize("lost", ["guest", "removed", "model"])
def test_right_lost_between_two_calls(kb_world: World, lost: str) -> None:
    """FR-4, FR-18: Carole becomes a Guest, leaves Acme, or the model is taken away, while the model
    writes an answer that cannot be used. No second call: the request is refused, the first call is
    paid."""
    world, counter = kb_world, Counter(kb_world)

    def reply(messages: list[BaseMessage]) -> AIMessage:
        if lost == "model":
            allow(world, CLAUDE)
        else:
            way = "remove" if lost == "removed" else "guest"
            assert depart(world, way, world.carole).status_code in (200, 204)
        return BAD

    models = FakeModels(default=reply, usage=USAGE)
    events = events_of(counter.ask(counter.client(models)))
    code = "model_not_allowed" if lost == "model" else "access_lost"
    assert data_of(events, "error")["code"] == code
    assert models.calls == [GEMINI]
    assert counter.journal() == [logged(counter.person, "refused", "denied", 1, reason=code)]
