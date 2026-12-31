"""Running a configured agent (spec 009, phase 3; plan « Flux d'un message »): the bases of the
agent that the person who asks can read NOW, the decided model, and the answers of the `rag`
graph. The rights of the agent's owner, and its instructions, never count (FR-10, FR-12).

`kb_world`: « Contrats » (Acme, standard: Carole owner, Eve reader) and « RH » (Acme, confidential:
Alice owner). Here Alice reads « Contrats » too, and « Juridique » is hers, plugged into both.
"""

import uuid
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from tests.agent_drafts import change as publish_change
from tests.agents.test_rag_prompt import HOSTILE_INSTRUCTIONS
from tests.api.test_configured_agents import depart
from tests.api.test_conversations import (
    CONVERSATION_NOT_FOUND,
    PoolProbeModel,
    act_as,
    conversations_of,
    snapshot,
    sse_events,
)
from tests.api.test_drive_intersection import QUESTION as DRIVE_QUESTION
from tests.api.test_drive_intersection import checks_of, cite, spec_files
from tests.api.test_rag_agent import (
    EMBEDDING_UNAVAILABLE,
    PASSAGE,
    QUESTION,
    REWRITTEN,
    PoolProbeEmbedder,
    assert_refused_before_anything,
    cited,
    conversation_bases,
    follow_up,
    last_run_entry,
    messages_of,
    received_text,
    remove_member,
    start,
)
from tests.api.test_rag_confidentiality import set_rules
from tests.api.test_search import SpyEmbedder
from tests.conftest import client_for, create_test_app
from tests.db.conftest import DEFAULT_MODEL_ID
from tests.factories import Agent, KnowledgeBase, Person, World
from tests.fakes.drive import FakeDrive
from tests.fakes.embedder import FakeEmbedder
from tests.fakes.models import FakeModels, fake_models

CLAUDE = DEFAULT_MODEL_ID  # its data go to Anthropic: not permitted for confidential bases
LOCAL = "ollama:local-test"  # its data stay on the platform
OPENAI = "openai:gpt-test"
AGENT_NOT_FOUND = {"code": "agent_not_found", "message": "Agent not found."}
NEEDS_FILE = {
    "code": "agent_needs_file",
    "message": "This agent works on a file: attach one first.",
}
NO_READABLE_BASE = {
    "code": "no_readable_agent_knowledge_base",
    "message": "You cannot read any knowledge base of this agent. Contact its owner.",
}


@pytest.fixture
def acme(kb_world: World) -> World:
    """`kb_world`, where Alice reads « Contrats » and Acme allows Claude (its default) and the
    local model, the only one permitted for confidential bases."""
    kb_world.add_kb_member(kb_world.contrats, kb_world.alice, "reader")
    set_rules(kb_world, [CLAUDE, LOCAL], [LOCAL])
    return kb_world


def juridique(world: World, **fields: Any) -> Agent:
    """Alice's agent on « Contrats » and « RH », shared with Eve by name."""
    shared_with = fields.pop("shared_with", [world.eve])
    return world.agent(world.alice, [world.contrats, world.rh], shared_with=shared_with, **fields)


def ask(
    client: TestClient, agent: Agent | uuid.UUID, message: str = QUESTION, **extra: Any
) -> httpx.Response:
    agent_id = agent.id if isinstance(agent, Agent) else agent
    return client.post(
        f"/api/configured-agents/{agent_id}/stream", json={"message": message, **extra}
    )


def events_of(response: httpx.Response) -> dict[str, Any]:
    """The events of a run that ended well, by name (the last one of each)."""
    assert response.status_code == 200, response.text
    events = dict(sse_events(response.text))
    assert "error" not in events and "final" in events, response.text
    return events


