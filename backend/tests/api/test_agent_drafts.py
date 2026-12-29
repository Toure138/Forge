"""The draft, the publication, the versions and the copy of a configured agent (spec 015, phase 2).

Who may do what is in `test_configured_agent_access.py`; the trial in `test_agent_trial.py`.
"""

import uuid
from typing import Any

import httpx
import pytest

from app.services import agent_drafts
from tests.agent_drafts import AGENTS, change, draft_of, publish, save, shown, state_of
from tests.api.test_configured_agents import AGENT_NOT_FOUND, body, entries_since
from tests.api.test_require_kb import KB_NOT_FOUND
from tests.db.conftest import DEFAULT_MODEL_ID
from tests.factories import Agent, KnowledgeBase, World

QUESTIONS = ["Quel est le préavis ?", "Qui signe les contrats ?"]


def code_of(response: httpx.Response) -> tuple[int, str]:
    return response.status_code, response.json()["code"]


def rows(world: World, table: str) -> list[dict[str, Any]]:
    """Every row of Acme, without any other filter."""
    return world.query(world.acme, f"SELECT * FROM {table}")


def leave_base(world: World, kb: KnowledgeBase, person: Any) -> None:
    world.execute(
        world.acme,
        "DELETE FROM knowledge_base_members WHERE knowledge_base_id = %s AND user_id = %s",
        kb.id,
        person.id,
    )


# --- the draft (T003, T004) ---


def test_a_draft_changes_nothing_for_the_others(kb_world: World) -> None:
    """AC-1 (FR-2, FR-4, FR-5): Carole saves a draft: what is listed and read stays the published
    version, and only she is told that a draft exists."""
    world = kb_world
    agent = world.agent(
        world.carole,
        [world.contrats],
        instructions="Consigne UN",
        suggested_questions=QUESTIONS[:1],
        shared_with_organization=True,
    )
    carole, eve = (world.client_as(person, world.acme) for person in (world.carole, world.eve))
    before = eve.get(AGENTS).json()
    row, entries = world.agent_row(agent), world.audit(world.acme)

    saved = save(
        carole,
        agent.id,
        name="Brouillon",
        instructions="Consigne DEUX",
        suggested_questions=QUESTIONS,
    )

    assert saved.status_code == 200, saved.text
    detail = saved.json()
    assert (detail["name"], detail["instructions"], detail["version"]) == (
        "Juridique",
        "Consigne UN",
        1,
    )
    draft = detail["draft"]
    assert (draft["name"], draft["instructions"], draft["suggested_questions"]) == (
        "Brouillon",
        "Consigne DEUX",
        QUESTIONS,
    )
    assert shown(carole, agent.id) == detail
    assert world.agent_row(agent) == row
    assert world.audit(world.acme) == entries  # FR-28: a saving is not audited
    assert eve.get(AGENTS).json() == before
    assert before[0]["suggested_questions"] == QUESTIONS[:1]
    assert before[0]["has_draft"] is False
    assert carole.get(AGENTS).json() == [
        before[0] | {"is_owner": True, "has_draft": True, "suggested_questions": QUESTIONS[:1]}
    ]
    managed = world.client_as(world.alice, world.acme).get(f"{AGENTS}/administration").json()
    assert set(managed[0]) == {"id", "name", "kind", "owner", "scope", "created_at"}  # FR-25


def test_draft_bases_are_readable_when_added(kb_world: World) -> None:
    """AC-2 (FR-4): « RH », that Carole cannot read, a base of Globex and an unknown one get the
    answers of spec 009. A base of the published version that she lost may stay, and be
    published."""
    world = kb_world
    agent = world.agent(world.carole, [world.contrats])
    carole = world.client_as(world.carole, world.acme)
    ids = [str(world.contrats.id)]
    for base in (world.rh.id, world.ventes.id, uuid.uuid4()):
        refused = save(carole, agent.id, knowledge_base_ids=[*ids, str(base)])
        assert (refused.status_code, refused.json()) == (404, KB_NOT_FOUND)
    for wrong in ([], [str(uuid.uuid4()) for _ in range(11)]):
        assert save(carole, agent.id, knowledge_base_ids=wrong).status_code == 422
    assert rows(world, "configured_agent_drafts") == []

    leave_base(world, world.contrats, world.carole)
    published = change(carole, agent.id, instructions="Sois bref.")
    assert published.status_code == 200, published.text
    assert published.json()["knowledge_bases"] == [{"id": ids[0], "name": None}]


