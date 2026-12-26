"""Rights and isolation of the sending of a result to Google (spec 022, T015; plan P3; FR-12,
FR-13, FR-15, FR-16, FR-21; AC-7, AC-8, AC-10, AC-12).

Carole (Member of Acme, owner of « Contrats ») sends the result of her run, which cites an uploaded
document and a Drive document of « Contrats ». Her rights are read again at the sending: the base,
each cited document (the live check of Drive included), the confidentiality of the base NOW, her
role, and the run being hers, in this organization. Every refusal comes before any creation at
Google, and its message names neither a base nor a document; the refusals of FR-12 all say the
same thing. A run of somebody else, administrators included, or of another organization, answers
as one that does not exist.
"""

import uuid
from collections.abc import Awaitable, Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.services import result_exports
from tests.api.result_exports import (
    RUNS,
    Done,
    authorize_export,
    cited,
    code_of,
    creation_requests,
    drive_document,
    final,
    finished_run,
    journal,
    sending,
)
from tests.factories import Person, World

UPLOADED = "Bail-Zanzibar.pdf"
IN_DRIVE = "Avenant-Quetzal.pdf"
TITLE = "Bilan Wombat"
TEXT = "# Bilan\n\nLe préavis est de trois mois [1], l'indemnité de deux [2]."
NAMES = ("Contrats", "RH", "Ventes", UPLOADED, IN_DRIVE, TITLE)


class Story:
    """Carole's run, on « Contrats », citing [1] an uploaded document and [2] a Drive document of
    the folder she mounted on it; she is connected to Drive and has authorized the sending."""

    def __init__(self, world: World) -> None:
        self.world = world
        mount = world.mount(world.contrats, world.drive.shared_folder, world.carole)
        world.connect_drive(world.carole)
        uploaded = world.indexed_document(world.contrats, ["Préavis de trois mois"], name=UPLOADED)
        self.document, self.file = drive_document(world, mount, IN_DRIVE, "Indemnité de deux mois")
        authorize_export(world, world.carole)
        self.run = finished_run(world, world.carole, [world.contrats])
        self.sources = [cited(1, uploaded), cited(2, self.document)]
        self.carole = world.client_as(world.carole, world.acme)

    def send(self, client: TestClient | None = None, run: Done | None = None) -> Any:
        run = run or self.run
        body = sending(final(run, TEXT, self.sources), title=TITLE)
        return (client or self.carole).post(f"{RUNS}/{run.id}/exports", json=body)


@pytest.fixture
def story(drive_world: World) -> Story:
    return Story(drive_world)


def assert_names_nothing(response: Any) -> None:
    assert response.status_code != 201
    assert [name for name in NAMES if name in response.text] == []


def drive(world: World) -> Any:
    assert world.fake_drive is not None
    return world.fake_drive


# Each way of losing a right of FR-12, and how it is put right.
def _base_lost(world: World, story: Story) -> Callable[[], None]:
    world.execute(
        world.acme,
        "DELETE FROM knowledge_base_members WHERE knowledge_base_id = %s AND user_id = %s",
        world.contrats.id,
        world.carole.id,
    )
    return lambda: world.add_kb_member(world.contrats, world.carole, "owner")


def _drive_refused(world: World, story: Story) -> Callable[[], None]:
    item = drive(world).item(story.file.id)
    item.lost_by.add(world.carole.email)
    return lambda: item.lost_by.discard(world.carole.email)


def _drive_check_fails(world: World, story: Story) -> Callable[[], None]:
    drive(world).fail("server_error", file_id=story.file.id, status=500)
    return drive(world).clear_faults


def _drive_check_too_late(world: World, story: Story) -> Callable[[], None]:
    drive(world).fail("timeout", operation="files.get", file_id=story.file.id, seconds=4)
    return drive(world).clear_faults


def _drive_disconnected(world: World, story: Story) -> Callable[[], None]:
    world.forget_drive(world.carole)

    def connect_again() -> None:
        world.connect_drive(world.carole)

    return connect_again


TROUBLES: dict[str, Callable[[World, Story], Callable[[], None]]] = {
    "base lost": _base_lost,
    "Drive document refused": _drive_refused,
    "live check of Drive fails": _drive_check_fails,
    "live check of Drive too late": _drive_check_too_late,
    "Drive connection gone": _drive_disconnected,
}


def test_a_lost_right_refuses_with_one_general_message(story: Story) -> None:
    """AC-7 (FR-12): a base no longer readable, a cited Drive document that Google refuses, or a
    live check that fails, answers late or cannot be made: the sending is refused, without a
    creation at Google, always with the same message, which names nothing; logged `denied`. Put
    right, the same result is sent."""
    world = story.world
    answers = []
    for name, trouble in TROUBLES.items():
        put_right = trouble(world, story)
        refused = story.send()
        assert code_of(refused) == (409, "result_access_lost"), name
        assert_names_nothing(refused)
        assert creation_requests(world) == [], name
        answers.append(refused.json())
        put_right()
        world.clock.advance(minutes=6)  # the frank answers of Google are kept five minutes
    assert len({repr(answer) for answer in answers}) == 1

    sent = story.send()
    assert sent.status_code == 201, sent.text
    assert len(creation_requests(world)) == 1
    reasons = [(entry["outcome"], entry["reason"]) for entry in journal(world)]
    assert reasons == [("denied", "result_access_lost")] * len(TROUBLES) + [("success", None)]