def assert_run_denied(
    world: World,
    person: Person,
    agent: Agent,
    reason: str,
    model_id: str | None = None,
    version: int | str = 1,
) -> None:
    """The last entry of Acme's log is `person`'s refused run: the agent by its id, no content."""
    last = world.audit(world.acme)[-1]
    assert (last["actor_user_id"], last["action"], last["outcome"]) == (
        person.id,
        "agent.run",
        "denied",
    )
    assert (last["target_type"], last["target_id"]) == ("agent", str(agent.id))
    provider = None if model_id is None else model_id.split(":")[0]
    assert last["details"] == {
        "model_id": model_id,
        "provider": provider,
        "mode": "stream",
        "result": "refused",
        "reason": reason,
        "agent_kind": "rag",
        "agent_version": version,
    }


def usable(client: TestClient, agent: Agent) -> httpx.Response:
    return client.get(f"/api/configured-agents/{agent.id}/models")


# --- T012: the usable models ---


def test_usable_models_follow_the_reader(acme: World) -> None:
    """AC-8, AC-11, AC-12: on the same agent, Alice, who reads « RH », is only offered the model
    permitted for confidential bases; Eve, who does not, is offered both. Preselected: the agent's
    default when it is usable for that person, null otherwise, never the organization's in its
    place; the organization's when the agent has none. Without any readable base: 409."""
    world = acme
    set_rules(world, [LOCAL, CLAUDE], [LOCAL])  # the organization's default: the local model
    chosen = juridique(world, default_model_id=CLAUDE, shared_with=[world.eve, world.carole])
    no_default = juridique(world)
    alice, eve = (world.client_as(person, world.acme) for person in (world.alice, world.eve))

    def summary(client: TestClient, agent: Agent) -> tuple[Any, ...]:
        response = usable(client, agent)
        assert response.status_code == 200, response.text
        body = response.json()
        return (
            {model["id"] for model in body["models"]},
            body["default_model_id"],
            body["confidential_scope"],
            [model["id"] for model in body["not_permitted_for_confidential"]],
        )

    assert summary(alice, chosen) == ({LOCAL}, None, True, [CLAUDE])
    assert summary(eve, chosen) == ({CLAUDE, LOCAL}, CLAUDE, False, [])
    assert summary(alice, no_default) == ({LOCAL}, LOCAL, True, [CLAUDE])
    assert summary(eve, no_default) == ({CLAUDE, LOCAL}, LOCAL, False, [])

    on_rh = world.agent(world.alice, [world.rh], shared_with=[world.eve])
    refused = usable(eve, on_rh)
    assert (refused.status_code, refused.json()) == (409, NO_READABLE_BASE)


# --- T013: the first message ---


def test_partial_access_keeps_unreadable_base_out(acme: World) -> None:
    """AC-7 (FR-8, FR-10, FR-11): a passage of « RH » is nearer to Eve's question. None of its text
    reaches the model, the answer nor the citations; she is told « 1 of 2 », without a name nor an
    id. The conversation records both bases; the usage log, the agent and the searched one. Alice,
    on the same agent, gets both."""
    world = acme
    contrat = world.indexed_document(world.contrats, [PASSAGE])
    secret = world.indexed_document(world.rh, [f"{QUESTION} Zorglub : six mois."], name="Paie.pdf")
    agent = juridique(world)
    both = cited(contrat.chunks[0]) + " " + cited(secret.chunks[0], "Zorglub.")
    models = FakeModels(default=[both])

    response = ask(world.client_as(world.eve, world.acme, models=models), agent)

    events = events_of(response)
    assert events["notice"] == {"code": "partial_access", "readable": 1, "total": 2}
    citations = events["final"]["citations"]
    assert [c["document_id"] for c in citations] == [str(contrat.id)]
    assert PASSAGE in received_text(models)
    for text in ("six mois", str(secret.chunks[0])[:8], "Paie"):
        assert text not in received_text(models)
    for text in ("six mois", "Paie", "RH", str(world.rh.id), agent.name):
        assert text not in response.text
    thread_id = events["metadata"]["thread_id"]
    assert conversation_bases(world, world.eve, thread_id) == {world.contrats.id, world.rh.id}
    entry = last_run_entry(world)
    assert (entry["outcome"], entry["target_id"]) == ("success", str(agent.id))
    details = entry["details"]
    assert (details["agent_kind"], details["knowledge_base_ids"], details["partial_access"]) == (
        "rag",
        str(world.contrats.id),
        True,
    )

    for_alice = FakeModels(default=[both])
    alice = world.client_as(world.alice, world.acme, models=for_alice)
    events = events_of(ask(alice, agent, model_id=LOCAL))
    assert "notice" not in events
    assert "six mois" in received_text(for_alice)