@pytest.mark.parametrize("elsewhere", ["save", "publish", "discard", "again"])
def test_a_draft_changed_elsewhere_is_refused(kb_world: World, elsewhere: str) -> None:
    """AC-5 (FR-6): the second tab neither saves, publishes nor goes back to a version once the
    first one saved, published, abandoned the draft, or started another one."""
    world = kb_world
    agent = world.agent(world.carole, [world.contrats])
    carole = world.client_as(world.carole, world.acme)
    path = f"{AGENTS}/{agent.id}"
    opened = save(carole, agent.id, instructions="Onglet deux").json()

    if elsewhere == "publish":
        assert publish(carole, agent.id).status_code == 200
    elif elsewhere == "save":
        assert save(carole, agent.id, instructions="Onglet un").status_code == 200
    else:
        assert carole.delete(f"{path}/draft").status_code == 204
        if elsewhere == "again":
            assert save(carole, agent.id, instructions="Onglet un").status_code == 200
    now = shown(carole, agent.id)

    for refused in (
        carole.put(f"{path}/draft", json=draft_of(opened, name="Autre")),
        carole.post(f"{path}/publish", json=state_of(opened)),
        carole.post(f"{path}/versions/1/restore", json=state_of(opened)),
    ):
        assert code_of(refused) == (409, "draft_changed")
    assert shown(carole, agent.id) == now


def test_abandoned_draft_is_gone(kb_world: World) -> None:
    """AC-6 (FR-7)."""
    world = kb_world
    agent = world.agent(world.carole, [world.contrats])
    carole = world.client_as(world.carole, world.acme)
    before = shown(carole, agent.id)
    save(carole, agent.id, instructions="Sois bref.")
    assert carole.delete(f"{AGENTS}/{agent.id}/draft").status_code == 204
    assert rows(world, "configured_agent_drafts") == []
    assert shown(carole, agent.id) == before
    again = carole.delete(f"{AGENTS}/{agent.id}/draft")
    assert code_of(again) == (404, "draft_not_found")


# --- publishing (T005) ---


def test_publication_replaces_everything_at_once(kb_world: World) -> None:
    """AC-3 (FR-8, FR-9, FR-28): the draft becomes version 2 and disappears; the entry names the
    number and the fields, never a value."""
    world = kb_world
    projets = world.kb("Projets", world.acme, members={world.carole: "editor"})
    agent = world.agent(world.carole, [world.contrats], shared_with=[world.eve])
    carole, eve = (world.client_as(person, world.acme) for person in (world.carole, world.eve))
    changes = {
        "name": "Contrats clients",
        "description": "Préavis",
        "instructions": "Sois bref.",
        "default_model_id": DEFAULT_MODEL_ID,
        "suggested_questions": QUESTIONS,
    }
    save(carole, agent.id, knowledge_base_ids=[str(projets.id)], **changes)
    before = world.audit(world.acme)

    published = publish(carole, agent.id)

    assert published.status_code == 200, published.text
    detail = published.json()
    assert {field: detail[field] for field in changes} == changes
    assert detail["knowledge_bases"] == [{"id": str(projets.id), "name": "Projets"}]
    assert (detail["version"], detail["draft"]) == (2, None)
    assert rows(world, "configured_agent_drafts") == []
    (summary,) = eve.get(AGENTS).json()
    assert (summary["name"], summary["description"], summary["suggested_questions"]) == (
        "Contrats clients",
        "Préavis",
        QUESTIONS,
    )
    fields = ",".join(sorted([*changes, "knowledge_base_ids"]))
    assert entries_since(world, before) == [
        (
            world.carole.id,
            "agent.published",
            "success",
            str(agent.id),
            {"version": 2, "fields": fields},
        )
    ]


