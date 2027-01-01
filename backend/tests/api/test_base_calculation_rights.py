"""Who gets a calculation on a sheet of a base, who opens it again, and what stays silent (spec
061, T002; AC-4; constitution X and XI)."""

import json
import logging

import pytest

from tests.api.analyst import leave
from tests.api.test_attachment_calculations import paid, path, scripted
from tests.api.test_base_calculations import (
    ASKED,
    PAYMENTS,
    acme,
    ask,
    ended,
    reader,
    sheet,
)
from tests.api.test_drive_intersection import spec_files
from tests.api.test_rag_agent import CLAUDE, rag_run
from tests.api.test_rag_confidentiality import set_rules
from tests.factories import World
from tests.fakes.drive import FakeDrive
from tests.fakes.models import FakeModels

__all__ = ["acme"]  # the fixture
MORE = ("", "/rows/0", "/left-out")


def test_a_lost_base_closes_the_calculation(acme: World) -> None:
    """AC-4: 409 without a reason, and the answer is hidden."""
    sheet(acme)
    found, _ = ask(acme, paid(), "40 000 FCFA [C1].")
    url = path(found["thread"], found["final"])
    client = reader(acme)
    assert client.get(url).status_code == 200
    acme.add_kb_member(acme.contrats, acme.bob, "owner")
    leave(acme, acme.contrats, acme.carole)
    for more in MORE:
        refused = client.get(url + more)
        assert (refused.status_code, refused.json()["code"]) == (409, "calculation_unavailable")
        assert "versements" not in refused.text
    past = client.get(f"/api/conversations/{found['thread']}")
    assert "40 000" not in past.text and "versements" not in past.text


@pytest.mark.parametrize("gone", ["content", "original"])
def test_a_changed_file_is_not_calculated_again(acme: World, gone: str) -> None:
    document = sheet(acme)
    found, _ = ask(acme, paid(), "40 000 FCFA [C1].")
    assert acme.store is not None
    stored = acme.store.path_for(acme.acme, document.id)
    if gone == "content":
        stored.write_text(PAYMENTS.replace("Client3;1000", "Client3;1001"), "utf-8")
    else:
        stored.unlink()
    refused = reader(acme).get(path(found["thread"], found["final"]))
    assert (refused.status_code, refused.json()["code"]) == (409, "calculation_unavailable")


def test_nobody_else_opens_it(acme: World) -> None:
    """AC-4: a colleague who reads the same base, an administrator, another organization."""
    sheet(acme)
    found, _ = ask(acme, paid(), "40 000 FCFA [C1].")
    url = path(found["thread"], found["final"])
    acme.add_kb_member(acme.contrats, acme.alice, "reader")
    for someone, organization in (
        (acme.alice, acme.acme),
        (acme.bob, acme.acme),
        (acme.gina, acme.globex),
    ):
        client = acme.client_as(someone, organization)
        for more in MORE:
            assert client.get(url + more).status_code == 404


def test_a_sheet_of_another_base_is_never_given(acme: World) -> None:
    """AC-4: the sheet of « RH », which Carole does not read, is neither opened nor named."""
    secret = acme.indexed_document(
        acme.rh, [ASKED], name="salaires.csv", content=PAYMENTS.replace("1000", "7777").encode()
    )
    acme.original(secret)
    sheet(acme)
    _, models = ask(acme, paid(), "40 000 FCFA [C1].")
    sent = "\n".join(str(message.content) for call in models.received for message in call)
    assert "7777" not in sent and "salaires" not in sent


def test_nothing_of_the_sheet_in_a_log(acme: World, caplog: pytest.LogCaptureFixture) -> None:
    """FR-7."""
    caplog.set_level(logging.DEBUG)
    sheet(acme)
    ask(acme, paid("Prix"), paid(), "40 000 FCFA [C1].")
    logged = "\n".join(record.getMessage() for record in caplog.records)
    events = acme.query(acme.acme, "SELECT details FROM audit_events")
    written = json.dumps(events, default=str, ensure_ascii=False)
    for secret in ("Moussa", "Montant", "Payé", "Ventes de la semaine", "versements"):
        assert secret not in logged and secret not in written, secret
    assert '"calculation_outcome": "done"' in written


def test_a_hidden_sheet_of_drive_tells_nothing(drive_world: World, fake_drive: FakeDrive) -> None:
    """AC-4, FR-4: « Avenant confidentiel » is a sheet that Eve cannot open at Google: her cost is
    the same without it, and its file is never asked for."""
    world = drive_world
    world.connect_drive(world.eve)
    set_rules(world, [CLAUDE], [])
    spec_files(world)
    body = {"message": ASKED, "forge": True, "mode": "question"}
    body |= {"knowledge_base_ids": [str(world.contrats.id)]}

    def cost() -> float:
        client = world.client_as(world.eve, world.acme, models=FakeModels())
        chosen = client.post("/api/choices", json=body)
        assert chosen.status_code == 200, chosen.text
        return float(chosen.json()["max_cost_usd"])

    before, hidden = cost(), world.drive.amendment
    world.worker_query(
        world.acme,
        "UPDATE documents SET media_type = 'xlsx' FROM drive_items i"
        " WHERE i.id = documents.drive_item_id AND i.file_id = %s RETURNING documents.id",
        hidden.id,
    )
    assert cost() == before
    fake_drive.clear_requests()
    models = scripted("[NOT_FOUND]", "autre question", "[NOT_FOUND]")
    client = world.client_as(world.eve, world.acme, models=models)
    found = ended(rag_run(client, [world.contrats], ASKED, mode="stream"))
    assert found["final"]["calculations"] == [] and "notice" not in found
    assert hidden.id not in {request.file_id for request in fake_drive.requests}