@pytest.mark.parametrize("when", ["after the launch", "while the documents are checked"])
def test_a_base_become_confidential_is_never_sent(
    story: Story, monkeypatch: pytest.MonkeyPatch, when: str
) -> None:
    """AC-8 (FR-13): a base of the run, standard at its launch, is confidential at the sending:
    refused without a call to Google, with the reason, even when it changes while the cited
    documents are being checked at Google (read again just before the creation)."""
    world = story.world
    confidential = "UPDATE knowledge_bases SET level = 'confidential' WHERE id = %s"
    if when == "after the launch":
        world.execute(world.acme, confidential, world.contrats.id)
    else:
        checked = result_exports._cited_titles

        def meanwhile(*args: Any) -> Awaitable[dict[int, str] | None]:
            world.execute(world.acme, confidential, world.contrats.id)
            return checked(*args)

        monkeypatch.setattr(result_exports, "_cited_titles", meanwhile)

    refused = story.send()

    assert code_of(refused) == (409, "result_confidential")
    assert_names_nothing(refused)
    assert creation_requests(world) == []
    check = story.carole.get(f"{RUNS}/{story.run.id}/exports/check").json()
    assert (check["allowed"], check["reason"]) == (False, "result_confidential")
    assert [(e["outcome"], e["reason"]) for e in journal(world)] == [
        ("denied", "result_confidential")
    ]


def test_a_guest_may_not_send(story: Story) -> None:
    """AC-10 (FR-15): Dave, Guest, is refused by his role, even for his own run with his own
    authorization to send; nothing is asked of Google."""
    world = story.world
    authorize_export(world, world.dave)
    run = finished_run(world, world.dave, [world.contrats])
    dave = world.client_as(world.dave, world.acme)

    for response in (
        story.send(dave, run),
        dave.get(f"{RUNS}/{run.id}/exports/check"),
        story.send(dave),  # Carole's run
    ):
        assert code_of(response) == (403, "permission_denied")
        assert_names_nothing(response)
    assert creation_requests(world) == []
    assert journal(world) == []
    denied = [e["details"] for e in world.audit(world.acme) if e["action"] == "permission.denied"]
    assert denied == [{"permission": "results:export"}] * 3


def _as_if_missing(response: Any, missing: Any) -> None:
    assert code_of(response) == (404, "workflow_run_not_found")
    assert response.json() == missing.json()
    assert_names_nothing(response)


def test_a_run_of_somebody_else_does_not_exist(story: Story) -> None:
    """AC-10 (FR-16): Alice (Owner) and Bob (Admin) of Acme, and Gina of Globex, each with an
    authorization to send, ask for Carole's run, with her sealed result: it answers as a run that
    does not exist, at the check as at the sending; nothing is asked of Google, and Carole's run
    is not touched."""
    world = story.world
    people: list[tuple[Person, uuid.UUID]] = [
        (world.alice, world.acme),
        (world.bob, world.acme),
        (world.gina, world.globex),
    ]
    for person, org in people:
        authorize_export(world, person)
        client = world.client_as(person, org)
        missing = client.post(f"{RUNS}/{uuid.uuid4()}/exports", json=sending(final(story.run)))
        _as_if_missing(story.send(client), missing)
        _as_if_missing(
            client.get(f"{RUNS}/{story.run.id}/exports/check"),
            client.get(f"{RUNS}/{uuid.uuid4()}/exports/check"),
        )
    assert creation_requests(world) == []
    assert journal(world) == [] and journal(world, world.globex) == []
    assert world.query(world.acme, "SELECT * FROM result_exports") == []
    assert story.send().status_code == 201  # still hers


def test_her_authorization_follows_each_organization(story: Story) -> None:
    """AC-12 (FR-21), FR-16: Carole is also a Member of Globex, which stopped the sending. From
    Globex, her run of Acme does not exist, and her run of Globex is refused by Globex's setting;
    from Acme, she sends."""
    world = story.world
    world.add_member(world.globex, world.carole, "member")
    world.add_kb_member(world.ventes, world.carole, "reader")
    off = "UPDATE organizations SET result_export_enabled = false WHERE id = %s"
    world.execute(world.globex, off, world.globex)
    in_globex = world.client_as(world.carole, world.globex)
    globex_run = finished_run(world, world.carole, [world.ventes])

    _as_if_missing(
        story.send(in_globex),
        in_globex.post(f"{RUNS}/{uuid.uuid4()}/exports", json=sending(final(story.run))),
    )
    body = sending(final(globex_run))
    refused = in_globex.post(f"{RUNS}/{globex_run.id}/exports", json=body)
    assert code_of(refused) == (403, "result_export_disabled")
    assert_names_nothing(refused)
    assert creation_requests(world) == []
    assert [e["reason"] for e in journal(world, world.globex)] == ["result_export_disabled"]

    assert story.send().status_code == 201
    assert [e["outcome"] for e in journal(world)] == ["success"]