@pytest.mark.parametrize("cause", ["base", "model", "identical", "none", "bases_deleted"])
def test_refused_publication_leaves_the_published_version(kb_world: World, cause: str) -> None:
    """AC-3 (FR-8): a base lost since it was added, a default model taken away, a draft that
    changes nothing, no draft, no base left: refused with its reason; version 1 stays, and so does
    the draft."""
    world = kb_world
    archives = world.kb("Archives", world.acme, members={world.carole: "reader"})
    agent = world.agent(world.carole, [world.contrats])
    carole = world.client_as(world.carole, world.acme)
    ids = [str(world.contrats.id), str(archives.id)]
    expected = (409, "nothing_to_publish")
    if cause == "base":
        assert save(carole, agent.id, knowledge_base_ids=ids).status_code == 200
        leave_base(world, archives, world.carole)
        expected = (404, "knowledge_base_not_found")
    elif cause == "model":
        assert save(carole, agent.id, default_model_id="openai:gpt-test").status_code == 200
        expected = (403, "model_not_allowed")
    elif cause == "identical":
        save(carole, agent.id, name="Autre")
        assert save(carole, agent.id, name=agent.name).json()["draft"] is not None
    elif cause == "bases_deleted":
        assert save(carole, agent.id, knowledge_base_ids=ids[1:]).status_code == 200
        world.execute(world.acme, "DELETE FROM knowledge_bases WHERE id = %s", archives.id)
        assert shown(carole, agent.id)["draft"]["knowledge_bases"] == []
        expected = (422, "knowledge_bases_required")
    before, row = shown(carole, agent.id), world.agent_row(agent)

    refused = publish(carole, agent.id)

    assert code_of(refused) == expected
    assert "Archives" not in refused.text
    assert (shown(carole, agent.id), world.agent_row(agent)) == (before, row)