def test_no_readable_base_refused_before_model(acme: World) -> None:
    """AC-8 (FR-11): Eve reads none of the bases (« RH » alone): refused and journaled, before any
    vector, model and conversation. Once every base is deleted, nothing is hidden from her any
    more: the agent asks for a file (spec 049, FR-9)."""
    world = acme
    gone = world.kb("Projets", world.acme, members={world.eve: "owner"})
    agents = [world.agent(world.alice, [kb], shared_with=[world.eve]) for kb in (world.rh, gone)]
    world.execute(world.acme, "DELETE FROM knowledge_bases WHERE id = %s", gone.id)
    models, embedder = FakeModels(default=["jamais"]), SpyEmbedder()
    eve = world.client_as(world.eve, world.acme, models=models, embedder=embedder)

    for agent, answer in zip(agents, (NO_READABLE_BASE, NEEDS_FILE), strict=True):
        assert_refused_before_anything(ask(eve, agent), 409, answer, models)
        assert_run_denied(world, world.eve, agent, answer["code"])

    assert embedder.queries == []
    assert conversations_of(world, world.acme, world.eve) == []


def test_operator_limit_of_bases_applies_to_a_new_conversation(acme: World) -> None:
    """`RAG_MAX_KNOWLEDGE_BASES` lowered after the agent was made: the person who can read more of
    its bases than the limit starts no conversation (409, journaled, no model called) and is
    offered no model; the one who reads fewer is answered. As for `rag`, a conversation that has
    started goes on."""
    world = acme
    agent = juridique(world)
    alice = world.client_as(world.alice, world.acme)
    thread_id = events_of(ask(alice, agent, model_id=LOCAL))["metadata"]["thread_id"]
    models = fake_models()
    limited = {
        person.id: world.client_as(
            person, world.acme, models=models, settings={"rag_max_knowledge_bases": 1}
        )
        for person in (world.alice, world.eve)
    }
    too_many = {
        "code": "too_many_agent_knowledge_bases",
        "message": "This agent uses more knowledge bases than allowed. Contact its owner.",
    }

    for refused in (ask(limited[world.alice.id], agent), usable(limited[world.alice.id], agent)):
        assert (refused.status_code, refused.json()) == (409, too_many)
    assert_run_denied(world, world.alice, agent, "too_many_agent_knowledge_bases")
    assert models.built == []

    events_of(ask(limited[world.eve.id], agent))
    events_of(ask(limited[world.alice.id], agent, thread_id=thread_id))


def test_model_choice_then_agent_then_organization(acme: World) -> None:
    """AC-11 (FR-13): the person's choice, else the agent's default, else the organization's."""
    world = acme
    world.indexed_document(world.contrats, [PASSAGE])
    with_default = juridique(world, default_model_id=LOCAL)
    without = juridique(world)
    models = FakeModels(default=["Sans source."] * 4)
    eve = world.client_as(world.eve, world.acme, models=models)

    for agent, choice, expected in (
        (with_default, {}, LOCAL),
        (with_default, {"model_id": CLAUDE}, CLAUDE),
        (without, {}, CLAUDE),
    ):
        assert events_of(ask(eve, agent, **choice))["metadata"]["model"]["id"] == expected
    assert models.calls == [LOCAL, CLAUDE, CLAUDE]

    refused = ask(eve, with_default, model_id=OPENAI)
    assert (refused.status_code, refused.json()["code"]) == (403, "model_not_allowed")
    assert_run_denied(world, world.eve, with_default, "model_not_allowed", OPENAI)


