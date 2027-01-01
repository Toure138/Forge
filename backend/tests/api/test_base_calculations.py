"""An exact calculation on a sheet of a knowledge base, in a plain question (spec 061, T001, T003;
AC-1 to AC-3). Every model is fake."""

from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from tests.api.test_attachment_calculations import (
    NOTHING,
    cells,
    paid,
    path,
    plain,
    scripted,
)
from tests.api.test_conversations import sse_events
from tests.api.test_rag_agent import CLAUDE, rag_run
from tests.api.test_rag_confidentiality import set_rules
from tests.factories import IndexedDocument, World
from tests.fakes.models import FakeModels

ASKED = "Calcule la somme totale versée"
# Forty payments of 1 000, and one that does not count: a search finds a few of them only.
ROWS = [*(f"Client{n};1000;Payé" for n in range(40)), "Moussa;4000;Annulé"]
PAYMENTS = "\n".join(["Client;Montant (FCFA);Statut", *ROWS])


@pytest.fixture
def acme(kb_world: World) -> World:
    set_rules(kb_world, [CLAUDE], [])
    return kb_world


def sheet(
    world: World,
    name: str = "versements.csv",
    content: str = PAYMENTS,
    found: tuple[str, ...] = ("Client0 1000 Payé", "Client1 1000 Payé"),
) -> IndexedDocument:
    document = world.indexed_document(
        world.contrats,
        list(found),
        name=name,
        content=content.encode(),
    )
    world.original(document)
    return document


def reader(world: World, models: FakeModels | None = None) -> TestClient:
    return world.client_as(world.carole, world.acme, models=models)


def ask(world: World, *replies: Any, **extra: Any) -> tuple[dict[str, Any], FakeModels]:
    models = scripted(*replies)
    response = rag_run(reader(world, models), [world.contrats], ASKED, mode="stream", **extra)
    return ended(response), models


def ended(response: httpx.Response) -> dict[str, Any]:
    assert response.status_code == 200, response.text
    found = dict(sse_events(response.text))
    assert "error" not in found, response.text
    return found | {"thread": found["metadata"]["thread_id"]}


def steps(response: httpx.Response) -> list[str]:
    return [data["name"] for name, data in sse_events(response.text) if name == "step"]


def test_the_total_is_the_one_of_every_row(acme: World) -> None:
    """AC-1: and what it counts can be opened."""
    sheet(acme)
    found, models = ask(acme, paid(), "Vous avez reçu 40 000 FCFA [C1].")
    final = found["final"]
    assert final["outcome"] == "answered" and "40 000 FCFA" in plain(final["text"])
    assert "40 000 FCFA" in plain(str(models.received[-1][-1].content))
    client = reader(acme)
    shown = client.get(path(found["thread"], final)).json()
    assert [document["name"] for document in shown["documents"]] == ["versements.csv"]
    assert (shown["rows_read"], shown["left_out"]) == (41, 1)
    counted = client.get(path(found["thread"], final) + "/rows/0").json()
    assert len(cells(counted)) == 40


def test_a_total_that_cannot_be_made_is_said(acme: World) -> None:
    """AC-2: the model is told to give no total, and the person is told too."""
    sheet(acme)
    found, models = ask(acme, paid("Prix"), paid("Prix"), "Le calcul exact n'a pas pu être fait.")
    assert found["notice"]["code"] == "calculation_failed"
    assert found["final"]["calculations"] == []
    assert "could not make an exact calculation" in str(models.received[-1][0].content)


def test_texts_alone_cost_nothing_more(acme: World) -> None:
    """AC-3: one call, no step, and the announced cost is lower than with a sheet."""
    acme.indexed_document(acme.contrats, ["Le préavis est de trois mois."], name="contrat.pdf")
    models = scripted("[NOT_FOUND]")
    response = rag_run(reader(acme, models), [acme.contrats], ASKED, mode="stream")
    assert "calculation" not in steps(response)
    assert all("call to Recipe" not in str(sent[0].content) for sent in models.received)

    body = {"message": ASKED, "forge": True, "mode": "question"}
    body |= {"knowledge_base_ids": [str(acme.contrats.id)]}
    costs = []
    for with_a_sheet in (False, True):
        if with_a_sheet:
            sheet(acme)
        chosen = reader(acme, FakeModels()).post("/api/choices", json=body)
        assert chosen.status_code == 200, chosen.text
        costs.append(chosen.json()["max_cost_usd"])
    assert costs[1] > costs[0] > 0


def test_a_question_without_calculation_is_answered_as_before(acme: World) -> None:
    """FR-3."""
    document = sheet(acme)
    mark = f"[{document.chunks[0].hex[:8]}]"
    found, models = ask(acme, NOTHING, f"Client0 a payé {mark}.")
    assert found["final"]["calculations"] == [] and "notice" not in found
    assert found["final"]["text"] == "Client0 a payé [1]."
    assert len(models.received) == 2


def test_six_sheets_are_not_added_up_in_part(acme: World) -> None:
    """Too many sheets found: nothing is calculated, unless the question names the ones it wants."""
    for n in range(6):  # one extract each: a search gives them all
        content = f"{PAYMENTS}\nClient{n};{n};Annulé"
        sheet(acme, f"caisse{n}.csv", content, ("Client0 1000 Payé",))
    found, models = ask(acme, "Le calcul exact n'a pas pu être fait.")
    assert found["final"]["calculations"] == []
    assert "the tables are too large" in str(models.received[-1][0].content)
    named = scripted(paid(), "40 000 FCFA [C1].")
    question = "Quel est le total de caisse3 ?"
    answer = ended(rag_run(reader(acme, named), [acme.contrats], question, mode="stream"))
    shown = reader(acme).get(path(answer["thread"], answer["final"])).json()
    assert [document["name"] for document in shown["documents"]] == ["caisse3.csv"]