def test_failed_publication_is_undone_whole(
    kb_world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FR-9: a failure in the middle leaves neither a half of the new version nor a lost draft."""
    world = kb_world
    agent = world.agent(world.carole, [world.contrats])
    carole = world.client_as(world.carole, world.acme)
    save(carole, agent.id, instructions="Sois bref.")
    before, row = shown(carole, agent.id), world.agent_row(agent)

    async def broken(*args: Any) -> None:
        raise RuntimeError("the database went away")

    monkeypatch.setattr(agent_drafts, "_forget_oldest", broken)
    with pytest.raises(RuntimeError, match="went away"):
        publish(carole, agent.id)
    assert (shown(carole, agent.id), world.agent_row(agent)) == (before, row)
    assert len(rows(world, "configured_agent_versions")) == 1


# --- the versions (T005, T006) ---


def test_twenty_versions_are_kept(kb_world: World) -> None:
    """AC-10 (FR-15): after 21 publications, versions 2 to 21; an old one is deleted for good, the
    published one never; the next number is 22."""
    world = kb_world
    agent = world.agent(world.carole, [world.contrats])
    carole = world.client_as(world.carole, world.acme)
    path = f"{AGENTS}/{agent.id}/versions"
    for number in range(2, 22):
        world.clock.advance(minutes=1)
        fields = {"name": f"Agent {number}"} if number % 2 else {"instructions": f"N° {number}"}
        assert change(carole, agent.id, **fields).json()["version"] == number

    listed = carole.get(path).json()
    assert [item["number"] for item in listed] == list(range(21, 1, -1))
    assert [item["is_published"] for item in listed] == [True, *[False] * 19]
    assert [item["changed_fields"] for item in listed[:2]] == [["name"], ["instructions"]]
    assert listed[0]["published_at"] > listed[1]["published_at"]
    assert code_of(carole.get(f"{path}/1")) == (404, "version_not_found")
    kept = {row["number"] for row in rows(world, "configured_agent_versions")}
    assert kept == set(range(2, 22))

    assert carole.delete(f"{path}/5").status_code == 204
    assert code_of(carole.delete(f"{path}/5")) == (404, "version_not_found")
    assert code_of(carole.delete(f"{path}/21")) == (409, "version_published")
    assert change(carole, agent.id, name="Encore").json()["version"] == 22
    kept = {row["number"] for row in rows(world, "configured_agent_versions")}
    assert kept == set(range(2, 23)) - {5}  # 20 again, the published one included


@pytest.fixture
def archived(kb_world: World) -> tuple[World, Agent, KnowledgeBase]:
    """Version 1 had « Contrats », « Archives » (that Carole no longer reads) and « Projets »
    (deleted since); version 2 has « Contrats » alone."""
    world = kb_world
    archives, projets = (
        world.kb(name, world.acme, members={world.carole: "owner"})
        for name in ("Archives", "Projets")
    )
    agent = world.agent(
        world.carole,
        [world.contrats, archives, projets],
        instructions="Consigne UN",
        suggested_questions=QUESTIONS,
    )
    carole = world.client_as(world.carole, world.acme)
    contrats = [str(world.contrats.id)]
    assert (
        change(
            carole,
            agent.id,
            instructions="Consigne DEUX",
            knowledge_base_ids=contrats,
            suggested_questions=[],
        ).status_code
        == 200
    )
    leave_base(world, archives, world.carole)
    world.execute(world.acme, "DELETE FROM knowledge_bases WHERE id = %s", projets.id)
    return world, agent, archives


def test_an_old_version_is_read_and_restored(archived: tuple[World, Agent, KnowledgeBase]) -> None:
    """AC-10, AC-11 (FR-15, FR-16): « base non accessible », « base supprimée »; both left out of
    the draft, told by their number; nothing is published before Carole does."""
    world, agent, archives = archived
    carole = world.client_as(world.carole, world.acme)
    path = f"{AGENTS}/{agent.id}/versions/1"

    version = carole.get(path)
    assert "Archives" not in version.text
    assert [(b["name"], b["deleted"]) for b in version.json()["knowledge_bases"]] == [
        ("Contrats", False),
        (None, False),
        (None, True),
    ]
    assert version.json()["instructions"] == "Consigne UN"
    entries = world.audit(world.acme)

    restored = carole.post(f"{path}/restore", json=state_of(shown(carole, agent.id)))

    assert restored.status_code == 200, restored.text
    assert "Archives" not in restored.text and str(archives.id) not in restored.text
    assert restored.json()["left_out"] == 2
    detail = restored.json()["agent"]
    assert (detail["version"], detail["instructions"]) == (2, "Consigne DEUX")
    draft = detail["draft"]
    assert (draft["instructions"], draft["suggested_questions"]) == ("Consigne UN", QUESTIONS)
    assert [base["name"] for base in draft["knowledge_bases"]] == ["Contrats"]
    assert world.audit(world.acme) == entries
    assert publish(carole, agent.id).json()["version"] == 3


def test_a_version_without_any_base_left_is_not_restored(
    archived: tuple[World, Agent, KnowledgeBase],
) -> None:
    world, agent, _ = archived
    carole = world.client_as(world.carole, world.acme)
    actes = world.kb("Actes", world.acme, members={world.carole: "owner"})
    change(carole, agent.id, knowledge_base_ids=[str(actes.id)])
    leave_base(world, world.contrats, world.carole)
    state = state_of(shown(carole, agent.id))
    refused = carole.post(f"{AGENTS}/{agent.id}/versions/1/restore", json=state)
    assert code_of(refused) == (409, "no_knowledge_base_left")
    assert rows(world, "configured_agent_drafts") == []


# --- the copy (T007) ---


def test_a_copy_is_private_and_independent(kb_world: World) -> None:
    """AC-14 (FR-21 to FR-23, FR-28): made from the published version, not from the draft; hers,
    private, version 1; changing then deleting it leaves the original as it was."""
    world = kb_world
    agent = world.agent(
        world.carole,
        [world.contrats],
        instructions="Consigne UN",
        suggested_questions=QUESTIONS,
        shared_with=[world.eve],
        shared_with_organization=True,
    )
    carole, eve = (world.client_as(person, world.acme) for person in (world.carole, world.eve))
    change(carole, agent.id, description="Préavis")
    save(carole, agent.id, instructions="Brouillon")
    original, before = shown(carole, agent.id), world.audit(world.acme)

    copied = carole.post(f"{AGENTS}/{agent.id}/duplicate")

    assert copied.status_code == 201, copied.text
    result = copied.json()
    copy_id = result["agent"]["id"]
    assert result == {
        "agent": original
        | {
            "id": copy_id,
            "name": "Juridique (copie)",
            "version": 1,
            "draft": None,
            "shares": [],
            "shared_with_organization": False,
        },
        "left_out": 0,
        "default_model_dropped": False,
    }
    assert [v["number"] for v in carole.get(f"{AGENTS}/{copy_id}/versions").json()] == [1]
    assert [found["id"] for found in eve.get(AGENTS).json()] == [str(agent.id)]
    assert entries_since(world, before) == [
        (world.carole.id, "agent.duplicated", "success", str(agent.id), {"copy_id": copy_id})
    ]
    assert change(carole, copy_id, name="Variante").status_code == 200
    assert carole.delete(f"{AGENTS}/{copy_id}").status_code == 204
    assert shown(carole, agent.id) == original


def test_a_copy_takes_only_what_is_still_allowed(
    archived: tuple[World, Agent, KnowledgeBase],
) -> None:
    """AC-15 (FR-22): the bases Carole reads, a default model still allowed, a name of 80
    characters; without any readable base, nothing is created."""
    world, _, archives = archived
    carole = world.client_as(world.carole, world.acme)
    agent = world.agent(
        world.carole,
        [world.contrats, archives],
        name="N" * 80,
        default_model_id="openai:gpt-test",
    )
    result = carole.post(f"{AGENTS}/{agent.id}/duplicate").json()
    assert (result["left_out"], result["default_model_dropped"]) == (1, True)
    assert result["agent"]["default_model_id"] is None
    assert [base["name"] for base in result["agent"]["knowledge_bases"]] == ["Contrats"]
    assert result["agent"]["name"] == "N" * 72 + " (copie)"

    lost = world.agent(world.carole, [archives])
    count = len(rows(world, "configured_agents"))
    refused = carole.post(f"{AGENTS}/{lost.id}/duplicate")
    assert code_of(refused) == (409, "no_knowledge_base_left")
    assert len(rows(world, "configured_agents")) == count


# --- the owner changes (T008) ---


@pytest.mark.parametrize("event", ["designation", "demotion", "deletion"])
def test_the_draft_leaves_with_its_owner(kb_world: World, event: str) -> None:
    """AC-17 (FR-24, FR-26): the draft of Carole is deleted; the published version and the versions
    stay, for Alice who designated herself; a deleted agent leaves nothing."""
    world = kb_world
    agent = world.agent(world.carole, [world.contrats], instructions="Consigne UN")
    carole, alice = (world.client_as(person, world.acme) for person in (world.carole, world.alice))
    change(carole, agent.id, instructions="Consigne DEUX")
    save(carole, agent.id, instructions="Brouillon")
    path = f"{AGENTS}/{agent.id}"

    if event == "designation":
        done = alice.put(f"{path}/owner", json={"user_id": str(world.alice.id)})
    elif event == "demotion":
        member = f"/api/organization/members/{world.carole.id}"
        done = alice.patch(member, json={"role": "guest"})
    else:
        done = alice.delete(path)

    assert done.is_success, done.text
    assert rows(world, "configured_agent_drafts") == []
    versions = [row["number"] for row in rows(world, "configured_agent_versions")]
    if event == "deletion":
        assert versions == []
        return
    assert sorted(versions) == [1, 2]
    row = world.agent_row(agent)
    assert row is not None and (row["instructions"], row["version"]) == ("Consigne DEUX", 2)
    hidden = carole.get(f"{path}/versions")
    assert (hidden.status_code, hidden.json()) == (404, AGENT_NOT_FOUND)
    if event == "designation":
        assert alice.get(f"{path}/versions/1").json()["instructions"] == "Consigne UN"


def test_creation_with_questions(kb_world: World) -> None:
    """FR-1, FR-17: version 1 is published with its suggested questions."""
    world = kb_world
    carole = world.client_as(world.carole, world.acme)
    created = carole.post(AGENTS, json=body(world.contrats, suggested_questions=QUESTIONS))
    assert created.json()["suggested_questions"] == QUESTIONS
    (version,) = rows(world, "configured_agent_versions")
    assert (version["number"], version["suggested_questions"]) == (1, QUESTIONS)
