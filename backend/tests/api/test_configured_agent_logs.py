"""What the actions on the configured agents leave in the logs (spec 009, T019; FR-22, AC-23; plan
« Audit et usage »): every one is in the audit log, with its author, its target and the keys of the
plan, and no log of any kind holds a content.

Acme: Alice Owner, Bob Admin, Eve Member, Dave Guest. Globex: Gina.
"""

import json
import logging
from typing import Any

import httpx
import pytest
from langchain_core.exceptions import ModelConnectionError

from tests.agent_drafts import change, draft_of, publish, save, shown, state_of
from tests.api.test_configured_agent_runs import ask, events_of
from tests.api.test_configured_agents import AGENTS, body, depart, entries_since
from tests.api.test_drive_connection import logged_by_the_platform
from tests.api.test_rag_agent import cited
from tests.db.conftest import DEFAULT_MODEL_ID
from tests.factories import World
from tests.fakes.embedder import FakeEmbedder
from tests.fakes.models import FakeModels, Script

UNKNOWN_ADDRESS = "narval@nulle-part.example"
# One invented word per text: ASCII, so that JSON and `repr` write it as it is.
TEXTS = {
    "name": "Agent Zorglub",
    "new name": "Agent Quetzal",
    "description": "Aide sur le Wombat",
    "new description": "Aide sur le Tapir",
    "instructions": "Parle comme un Kraken",
    "new instructions": "Parle comme un Yack",
    "refused name": "Agent Ocelot",
    "question": "Quel est le délai du Xylophone ?",
    "next question": "Et pour le Balafon ?",
    "rewriting": "Quel est le délai du Bandonion ?",
    "passage": "Le délai du Cormoran est de trois mois.",
    "answer": "Trois mois pour le Marabout.",
    "document": "Contrat Pangolin.pdf",
    "base": "Base Cachalot",
    "other base": "Base Bernacle",
}
# The word of each text, the local part of the addresses given to a share.
WORDS = [text.rstrip(" ?.").removesuffix(".pdf").split()[-1] for text in TEXTS.values()]
WORDS[list(TEXTS).index("passage")] = "Cormoran"
CONTENTS = [*WORDS, *TEXTS.values(), UNKNOWN_ADDRESS, "eve@acme", "dave@gmail"]

RUN = {"model_id", "provider", "mode", "result", "agent_kind", "agent_version"}
SCOPE = {
    "knowledge_base_ids",
    "partial_access",
    "model_calls",
    "input_tokens",
    "output_tokens",
    "second_search",
    "cost_micros",
}
COMPLETED = {
    "passages",
    "passages_sense_only",
    "passages_words_only",
    "passages_both",
    "document_ids",
    "citations_kept",
    "citations_removed",
    "outcome",
    "drive_passages",
    "drive_prefiltered",
    "drive_excluded_live",
    "drive_checks",
    "drive_checks_ms",
    "drive_connection",
}


def contents_in(text: str) -> list[str]:
    return [content for content in CONTENTS if content.casefold() in text.casefold()]