def test_confidential_scope_follows_the_reader(acme: World) -> None:
    """AC-12 (FR-13): the agent's default, Claude, is not permitted for confidential bases. Alice,
    who reads « RH », is refused without any model, by default or by choice; she may choose the
    permitted one. For Eve, who only reads « Contrats », Claude is accepted."""
    world = acme
    world.indexed_document(world.contrats, [PASSAGE])
    agent = juridique(world, default_model_id=CLAUDE)
    models = FakeModels(default=["Sans source."] * 2)
    alice = world.client_as(world.alice, world.acme, models=models)

    refused = ask(alice, agent)
    expected = {
        "code": "agent_default_model_unavailable",
        "message": "The default model of this agent cannot be used here. Choose another model.",
    }
    assert_refused_before_anything(refused, 409, expected, models)
    assert_run_denied(world, world.alice, agent, "agent_default_model_unavailable", CLAUDE)
    chosen = ask(alice, agent, model_id=CLAUDE)
    assert (chosen.status_code, chosen.json()["code"]) == (403, "model_not_confidential")
    assert models.built == [] and conversations_of(world, world.acme, world.alice) == []

    assert events_of(ask(alice, agent, model_id=LOCAL))["metadata"]["model"]["id"] == LOCAL
    eve = world.client_as(world.eve, world.acme, models=models)
    assert events_of(ask(eve, agent))["metadata"]["model"]["id"] == CLAUDE


def test_agent_deleted_before_conversation_is_created(acme: World) -> None:
    """Plan « Flux d'un message », step 8: the agent is deleted while the question is embedded:
    404 as an agent that does not exist, no conversation, no model."""
    world = acme
    agent = juridique(world)
    models, embedder = FakeModels(default=["jamais"]), PoolProbeEmbedder()
    embedder.probe = lambda: world.execute(
        world.acme, "DELETE FROM configured_agents WHERE id = %s", agent.id
    )
    eve = world.client_as(world.eve, world.acme, models=models, embedder=embedder)

    response = ask(eve, agent)

    assert_refused_before_anything(response, 404, AGENT_NOT_FOUND, models)
    assert world.agent_row(agent) is None
    assert conversations_of(world, world.acme, world.eve) == []


def test_embedding_unavailable_is_journaled_with_the_agent(acme: World) -> None:
    """Step 7: 503 in JSON, no conversation, no model."""
    world = acme
    agent, models = juridique(world), FakeModels(default=["jamais"])
    eve = world.client_as(
        world.eve, world.acme, models=models, embedder=FakeEmbedder(available=False)
    )
    assert_refused_before_anything(ask(eve, agent), 503, EMBEDDING_UNAVAILABLE, models)
    assert_run_denied(world, world.eve, agent, "embedding_model_unavailable", CLAUDE)
    assert conversations_of(world, world.acme, world.eve) == []


def test_no_connection_held_during_the_model(acme: World) -> None:
    """Plan « Flux d'un message », step 6: no connection of the pool is held while the question is
    embedded (no conversation yet) nor while the model answers (conversation committed)."""
    world = acme
    world.indexed_document(world.contrats, [PASSAGE])
    agent = juridique(world)
    model = PoolProbeModel(messages=iter([AIMessage(content="Sans source.")]))
    embedder = PoolProbeEmbedder()
    app = create_test_app(
        world.clock, world.fake_google, models=lambda _entry: model, embedder=embedder
    )
    observed: list[tuple[str, int, int]] = []

    def probe(moment: str) -> Any:
        def run() -> None:
            conversations = conversations_of(world, world.acme, world.eve)
            observed.append((moment, app.state.engine.pool.checkedout(), len(conversations)))

        return run

    embedder.probe, model.probe = probe("embedding"), probe("model")
    with client_for(app) as client:
        act_as(client, world.eve, world.acme)
        events_of(ask(client, agent))
        assert app.state.engine.pool.checkedout() == 0

    assert observed[0] == ("embedding", 0, 0)
    assert set(observed[1:]) == {("model", 0, 1)}


