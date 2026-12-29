"""Search, RAG and citations on passages indexed with their document context (spec 011, T013;
AC-1, AC-3, AC-4, AC-5).

The documents are indexed by the real worker under `context-v1`: their vectors carry the name and
the headings, their stored text does not. The rights are those of specs 004, 006 and 007, applied
in the SQL before any ranking: a distinctive title of a document the person may not read never
shows, whether in the results, in what the model receives or in a citation.
"""

import hashlib
from typing import Any

from app.agents.rag.citations import short_id
from app.ingestion.reader import Block, ParsedDocument
from tests.api.test_drive_intersection import open_citation, rag, received
from tests.api.test_rag_agent import CLAUDE
from tests.factories import Person, World
from tests.fakes import files
from tests.fakes.drive import FakeDrive
from tests.fakes.models import FakeModels
from tests.ingestion.conftest import run_worker_until_idle
from tests.ingestion.test_context_backfill import queue_context
from tests.ingestion.test_drive_content import private_folder
from tests.ingestion.test_drive_sync import carole_mounts, due_tomorrow
from tests.ingestion.test_search_terms_ingestion import passages
from tests.ingestion.test_worker import Script

SEARCH = "/api/knowledge-bases/search"
CONTEXT = {"embedding_input_policy": "context-v1"}
BODY = "Le préavis est de trois mois."
SECRET = "ORNITHORYNQUE"


def headed(title: str, body: str = BODY) -> ParsedDocument:
    return ParsedDocument(
        blocks=(
            Block(kind="heading", text=title, page=1, level=1),
            Block(kind="paragraph", text=body, page=2),
        ),
        page_count=2,
        location_kind="page",
    )


def search(world: World, person: Person, kb_id: Any, question: str) -> Any:
    client = world.client_as(person, world.acme)
    body = {"query": question, "knowledge_base_ids": [str(kb_id)], "limit": 8}
    return client.post(SEARCH, json=body)


def ask(world: World, person: Person, reply: str, question: str) -> tuple[Any, FakeModels]:
    models = FakeModels(by_model={CLAUDE: [reply]})
    client = world.client_as(person, world.acme, models=models)
    response = rag(client, question, kb_id=world.contrats.id)
    assert response.status_code == 200, response.text
    return response.json(), models


def test_context_finds_the_right_document_and_keeps_the_source_text(kb_world: World) -> None:
    """AC-1, AC-3: two documents with the same text, different names and headings: the vector of
    the one whose context matches the question is nearer; the results, the model's passages and
    the citation keep the stored text and its source marks, never the prefix of the vectors."""
    world = kb_world
    script = Script(world)
    nord = script.add(headed("Résiliation du bail"), name="Bail Nord.pdf")
    script.add(headed("Tarifs de la cantine"), name="Menu Sud.pdf")
    run_worker_until_idle(world, reader=script.reader(), settings=CONTEXT)
    question = "Résiliation du bail : quel préavis ?"

    response = search(world, world.carole, world.contrats.id, question)

    assert response.status_code == 200, response.text
    hits = response.json()["hits"]
    assert [hit["document_name"] for hit in hits] == ["Bail Nord.pdf", "Menu Sud.pdf"]
    assert hits[0]["score"] > hits[1]["score"]  # the same text: only the context differs
    assert [hit["text"] for hit in hits] == [BODY, BODY]
    address = hits[0]["address"]
    assert (address["heading_path"], address["page_start"]) == (["Résiliation du bail"], 2)

    [chunk] = passages(world, nord)
    body, models = ask(world, world.carole, f"Trois mois [{short_id(chunk['id'])}].", question)
    shown = received(models)
    assert BODY in shown and "Bail Nord.pdf\nRésiliation du bail\n\n" not in shown
    view = open_citation(world, world.carole, body["thread_id"], body["rag"]["message_id"])
    assert view["status"] == "available"
    citation = view["citation"]
    assert citation["text"] == BODY
    assert citation["address"]["heading_path"] == ["Résiliation du bail"]
    assert citation["document_name"] == "Bail Nord.pdf"


