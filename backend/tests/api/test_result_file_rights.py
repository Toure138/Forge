"""Who may download a result as a file, and what stops them (spec 036, T014; FR-13 to FR-15; AC-7,
AC-8; constitution X and XI)."""

import uuid
from typing import Any

import pytest

from tests.api.analyst import leave
from tests.api.calculations import Sales
from tests.api.missions import code
from tests.api.result_exports import (
    RUNS,
    authorize_export,
    cited,
    code_of,
    final,
    finished_run,
    sending,
)
from tests.api.result_files import (
    SETTING,
    Given,
    analyst_result,
    deck_of,
    lines_of,
    made,
    mission_result,
    word_of,
)
from tests.api.test_conversation_reading import seed_rag
from tests.api.test_result_export_rights import TEXT as CITED_TEXT
from tests.api.test_result_export_rights import TROUBLES, Story
from tests.factories import World

TEXT = "# Les préavis\n\n## Le bail\n\n- Trois mois [#]"
NOT_FOUND = (404, "conversation_not_found")
LOST = (409, "result_access_lost")


@pytest.fixture
def desk(kb_world: World) -> World:
    kb_world.indexed_document(kb_world.contrats, ["Préavis de trois mois"], name="Bail.pdf")
    return kb_world


def test_the_file_of_another_person_looks_missing(desk: World) -> None:
    """AC-7: Alice, Owner of the organization and Reader of the base, Bob, an administrator, and
    Gina, of another organization, get the answer of a result that does not exist. A Guest has
    none."""
    desk.add_kb_member(desk.contrats, desk.alice, "reader")
    given = analyst_result(desk, TEXT)
    missing = given.path.replace(given.final["message_id"], str(uuid.uuid4()))
    for person, organization in (
        (desk.alice, desk.acme),
        (desk.bob, desk.acme),
        (desk.gina, desk.globex),
        (desk.carole, desk.globex),
    ):
        client = desk.client_as(person, organization)
        if person is desk.carole:
            assert given.ask(client).status_code == 404  # she is not of this organization
            continue
        absent = client.post(missing, json={"format": "word", "title": "x"})
        assert given.ask(client).json() == absent.json() == given.check(client).json(), person.key
        assert code(given.ask(client)) == NOT_FOUND
    dave = desk.client_as(desk.dave, desk.acme)
    assert code(given.ask(dave)) == code(given.check(dave)) == (403, "permission_denied")
    assert given.client.get(missing).json()["code"] == "conversation_not_found"
    assert made(desk) == []


@pytest.mark.parametrize("lost", ["base", "document"])
@pytest.mark.parametrize("agent", ["analyst", "mission"])
def test_a_right_that_is_lost_refuses_the_file(desk: World, agent: str, lost: str) -> None:
    """AC-7: as in the history: nothing of the result, nor why."""
    given = (analyst_result if agent == "analyst" else mission_result)(desk, TEXT)
    assert lines_of(given.ask())[0] == "Bilan"
    if lost == "base":
        desk.add_kb_member(desk.contrats, desk.bob, "owner")
        leave(desk, desk.contrats, desk.carole)
    else:
        documents = f"/api/knowledge-bases/{desk.contrats.id}/documents"
        document = given.final["citations"][0]["document_id"]
        assert given.client.delete(f"{documents}/{document}").status_code == 204
    refused = given.ask()
    assert code(refused) == code(given.check()) == LOST
    assert not any(word in refused.text for word in ("Contrats", "Bail", "préavis"))
    assert [(e["target"], e["outcome"], e.get("reason")) for e in made(desk)] == [
        (agent, "success", None),
        (agent, "denied", "result_access_lost"),
    ]


def test_a_confidential_result_says_so_on_every_page(desk: World) -> None:
    """AC-7 (FR-14): downloaded by its author, with its mention; the level is that of now."""
    given = mission_result(desk, TEXT, slides=True)
    assert given.check().json()["confidential"] is False
    assert "Confidentiel" not in str(deck_of(given.ask(format="slides")))
    desk.execute(
        desk.acme,
        "UPDATE knowledge_bases SET level = 'confidential' WHERE id = %s",
        desk.contrats.id,
    )
    assert given.check().json()["confidential"] is True
    assert all("Confidentiel" in slide for slide in deck_of(given.ask(format="slides")))
    header = word_of(given.ask()).sections[0].header
    assert [one.text for one in header.paragraphs] == ["Confidentiel"]


@pytest.fixture
def story(drive_world: World) -> Story:
    return Story(drive_world)