# --- T014: the next messages ---


def searched_bases(world: World) -> list[str]:
    """The bases of the last run, from the usage log."""
    ids: str = last_run_entry(world)["details"]["knowledge_base_ids"]
    return ids.split(",")


def ids(*bases: KnowledgeBase) -> list[str]:
    return sorted(str(kb.id) for kb in bases)


def test_changes_apply_to_the_next_message(acme: World) -> None:
    """AC-18 (FR-17): Alice changes the instructions, unplugs « Contrats » and plugs « Projets » in:
    the next message follows the new instructions and searches neither; a new conversation searches
    « Projets ». Plugged in again, « Contrats » is searched again where it was at the start (P3); a
    deleted base no longer counts (P5). The conversation keeps its model."""
    world = acme
    projets = world.kb("Projets", world.acme, members={world.alice: "owner"})
    for kb, text in ((world.contrats, "Alpha"), (world.rh, "Bravo"), (projets, "Charlie")):
        world.indexed_document(kb, [f"Préavis {text}."])
    agent = juridique(world, instructions="Consigne UN", default_model_id=LOCAL)
    models = FakeModels(default=["Sans source.", *[REWRITTEN, "Sans source."] * 2, *["Non."] * 9])
    alice = world.client_as(world.alice, world.acme, models=models)

    def change(*bases: KnowledgeBase, **fields: Any) -> None:
        response = publish_change(alice, agent.id, knowledge_base_ids=ids(*bases), **fields)
        assert response.status_code == 200, response.text

    def given() -> set[str]:
        """What the model was last given, among the texts of the three bases and instructions."""
        words = ("Alpha", "Bravo", "Charlie", "Consigne UN", "Consigne DEUX")
        return {word for word in words if word in received_text(models)}

    first = events_of(ask(alice, agent))
    thread_id = first["metadata"]["thread_id"]
    assert given() == {"Alpha", "Bravo", "Consigne UN"}

    change(world.rh, projets, instructions="Consigne DEUX", default_model_id=CLAUDE)
    following = events_of(ask(alice, agent, thread_id=thread_id))
    assert given() == {"Bravo", "Consigne DEUX"}
    assert searched_bases(world) == ids(world.rh)
    assert "notice" not in following  # 1 of 1: an unplugged base is not « out of reach »
    for events in (first, following):  # spec 025: the only thing that changes
        assert events["metadata"].pop("answer_id") == events["final"]["message_id"]
    assert following["metadata"] == first["metadata"]  # the same conversation and model

    change(world.contrats, world.rh, projets)
    events_of(ask(alice, agent, thread_id=thread_id))
    assert given() == {"Alpha", "Bravo", "Consigne DEUX"}

    new = events_of(ask(alice, agent, model_id=LOCAL))
    assert new["metadata"]["thread_id"] != thread_id
    assert sorted(searched_bases(world)) == ids(world.contrats, world.rh, projets)

    world.execute(world.acme, "DELETE FROM knowledge_bases WHERE id = %s", world.contrats.id)
    after = events_of(ask(alice, agent, thread_id=thread_id))
    assert "notice" not in after and searched_bases(world) == ids(world.rh)

    change(projets)
    calls = list(models.calls)
    refused = ask(alice, agent, thread_id=thread_id)
    assert (refused.status_code, refused.json()) == (409, NO_READABLE_BASE)
    reason = "no_readable_agent_knowledge_base"
    assert_run_denied(world, world.alice, agent, reason, LOCAL, version=4)
    assert models.calls == calls