def test_distinctive_titles_of_unreadable_documents_never_show(
    drive_world: World, fake_drive: FakeDrive
) -> None:
    """AC-5: another organization, a base Eve is not a member of and a Drive file she may not
    open all carry a distinctive title in their context; none of it reaches her results, the
    model nor a citation; a citation of a Drive file opened after its share is taken back is
    refused."""
    world = drive_world
    script = Script(world)
    script.add(headed("Préavis du bail"), name="Bail Nord.pdf")
    script.add(headed(f"{SECRET} paie"), name=f"Paie {SECRET}.pdf", kb=world.rh)
    script.add(headed(f"{SECRET} tarifs"), name=f"Tarif {SECRET}.pdf", kb=world.ventes)
    hidden, readable = files.pdf(31), files.pdf(32)
    _, annex = private_folder(
        world, fake_drive, {f"Dossier {SECRET}.pdf": hidden, "Annexe lisible.pdf": readable}
    )
    fake_drive.share(annex.id, user=world.eve.email)
    script.answers[hashlib.sha256(hidden).hexdigest()] = headed(f"{SECRET} direction")
    script.answers[hashlib.sha256(readable).hexdigest()] = headed("Annexe du bail")
    carole_mounts(world, world.drive.private_folder)
    run_worker_until_idle(world, reader=script.reader(), settings=CONTEXT)
    world.connect_drive(world.eve)
    question = f"{SECRET} : préavis du bail et annexe ?"

    response = search(world, world.eve, world.contrats.id, question)
    assert response.status_code == 200, response.text
    names = {hit["document_name"] for hit in response.json()["hits"]}
    assert names == {"Bail Nord.pdf", "Annexe lisible.pdf"}
    assert SECRET.lower() not in response.text.lower()
    for kb in (world.rh, world.ventes):
        assert search(world, world.eve, kb.id, question).status_code == 404

    [annex_row] = [
        row
        for row in world.worker_query(
            world.acme,
            "SELECT c.id FROM chunks c JOIN documents d ON d.id = c.document_id"
            " WHERE d.name = 'Annexe lisible.pdf'",
        )
    ]
    body, models = ask(world, world.eve, f"Annexe [{short_id(annex_row['id'])}].", question)
    assert SECRET.lower() not in received(models).replace(question, "").lower()
    thread_id, message_id = body["thread_id"], body["rag"]["message_id"]
    view = open_citation(world, world.eve, thread_id, message_id)
    assert (view["status"], view["citation"]["document_name"]) == (
        "available",
        "Annexe lisible.pdf",
    )

    fake_drive.unshare(annex.id, world.eve.email)
    world.clock.advance(minutes=5, seconds=1)
    world.renew_sessions()
    assert open_citation(world, world.eve, thread_id, message_id) == {
        "status": "access_removed",
        "citation": None,
        "preview": None,
    }


def test_a_citation_still_opens_after_a_refresh_and_a_renaming(
    drive_world: World, fake_drive: FakeDrive
) -> None:
    """AC-4, T025: a citation given before the context refresh opens on the same passage after it,
    then after the Drive file is renamed and refreshed again (under its new name)."""
    world = drive_world
    script = Script(world)
    content = files.pdf(33)
    (item,) = private_folder(world, fake_drive, {"Bail Nord.pdf": content})
    script.answers[hashlib.sha256(content).hexdigest()] = headed("Résiliation du bail")
    carole_mounts(world, world.drive.private_folder)
    run_worker_until_idle(world, reader=script.reader())
    [row] = world.worker_query(world.acme, "SELECT id FROM documents")
    [chunk] = passages(world, row["id"])
    body, _ = ask(world, world.carole, f"Trois mois [{short_id(chunk['id'])}].", "Quel préavis ?")

    def opened() -> Any:
        world.renew_sessions()
        return open_citation(world, world.carole, body["thread_id"], body["rag"]["message_id"])

    before = opened()
    assert (before["status"], before["citation"]["text"]) == ("available", BODY)

    vectors = [chunk["embedding"]]
    for name in ("Bail Nord.pdf", "Bail Sud.pdf"):
        if name != item.name:
            fake_drive.rename(item.id, name)
            due_tomorrow(world)
            run_worker_until_idle(world, reader=script.reader(), settings=CONTEXT)
        queue_context(world, row["id"])
        run_worker_until_idle(world, reader=script.reader(), settings=CONTEXT)
        [refreshed] = passages(world, row["id"])
        vectors.append(refreshed["embedding"])
        after = opened()
        assert after["status"] == "available"
        assert after["citation"] == before["citation"] | {"document_name": name}
    assert len({str(vector) for vector in vectors}) == 3  # refreshed twice