def test_a_workflow_file_reads_the_rights_again(story: Story) -> None:
    """AC-7: like a sending to Google, whatever the trouble; a run of somebody else does not
    exist."""
    world, path = story.world, f"{RUNS}/{story.run.id}/file"
    result = final(story.run, CITED_TEXT, story.sources)

    def ask(client: Any = None) -> Any:
        return (client or story.carole).post(path, json={"title": "Bilan", "result": result})

    for name, trouble in TROUBLES.items():
        put_right = trouble(world, story)
        assert code_of(ask()) == LOST, name
        put_right()
        world.clock.advance(minutes=6)
    assert lines_of(ask())[-1] == "[2] Avenant-Quetzal.pdf"
    for person, organization in (
        (world.alice, world.acme),
        (world.bob, world.acme),
        (world.gina, world.globex),
    ):
        client = world.client_as(person, organization)
        assert code_of(ask(client)) == code_of(client.get(path)) == (404, "workflow_run_not_found")
    assert code_of(ask(world.client_as(world.dave, world.acme))) == (403, "permission_denied")


def test_a_confidential_workflow_is_downloaded_but_never_sent(drive_world: World) -> None:
    """FR-14 beside 022, FR-13."""
    world = drive_world
    document = world.indexed_document(world.contrats, ["Préavis"], name="Bail.pdf")
    authorize_export(world, world.carole)
    run = finished_run(world, world.carole, [world.contrats])
    world.execute(
        world.acme,
        "UPDATE knowledge_bases SET level = 'confidential' WHERE id = %s",
        world.contrats.id,
    )
    carole = world.client_as(world.carole, world.acme)
    result = final(run, "Trois mois [1].", [cited(1, document)])
    assert code_of(carole.post(f"{RUNS}/{run.id}/exports", json=sending(result))) == (
        409,
        "result_confidential",
    )
    assert carole.get(f"{RUNS}/{run.id}/file").json()["confidential"] is True
    file = carole.post(f"{RUNS}/{run.id}/file", json={"title": "Bilan", "result": result})
    assert word_of(file).sections[0].header.paragraphs[0].text == "Confidentiel"


def test_the_organization_stops_every_file(drive_world: World) -> None:
    """AC-8: Bob stops Word, PowerPoint and Excel for Acme, and for Acme only; the text stays on
    the screen. Carole may not change it; the change is logged with its value and nothing else."""
    world = drive_world
    sales = Sales(world)
    thread_of = sales.result()
    message = thread_of["message_id"]
    given = Given(sales.carole, sales.models, thread_of, sales.thread)
    run = finished_run(world, world.carole, [world.contrats])
    workflow = {"title": "Bilan", "result": final(run, "Bilan.")}
    bob, gina = world.client_as(world.bob, world.acme), world.client_as(world.gina, world.globex)

    def attempts() -> list[int]:
        return [
            given.ask().status_code,
            given.check().status_code,
            sales.carole.get(f"{sales.path}/workbook").status_code,
            sales.carole.post(f"{RUNS}/{run.id}/file", json=workflow).status_code,
            sales.carole.get(f"{RUNS}/{run.id}/file").status_code,
        ]

    assert attempts() == [200] * 5
    assert code(sales.carole.put(SETTING, json={"enabled": False})) == (403, "permission_denied")
    assert bob.put(SETTING, json={"enabled": "non"}).status_code == 422
    stopped = bob.put(SETTING, json={"enabled": False})
    assert stopped.json()["result_files_enabled"] is False
    assert sales.carole.get("/api/organization").json()["result_files_enabled"] is False
    assert gina.get("/api/organization").json()["result_files_enabled"] is True
    assert attempts() == [403] * 5
    assert code(given.ask()) == (403, "result_files_disabled")
    shown = sales.carole.get(f"/api/conversations/{sales.thread}").json()["exchanges"][-1]
    assert (shown["answer"]["status"], shown["answer"]["message_id"]) == ("shown", message)
    assert bob.put(SETTING, json={"enabled": True}).status_code == 200
    assert attempts() == [200] * 5
    changes = [
        (e["actor_user_id"], e["details"])
        for e in world.audit(world.acme)
        if e["action"] == "organization.result_files_changed"
    ]
    assert changes == [(world.bob.id, {"enabled": False}), (world.bob.id, {"enabled": True})]


def test_only_a_result_becomes_a_file(desk: World) -> None:
    """FR-1: neither the answer of the RAG agent, nor that of the assistant, nor the message of the
    person."""
    thread = seed_rag(desk, 1)
    carole = desk.client_as(desk.carole, desk.acme)
    shown = carole.get(f"/api/conversations/{thread}").json()["exchanges"][0]["answer"]
    path = f"/api/conversations/{thread}/messages/{shown['message_id']}/file"
    assert code(carole.get(path)) == NOT_FOUND