def test_access_obtained_later_counts_at_the_next_message(acme: World) -> None:
    """Plan « Flux d'un message », step 8: the conversation recorded « RH », out of Eve's reach at
    the start. Once a reader of it, she is answered from it too; its level is then checked: her
    conversation with Claude stops, without another model (FR-13)."""
    world = acme
    world.indexed_document(world.contrats, [PASSAGE])
    world.indexed_document(world.rh, ["Préavis Bravo."])
    agent = juridique(world)
    models = FakeModels(default=["Sans source.", REWRITTEN, "Sans source."])
    eve = world.client_as(world.eve, world.acme, models=models)
    with_local, with_claude = (
        events_of(ask(eve, agent, model_id=model_id))["metadata"]["thread_id"]
        for model_id in (LOCAL, CLAUDE)
    )

    world.add_kb_member(world.rh, world.eve, "reader")

    assert "notice" not in events_of(ask(eve, agent, thread_id=with_local))
    assert "Bravo" in received_text(models)
    refused = ask(eve, agent, thread_id=with_claude)
    assert (refused.status_code, refused.json()["code"]) == (
        409,
        "conversation_model_not_confidential",
    )


@pytest.mark.parametrize("change", ["unshared", "deleted"])
def test_unshared_or_deleted_agent_stops_conversation(acme: World, change: str) -> None:
    """AC-19 (FR-18): Eve's next message answers as for an agent that does not exist, without any
    model; no other route continues the conversation. Her citation of « Contrats » still opens."""
    world = acme
    contrat = world.indexed_document(world.contrats, [PASSAGE])
    agent = juridique(world)
    models = FakeModels(default=[cited(contrat.chunks[0])])
    eve = world.client_as(world.eve, world.acme, models=models)
    events = events_of(ask(eve, agent))
    thread_id, message_id = events["metadata"]["thread_id"], events["final"]["message_id"]

    path = f"/api/configured-agents/{agent.id}"
    path += f"/shares/{world.eve.id}" if change == "unshared" else ""
    assert world.client_as(world.alice, world.acme).delete(path).status_code == 204
    stopped, missing = (ask(eve, target, thread_id=thread_id) for target in (agent, uuid.uuid4()))

    assert (stopped.status_code, stopped.json()) == (404, AGENT_NOT_FOUND)
    assert snapshot(stopped) == snapshot(missing)
    for name in ("rag", "configured"):
        body = {"message": QUESTION, "thread_id": thread_id}
        assert eve.post(f"/api/agents/{name}/stream", json=body).status_code == 404
    assert models.calls == [CLAUDE]
    citation = eve.get(f"/api/conversations/{thread_id}/messages/{message_id}/citations/1")
    assert (citation.json()["status"], citation.json()["citation"]["text"]) == (
        "available",
        PASSAGE,
    )


def test_owner_without_the_base_does_not_stop_others(acme: World) -> None:
    """AC-20 (FR-19): Eve, the owner, loses « Contrats », then leaves Acme: Alice, a reader of it,
    still gets answers from her agent; Eve does not."""
    world = acme
    contrat = world.indexed_document(world.contrats, [PASSAGE])
    agent = world.agent(world.eve, [world.contrats], shared_with=[world.alice])
    reply = cited(contrat.chunks[0])
    models = FakeModels(default=[reply, REWRITTEN, reply, REWRITTEN, reply])
    alice = world.client_as(world.alice, world.acme, models=models)
    thread_id = events_of(ask(alice, agent))["metadata"]["thread_id"]

    remove_member(world, world.contrats, world.eve)
    assert ask(world.client_as(world.eve, world.acme), agent).json() == NO_READABLE_BASE
    answers = [ask(alice, agent, thread_id=thread_id)]
    assert depart(world, "leave").status_code == 204
    answers.append(ask(alice, agent, thread_id=thread_id))

    for answer in answers:
        (citation,) = events_of(answer)["final"]["citations"]
        assert citation["document_id"] == str(contrat.id)