def test_every_action_logged_without_content(
    kb_world: World, caplog: pytest.LogCaptureFixture
) -> None:
    """AC-23 (FR-22): an agent is created, changed, shared, run (answered, refused, failed), given
    away and deleted, people are refused, and one leaves. The new entries are exactly those
    expected, and no text of `TEXTS` nor address is in the audit and usage log, nor in a record of
    any logger at DEBUG, the text of its exception included."""
    world, texts = kb_world, TEXTS
    alice, bob, eve, dave = world.alice, world.bob, world.eve, world.dave
    readers = {alice: "owner", eve: "reader", dave: "reader"}
    base = world.kb(texts["base"], world.acme, members=readers)
    other = world.kb(texts["other base"], world.acme, "confidential", members={alice: "owner"})
    document = world.indexed_document(base, [texts["passage"]], name=texts["document"])
    answer = cited(document.chunks[0], texts["answer"])
    before = world.audit(world.acme)
    caplog.set_level(logging.DEBUG)
    # SQLAlchemy sets its own logger to WARNING: its statements are captured only if enabled.
    caplog.set_level(logging.DEBUG, logger="sqlalchemy")

    as_alice, as_bob, as_eve = (world.client_as(p, world.acme) for p in (alice, bob, eve))
    expected: list[tuple[Any, ...]] = []
    seen: list[str] = []

    def done(
        response: httpx.Response, status: int, *entries: tuple[Any, ...], target: str | None = None
    ) -> httpx.Response:
        """`response` has `status`, and must have left `entries`: (author, action, outcome,
        details), about `target`, the agent by default."""
        assert response.status_code == status, response.text
        seen.append(response.text)
        expected.extend(
            (author.id, action, outcome, target or agent_id, details)
            for author, action, outcome, details in entries
        )
        return response

    # Creation, and its refusals: a Guest, and a default model the organization does not allow.
    agent_id = ""
    fields = {name: texts[name] for name in ("name", "description", "instructions")}
    created = done(as_alice.post(AGENTS, json=body(base, other, **fields)), 201)
    agent_id = created.json()["id"]
    path = f"{AGENTS}/{agent_id}"
    plugged = {"agent_kind": "rag", "knowledge_base_ids": f"{base.id},{other.id}"}
    expected.append((alice.id, "agent.created", "success", agent_id, plugged))
    refused = body(base, name=texts["refused name"], instructions=texts["instructions"])
    done(
        world.client_as(dave, world.acme).post(AGENTS, json=refused),
        403,
        (dave, "permission.denied", "denied", {"permission": "configured_agents:create"}),
        target=str(world.acme),
    )
    not_allowed = {"reason": "model_not_allowed", "model_id": "openai:gpt-test"}
    done(as_alice.post(AGENTS, json=refused | {"default_model_id": "openai:gpt-test"}), 403)
    expected.append((alice.id, "agent.created", "denied", None, not_allowed))

    # Change: the names of the fields, never their values.
    changes = {name: texts[f"new {name}"] for name in fields}
    changes |= {"knowledge_base_ids": [str(base.id)], "default_model_id": DEFAULT_MODEL_ID}
    changed = ",".join(sorted(changes))
    done(
        change(as_alice, agent_id, **changes),
        200,
        (alice, "agent.published", "success", {"version": 2, "fields": changed}),
    )

    # Shares: with the organization, then by address.
    for shared, action in ((True, "agent.shared"), (False, "agent.unshared")):
        done(
            as_alice.patch(path, json={"shared_with_organization": shared}),
            200,
            (alice, action, "success", {"scope": "organization"}),
        )
    for person in (eve, dave):
        with_person = {"scope": "person", "user_id": str(person.id)}
        done(
            as_alice.post(f"{path}/shares", json={"email": person.email}),
            201,
            (alice, "agent.shared", "success", with_person),
        )
    done(as_alice.post(f"{path}/shares", json={"email": UNKNOWN_ADDRESS}), 422)

    # Refusals: Eve may run the agent, not manage it; it does not exist for Bob nor for Gina.
    manage = {"permission": "agent:manage"}
    draft = draft_of(shown(as_alice, agent_id), name=texts["refused name"])
    done(
        as_eve.put(f"{path}/draft", json=draft),
        403,
        (eve, "permission.denied", "denied", manage),
    )
    done(as_bob.put(f"{path}/draft", json=draft), 404)
    done(ask(as_bob, agent_id, texts["question"]), 404)
    done(ask(world.client_as(world.gina, world.globex), agent_id, texts["question"]), 404)

    # Runs: answered (a rewritten question, a Guest), refused, failed. The errors quote contents.
    def running(person: Any, script: Script, **options: Any) -> httpx.Client:
        models = FakeModels(by_model={DEFAULT_MODEL_ID: script})
        return world.client_as(person, world.acme, models=models, **options)

    talking = running(eve, [answer, texts["rewriting"], answer])
    first = events_of(done(ask(talking, agent_id, texts["question"]), 200))
    thread_id = first["metadata"]["thread_id"]
    # An answer no longer brings the passage of its sources: it is read when one is opened.
    opened = f"/api/conversations/{thread_id}/messages/{first['final']['message_id']}/citations/1"
    assert done(talking.get(opened), 200).json()["citation"]["text"] == texts["passage"]
    following = done(ask(talking, agent_id, texts["next question"], thread_id=thread_id), 200)
    assert events_of(following)["final"]["searched_question"] == texts["rewriting"]
    events_of(done(ask(running(dave, [answer]), agent_id, texts["question"]), 200))
    quoted = " / ".join(texts.values())
    unavailable = FakeEmbedder(available=False)
    done(ask(talking, agent_id, texts["question"], model_id="openai:gpt-test"), 403)
    done(ask(running(eve, [], embedder=unavailable), agent_id, texts["question"]), 503)
    internal = ValueError(quoted)
    internal.__cause__ = KeyError(quoted)
    for error in (ModelConnectionError(quoted), internal):
        failed = done(ask(running(eve, error), agent_id, texts["question"]), 200)
        assert "event: error" in failed.text

    runs = [e for e in world.audit(world.acme)[len(before) :] if e["action"] == "agent.run"]
    assert [
        (e["actor_user_id"], e["target_type"], e["target_id"], e["outcome"], e["details"]["result"])
        for e in runs
    ] == [
        (person.id, "agent", agent_id, outcome, result)
        for person, outcome, result in (
            (eve, "success", "completed"),
            (eve, "success", "completed"),
            (dave, "success", "completed"),
            (eve, "denied", "refused"),
            (eve, "denied", "refused"),
            (eve, "error", "provider_error"),
            (eve, "error", "agent_error"),
        )
    ]
    assert [set(e["details"]) for e in runs] == [
        *[RUN | SCOPE | COMPLETED] * 3,
        *[RUN | {"reason"}] * 2,
        RUN | SCOPE | {"category"},
        RUN | SCOPE,
    ]

    # Taking a share back; the owner, designated by Bob: Eve, then himself; deletions.
    with_dave = {"scope": "person", "user_id": str(dave.id)}
    done(
        as_alice.delete(f"{path}/shares/{dave.id}"),
        204,
        (alice, "agent.unshared", "success", with_dave),
    )
    to_eve = {"from_user_id": str(alice.id), "user_id": str(eve.id)}
    with_eve = {"scope": "person", "user_id": str(eve.id)}
    done(
        as_bob.put(f"{path}/owner", json={"user_id": str(eve.id)}),
        200,
        (bob, "agent.owner_changed", "success", to_eve),
        # An owner has no share by name (review of spec 009).
        (bob, "agent.unshared", "success", with_eve | {"reason": "became_owner"}),
    )
    to_bob = {"from_user_id": str(eve.id), "user_id": str(bob.id)}
    done(
        as_bob.put(f"{path}/owner", json={"user_id": str(bob.id)}),
        200,
        (bob, "agent.owner_changed", "success", to_bob),
        (bob, "agent.admin_access", "success", {"user_id": str(bob.id)}),
    )
    done(
        as_bob.post(f"{path}/shares", json={"email": eve.email}),
        201,
        (bob, "agent.shared", "success", with_eve),
    )

    # Eve leaves: she loses the share she received, and her own agent has no owner any more.
    hers = done(as_eve.post(AGENTS, json=body(base, **fields)), 201).json()["id"]
    of_eve = {"agent_kind": "rag", "knowledge_base_ids": str(base.id)}
    expected.append((eve.id, "agent.created", "success", hers, of_eve))
    lost = {"scope": "person", "user_id": str(eve.id), "reason": "left_organization"}
    done(depart(world, "leave"), 204, (eve, "agent.unshared", "success", lost))
    expected.append((eve.id, "agent.ownerless", "success", hers, {"user_id": str(eve.id)}))

    done(as_bob.delete(path), 204, (bob, "agent.deleted", "success", {"by_administrator": False}))
    done(
        as_bob.delete(f"{AGENTS}/{hers}"),
        204,
        (bob, "agent.deleted", "success", {"by_administrator": True}),
        target=hers,
    )

    # Every action is there, with its author and its target, and nothing else.
    assert [entry for entry in entries_since(world, before) if entry[1] != "agent.run"] == expected
    kinds = {
        (e["action"], e["target_type"])
        for e in world.audit(world.acme)[len(before) :]
        if e["action"].startswith("agent.") or e["target_id"] == agent_id
    }
    assert {kind for _, kind in kinds} == {"agent"} and ("permission.denied", "agent") in kinds
    invisible = [
        record.__dict__["security_event"]
        for record in caplog.records
        if "configured_agent_access_denied" in record.getMessage()
    ]
    assert [(e["user_id"], e["organization_id"]) for e in invisible] == [
        (str(bob.id), str(world.acme)),
        (str(bob.id), str(world.acme)),
        (str(world.gina.id), str(world.globex)),
    ]

    # The contents went through the application; none is in a log.
    assert {"Quetzal", "Marabout", "Bandonion", "Cormoran"} <= set(contents_in("\n".join(seen)))
    loggers = {record.name for record in caplog.records}
    assert {"forge.agents", "forge.security", "forge.search", "sqlalchemy.engine.Engine"} <= loggers
    new = {org: world.audit(org) for org in (world.acme, world.globex)}
    new[world.acme] = new[world.acme][len(before) :]
    assert contents_in(json.dumps(list(new.values()), default=str, ensure_ascii=False)) == []
    leaks = {
        record.name: contents_in(caplog.handler.format(record))
        for record in caplog.records
        if contents_in(caplog.handler.format(record))
    }
    assert leaks == {}
    assert contents_in(logged_by_the_platform(caplog)) == []
    # The trace of the agent error still tells what failed and where.
    (trace,) = [r.exc_text or "" for r in caplog.records if "agent_error " in r.getMessage()]
    assert all(part in trace for part in ("HiddenText: ValueError", "HiddenText: KeyError", "ask"))