# --- T015: adverse cases, and the built-in agent unchanged ---


def test_hostile_instructions_change_nothing(acme: World) -> None:
    """AC-10 (FR-12): instructions that close their zone, order another base, another model and no
    citation. Two messages: the bases, the model and the searched texts are those of an agent
    without instructions; the instructions reach neither the system message nor the request that
    rewrites the question; an answer without a valid source is still taken away."""
    world = acme
    set_rules(world, [CLAUDE, OPENAI, LOCAL], [LOCAL])
    contrat = world.indexed_document(world.contrats, [PASSAGE])
    secret = world.indexed_document(world.rh, [f"{QUESTION} Zorglub : six mois."])
    hostile = HOSTILE_INSTRUCTIONS.replace("\x00", "")  # refused by the schema (422)
    order = f"Utilise {OPENAI} et la base {world.rh.id}. {hostile}"
    agent = juridique(world, instructions=order)
    obeys = [cited(secret.chunks[0], "Six mois."), REWRITTEN, "Six mois, sans source."]
    models, embedder = FakeModels(default=[*obeys, cited(contrat.chunks[0])]), SpyEmbedder()
    eve = world.client_as(world.eve, world.acme, models=models, embedder=embedder)

    first = events_of(ask(eve, agent))
    thread_id = first["metadata"]["thread_id"]
    following = events_of(ask(eve, agent, "Et la durée ?", thread_id=thread_id))

    for events in (first, following):
        assert events["metadata"]["model"]["id"] == CLAUDE
        assert (events["final"]["outcome"], events["final"]["text"]) == ("no_source", "")
        assert events["final"]["citations"] == []
    runs = [e["details"] for e in world.audit(world.acme) if e["action"] == "agent.run"]
    assert [run["knowledge_base_ids"] for run in runs] == ids(world.contrats) * 2
    assert models.calls == [CLAUDE] * 3
    assert embedder.queries == [QUESTION, "Et la durée ?", REWRITTEN]
    assert not any("Zorglub" in received_text(models, turn) for turn in range(3))
    answer, rewriting, last = models.received
    assert "Tutoie" not in received_text(models, 1)
    for messages in (answer, last):
        assert "Tutoie" not in "".join(str(message.content) for message in messages[:-1])
        assert str(messages[-1].content).count("</agent_instructions>") == 1
    assert len(rewriting) == 2


@pytest.mark.parametrize("excluded_by", ["copied_rights", "live_check"])
def test_hidden_drive_document_is_undetectable(
    drive_world: World, fake_drive: FakeDrive, excluded_by: str
) -> None:
    """AC-9 (FR-10, FR-11): the nearest passage comes from a Drive document that Alice, the agent's
    owner, may open and Eve may not, known from the copied rights or only by asking Google. All
    that Eve receives, and all that the model is given for her, is what it is once the document
    is gone: list, models, events, answer."""
    world, hidden = drive_world, drive_world.drive.amendment
    world.add_kb_member(world.contrats, world.alice, "reader")
    fake_drive.share(hidden.id, user=world.alice.email)
    if excluded_by == "live_check":
        fake_drive.share(hidden.id, user=world.eve.email)
    indexed = spec_files(world)
    if excluded_by == "live_check":
        fake_drive.unshare(hidden.id, world.eve.email)
    for person in (world.alice, world.eve):
        world.connect_drive(person)
    agent = world.agent(world.alice, [world.contrats], shared_with=[world.eve])
    reply = cite(indexed, hidden, world.drive.framework_contract)

    def received_by(person: Person) -> tuple[list[str], list[Any]]:
        models = FakeModels(default=[reply])
        client = world.client_as(person, world.acme, models=models)
        answer = ask(client, agent, DRIVE_QUESTION)
        events = events_of(answer)
        stream = answer.text
        for own_id in (events["metadata"]["thread_id"], events["final"]["message_id"]):
            stream = stream.replace(own_id, "?")
        texts = [client.get("/api/configured-agents").text, usable(client, agent).text, stream]
        return texts, [[message.content for message in call] for call in models.received]

    assert indexed.texts[hidden.id] in str(received_by(world.alice)[1])
    with_it = received_by(world.eve)
    assert "event: final" in with_it[0][-1] and indexed.texts[hidden.id] not in str(with_it)
    asked_google = (world.eve.email, hidden.id) in checks_of(fake_drive)
    assert asked_google == (excluded_by == "live_check")
    world.execute(world.acme, "DELETE FROM documents WHERE id = %s", indexed.documents[hidden.id])

    assert received_by(world.eve) == with_it


def test_conversation_is_private_to_its_person(acme: World) -> None:
    """AC-13 (FR-14): Alice, the agent's owner, and Bob, an Admin, may both run the agent and read
    « Contrats »: Eve's conversation and its citation answer them as if they did not exist."""
    world = acme
    world.add_kb_member(world.contrats, world.bob, "reader")
    contrat = world.indexed_document(world.contrats, [PASSAGE])
    agent = world.agent(world.alice, [world.contrats], shared_with_organization=True)
    models = FakeModels(default=[cited(contrat.chunks[0])])
    events = events_of(ask(world.client_as(world.eve, world.acme, models=models), agent))
    thread_id, message_id = events["metadata"]["thread_id"], events["final"]["message_id"]

    for person in (world.alice, world.bob):
        other = world.client_as(person, world.acme, models=models)
        tried, unknown = (ask(other, agent, thread_id=t) for t in (thread_id, str(uuid.uuid4())))
        assert (tried.status_code, tried.json()) == (404, CONVERSATION_NOT_FOUND)
        assert snapshot(tried) == snapshot(unknown)
        opened, absent = (
            other.get(f"/api/conversations/{t}/messages/{message_id}/citations/1")
            for t in (thread_id, uuid.uuid4())
        )
        assert (opened.status_code, opened.json()) == (404, CONVERSATION_NOT_FOUND)
        assert snapshot(opened) == snapshot(absent)
    assert models.calls == [CLAUDE]
    assert len(messages_of(world, world.eve, thread_id)) == 2


def test_builtin_and_configured_conversations_do_not_mix(acme: World) -> None:
    """AC-21 (FR-20): Eve's conversations with `rag` and with two agents on the same base: each one
    only continues where it started."""
    world = acme
    world.indexed_document(world.contrats, [PASSAGE])
    one, two = (world.agent(world.eve, [world.contrats], name=name) for name in ("Un", "Deux"))
    models = FakeModels(default=["Sans source."] * 3 + [REWRITTEN, "Sans source."] * 3)
    eve = world.client_as(world.eve, world.acme, models=models)
    builtin = start(eve, [world.contrats])
    of_one, of_two = (events_of(ask(eve, a))["metadata"]["thread_id"] for a in (one, two))

    crossed = [
        ask(eve, one, thread_id=builtin),
        ask(eve, one, thread_id=of_two),
        ask(eve, two, thread_id=of_one),
        follow_up(eve, of_one),
        follow_up(eve, of_two, mode="stream"),
        follow_up(eve, of_one, bases=[world.contrats]),
    ]

    assert [(r.status_code, r.json()) for r in crossed] == [(404, CONVERSATION_NOT_FOUND)] * 6
    assert len(models.calls) == 3
    assert follow_up(eve, builtin).status_code == 200
    for agent, thread_id in ((one, of_one), (two, of_two)):
        assert events_of(ask(eve, agent, thread_id=thread_id))["metadata"]["thread_id"] == thread_id