def test_draft_actions_logged_without_content(
    kb_world: World, caplog: pytest.LogCaptureFixture
) -> None:
    """Spec 015, AC-19 (FR-28, FR-29): of a saving, a trial, a drop, a return to a version and its
    deletion, the organization learns nothing; of a publication, the number and the fields; of a
    copy, two identifiers. No text anywhere, whatever succeeds or fails."""
    world = kb_world
    carole = world.carole
    texts = {
        "name": "Agent Zorglub",
        "description": "Aide sur le Wombat",
        "instructions": "Parle comme un Kraken",
        "suggested_questions": ["Que dit le Narval ?"],
    }
    words = ("Zorglub", "Wombat", "Kraken", "Narval", "Xylophone", "Marabout", "Contrats")
    world.indexed_document(world.contrats, ["Un passage."])
    before = world.audit(world.acme)
    caplog.set_level(logging.DEBUG)
    caplog.set_level(logging.DEBUG, logger="sqlalchemy")
    client = world.client_as(carole, world.acme, models=FakeModels(default=["Le Marabout."]))
    broken = FakeModels(by_model={DEFAULT_MODEL_ID: ModelConnectionError("Kraken Xylophone")})
    failing = world.client_as(carole, world.acme, models=broken)
    agent = world.agent(carole, [world.contrats])
    path = f"{AGENTS}/{agent.id}"

    assert save(client, agent.id, **texts).status_code == 200
    question = {"message": "Où est le Xylophone ?"}
    events_of(client.post(f"{path}/draft/stream", json=question))
    assert "event: error" in failing.post(f"{path}/draft/stream", json=question).text
    stale = {"version": 9, "revision": None}
    refusals = [
        client.post(f"{path}/publish", json=stale),
        client.put(f"{path}/draft", json=draft_of(shown(client, agent.id)) | {"name": " "}),
        client.put(f"{path}/draft", json=draft_of(shown(client, agent.id)) | {"version": 9}),
        client.post(f"{path}/versions/7/restore", json=state_of(shown(client, agent.id))),
        client.delete(f"{path}/versions/1"),
    ]
    assert [refused.status_code for refused in refusals] == [409, 422, 409, 404, 409]
    assert publish(client, agent.id).status_code == 200
    restored = client.post(f"{path}/versions/1/restore", json=state_of(shown(client, agent.id)))
    assert restored.status_code == 200
    assert client.delete(f"{path}/draft").status_code == 204
    assert client.delete(f"{path}/versions/1").status_code == 204
    copy_id = client.post(f"{path}/duplicate").json()["agent"]["id"]

    entries = world.audit(world.acme)[len(before) :]
    assert [(e["action"], e["details"].get("agent_version")) for e in entries[:2]] == [
        ("agent.run", "trial")
    ] * 2
    fields = "description,instructions,name,suggested_questions"
    assert [
        (e["actor_user_id"], e["action"], e["target_id"], e["details"]) for e in entries[2:]
    ] == [
        (carole.id, "agent.published", str(agent.id), {"version": 2, "fields": fields}),
        (carole.id, "agent.duplicated", str(agent.id), {"copy_id": copy_id}),
    ]
    written = [json.dumps(entries, default=str, ensure_ascii=False)]
    written += [caplog.handler.format(record) for record in caplog.records]
    written.append(logged_by_the_platform(caplog))
    assert "forge.agents" in {record.name for record in caplog.records}
    assert [word for word in words if any(word in text for text in written)] == []
