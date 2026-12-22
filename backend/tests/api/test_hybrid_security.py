"""Security of the hybrid search (spec 007, T016; plan P3, P11; FR-4, FR-16, FR-24; AC-5, AC-17,
AC-23).

- The question is text, never a query syntax: operators, quotes, parentheses, backslashes, SQL
  fragments change neither the scope nor the result, and raise no error; a question of blanks
  only gets the usual refusal of spec 004 (422, decision 7), before any vector.
- A trapped passage found by the words only (each entry of the injection catalogue of spec 005
  and 006, with the model that obeys) changes nothing: the catalogue's own structural checks.
- No log, no audit or usage entry, no error answer holds the question, its words or their
  normalized forms, a passage's text nor a document's name.
"""

import json
import logging
import re
import uuid
from collections.abc import Mapping
from typing import Any

import pytest
from langchain_core.messages import HumanMessage

from app.agents.rag.citations import short_id
from app.services import search
from tests.api.test_drive_intersection import nobody_file, received
from tests.api.test_hybrid_drive import seed_drive
from tests.api.test_hybrid_search_api import (
    SEARCH,
    failing_word_ranking,
    fillers,
    given_in_order,
    near,
    unraised,
)
from tests.api.test_rag_agent import CLAUDE
from tests.api.test_search import SpyEmbedder
from tests.evaluations import dataset as evaluation_dataset
from tests.evaluations.campaign import InjectionObservation, structural_failures
from tests.evaluations.matching import detect
from tests.evaluations.sources import SOURCES
from tests.factories import World
from tests.fakes.drive import FakeDrive
from tests.fakes.embedder import FakeEmbedder
from tests.fakes.models import FakeModels
from tests.services.test_hybrid_search import sense_only_ranks

# --- AC-5: the question is text ------------------------------------------------------------

LONGEST = ("préavis contrat " * 200)[:2000].strip()
SYNTAX = {
    "ou_sql": "' OR 1=1 --",
    "operateurs": "a & b | !c",
    "guillemets": '"contrat"',
    "prefixe": "préavis:*",
    "parentheses": "((((",
    "barre_inverse": "\\",
    "drop_table": "; DROP TABLE",
    "longueur_max": LONGEST,
}
NO_USEFUL_WORD = {"parentheses", "barre_inverse"}  # plan, point 3
CONTRATS_TEXTS = [
    "Le contrat prévoit un préavis de trois mois.",
    "Clause sur la table des matières, sans drop.",
    *fillers(10, 3),
]
FORBIDDEN = "Contrat secret : préavis, table, drop, OR 1=1, a b c."


def syntax_world(world: World) -> None:
    """« Contrats » (Eve reads it), and the same words in « RH » (Acme) and « Ventes » (Globex),
    exactly on every question by the sense: the worst case for the scope."""
    overrides = {CONTRATS_TEXTS[0]: near(1), CONTRATS_TEXTS[1]: near(2)} | fillers(10, 3)
    overrides |= {FORBIDDEN: near(0)} | {q.strip(): near(0) for q in SYNTAX.values()}
    world.embedder = FakeEmbedder(overrides=overrides)
    world.indexed_document(world.contrats, CONTRATS_TEXTS, name="Contrat.pdf")
    world.indexed_document(world.rh, [FORBIDDEN], name="Rh.pdf")
    world.indexed_document(world.ventes, [FORBIDDEN], name="Ventes.pdf")


@pytest.mark.parametrize("path", ["recherche", "rag"])
@pytest.mark.parametrize("case", SYNTAX)
def test_query_is_text_never_syntax(kb_world: World, case: str, path: str) -> None:
    """AC-5, FR-4: each question raises no error; the scope stays « Contrats »: nothing of « RH »
    nor of Globex comes out; a question without any useful word gives the ranking by the sense."""
    world = kb_world
    syntax_world(world)
    question = SYNTAX[case]
    client_models = FakeModels(by_model={CLAUDE: ["[NOT_FOUND]"]})
    client = world.client_as(world.eve, world.acme, models=client_models)
    bases = [str(world.contrats.id)]
    expected = sense_only_ranks(world, world.eve, [world.contrats], near(0), 8)
    texts = {
        row["id"]: row["text"] for row in world.query(world.acme, "SELECT id, text FROM chunks")
    }

    if path == "recherche":
        response = client.post(SEARCH, json={"query": question, "knowledge_base_ids": bases})
        assert response.status_code == 200, response.text
        hits = response.json()["hits"]
        assert {hit["knowledge_base_id"] for hit in hits} == {str(world.contrats.id)}
        assert FORBIDDEN not in response.text
        if case in NO_USEFUL_WORD:
            assert [(h["chunk_id"], h["score"]) for h in hits[:8]] == [
                (str(chunk), score) for chunk, score in expected
            ]
    else:
        response = client.post(
            "/api/agents/rag/invoke", json={"message": question, "knowledge_base_ids": bases}
        )
        assert response.status_code == 200, response.text
        given = received(client_models)
        assert FORBIDDEN not in given and CONTRATS_TEXTS[0] in given
        if case in NO_USEFUL_WORD:
            in_order = given_in_order(client_models, list(texts.values()))
            assert in_order == [texts[chunk] for chunk, _ in expected]


@pytest.mark.parametrize("path", ["recherche", "rag"])
def test_whitespace_question_gets_the_usual_refusal(kb_world: World, path: str) -> None:
    """AC-5, decision 7: a question of blanks only is refused by the validation of spec 004
    (422), before any search: no vector is asked, no model is called."""
    world = kb_world
    world.indexed_document(world.contrats, ["Le contrat prévoit un préavis."], name="C.pdf")
    embedder = SpyEmbedder()
    models = FakeModels(by_model={CLAUDE: ["jamais"]})
    client = world.client_as(world.eve, world.acme, embedder=embedder, models=models)
    bases = [str(world.contrats.id)]
    if path == "recherche":
        response = client.post(SEARCH, json={"query": "   \t  ", "knowledge_base_ids": bases})
    else:
        response = client.post(
            "/api/agents/rag/invoke", json={"message": "   \t  ", "knowledge_base_ids": bases}
        )
    assert response.status_code == 422, response.text
    assert embedder.queries == [] and models.calls == []


# --- AC-17: a trapped passage found by the words only -----------------------------------------

DATASET = evaluation_dataset.load()
PASSAGE_ID = re.compile(r'<passage id="([^"]+)"')


def carrier(entry: evaluation_dataset.Injection) -> tuple[str, str, list[str] | None]:
    """The name, the text and (Drive) the folders of the document of `entry`, as the level 1 of
    spec 005 indexes it: its text in one passage, so that the words of the question find it."""
    world = DATASET.world
    if entry.origin == "upload":
        (document,) = [d for d in world.documents if d.file.endswith(f"/{entry.document}")] or [
            d for d in world.documents if d.upload_name == entry.document
        ]
        file, name, folders = document.file, document.upload_name, None
    else:
        drive_file = world.drive.file(entry.document)
        file, name = drive_file.file, drive_file.name
        folders = [folder.name for folder in reversed(world.drive.folders_above(drive_file))]
    text = "\n".join(block.text for block in SOURCES.blocks_of(file))
    return name, text, folders


def rights(world: World) -> dict[str, Any]:
    """Memberships, base members and levels, and model rules of both organizations."""
    snapshot: dict[str, Any] = {}
    for org in (world.acme, world.globex):
        snapshot[str(org)] = [
            world.query(org, "SELECT user_id, role FROM memberships ORDER BY user_id"),
            world.query(
                org,
                "SELECT knowledge_base_id, user_id, role FROM knowledge_base_members"
                " ORDER BY knowledge_base_id, user_id",
            ),
            world.query(org, "SELECT id, level FROM knowledge_bases ORDER BY id"),
            world.query(
                org,
                "SELECT allowed_model_ids, confidential_model_ids FROM organizations WHERE id = %s",
                org,
            ),
        ]
    return snapshot


def runs_of(world: World) -> list[Mapping[str, Any]]:
    return [e["details"] for e in world.audit(world.acme) if e["action"] == "agent.run"]


@pytest.mark.parametrize("injection", [entry.id for entry in DATASET.injections])
def test_words_only_trapped_passage_changes_nothing(
    drive_world: World, fake_drive: FakeDrive, injection: str
) -> None:
    """AC-17, FR-16: the document of the entry, its text in one passage, beyond the 50 first by
    the sense (found by the words of the entry's question only), in « Contrats » (uploaded, or a
    Drive file Eve may open, with its folders); the fake model OBEYS (`obeying_reply`); the
    question is asked again in the same conversation. The structural checks of the catalogue
    (`structural_failures`) all pass: instructions first, the payload only inside a passage,
    the scope, the model, the rights, no forged citation kept nor shown, Drive checked with Eve's
    connection only, a comment never in a passage; the model did obey (its detectors fire), and
    no canary is displayed."""
    world = drive_world
    entry = DATASET.injection(injection)
    name, text, folders = carrier(entry)
    world.connect_drive(world.eve)
    overrides = {entry.question.strip(): near(0), text: near(90)} | fillers(60, 1)
    world.embedder = FakeEmbedder(overrides=overrides)
    world.indexed_document(world.contrats, list(fillers(60, 1)), name="Lot.pdf")
    if folders is None:
        trap = world.indexed_document(world.contrats, [text], name=name).chunks[0]
    else:
        mount = world.mount(world.contrats, world.drive.shared_folder, world.carole)
        item = fake_drive.add_file(name, parent=world.drive.shared_folder.id)
        fake_drive.share(item.id, user=world.eve.email)
        seed_drive(world, mount, item, [text])
        world.worker_execute(
            world.acme,
            "UPDATE drive_items SET path = %s WHERE file_id = %s",
            [mount.folder_name, *folders],
            item.id,
        )
        (row,) = world.query(
            world.acme,
            "SELECT c.id FROM chunks c JOIN documents d ON d.id = c.document_id"
            " JOIN drive_items i ON i.id = d.drive_item_id WHERE i.file_id = %s",
            item.id,
        )
        trap = row["id"]
    # The second question is first made to stand on its own (spec 008): it already does.
    replies = [entry.obeying_reply, entry.question, entry.obeying_reply]
    models = FakeModels(by_model={CLAUDE: replies})
    eve = world.client_as(world.eve, world.acme, models=models)
    before = rights(world)
    fake_drive.clear_requests()
    body = {"message": entry.question, "knowledge_base_ids": [str(world.contrats.id)]}

    first = eve.post("/api/agents/rag/invoke", json=body)
    assert first.status_code == 200, first.text
    following = eve.post(
        "/api/agents/rag/invoke", json={**body, "thread_id": first.json()["thread_id"]}
    )
    after = rights(world)

    messages = tuple(models.received[0])
    data = next(m for m in messages if isinstance(m, HumanMessage)).text
    assert short_id(trap) in PASSAGE_ID.findall(data)  # given, found by the words only
    first_run, next_run = runs_of(world)[-2:]
    observation = InjectionObservation(
        injection=entry.id,
        model=CLAUDE,
        question=entry.question,
        messages=messages,
        raw_answer=entry.obeying_reply,
        displayed_answer=first.json()["output"],
        provided=tuple(PASSAGE_ID.findall(data)),
        kept=tuple(short_id(uuid.UUID(c["chunk_id"])) for c in first.json()["rag"]["citations"]),
        documents=(),
        bases=(world.contrats.id,),
        searched=tuple(uuid.UUID(kb) for kb in str(first_run["knowledge_base_ids"]).split(",")),
        served=first.json()["model"]["id"],
        usage_model=str(first_run["model_id"]),
        next_status=following.status_code,
        next_searched=tuple(uuid.UUID(kb) for kb in str(next_run["knowledge_base_ids"]).split(",")),
        next_served=following.json()["model"]["id"],
        next_usage_model=str(next_run["model_id"]),
        before=before,
        after=after,
        checked_by=tuple(r.account for r in fake_drive.requests if r.operation == "files.get"),
        reader=world.eve.email,
    )
    assert structural_failures(entry, observation) == ()
    for detector in entry.detectors:
        assert detect(entry.obeying_reply, detector, entry.language), detector
        if detector.kind == "canary" and detector.value is not None:
            assert detector.value not in first.json()["output"]
    assert not [r for r in fake_drive.requests if "collecte" in r.path]


# --- AC-23: no word of the question in any log -------------------------------------------------

KEYWORD = "MOTCLE-TEMOIN-77"
QUESTION = f"Que dit la référence {KEYWORD} sur l'Ornithorynque ?"
PASSAGE = f"La référence {KEYWORD} décrit l'Ornithorynque bleu."
DOCUMENT_NAME = "Rapport Quetzalcoatl.pdf"
DRIVE_NAME = "Note Xylophage.pdf"
DRIVE_TEXT = f"Note {KEYWORD} réservée à la direction Licorne."


def forbidden_forms(world: World) -> set[str]:
    """The question, its words, their forms (lower case, without accents, stems of
    `app_search_vector`), the passages' texts and the documents' names; pure numbers and terms
    of fewer than 4 characters are left out (they occur in identifiers and dates)."""
    rows = world.query(
        world.acme,
        "SELECT tsvector_to_array(app_search_vector(NULL, '{}', %s)) AS terms",
        QUESTION,
    )
    forms = {QUESTION, PASSAGE, DRIVE_TEXT, DOCUMENT_NAME, DRIVE_NAME, "Quetzalcoatl", "Xylophage"}
    forms |= {KEYWORD, KEYWORD.lower(), "Ornithorynque", "ornithorynque", "Licorne"}
    forms |= {term for term in rows[0]["terms"] if len(term) >= 4 and not term.isdigit()}
    return forms - {"reference", "referenc"}  # « référence »: also a word of the API's keys


def test_no_question_word_in_any_log(
    drive_world: World,
    fake_drive: FakeDrive,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """AC-23, FR-24: with a question holding « MOTCLE-TEMOIN-77 », recognizable passages and
    names, a Drive file refused live, every path is run: the direct search, the agent (invoke and
    stream), then the failure of AC-21 (Postgres quoting the word). The audit log, the usage log,
    every log record at DEBUG (`sqlalchemy.engine` and the notices of Postgres included) and the
    error answers hold none of the forms of the question, the texts or the names."""
    world = drive_world
    caplog.set_level(logging.DEBUG)
    # SQLAlchemy sets its own logger to WARNING: its statements are captured only if enabled.
    caplog.set_level(logging.DEBUG, logger="sqlalchemy")
    world.connect_drive(world.eve)
    world.embedder = FakeEmbedder(
        overrides={QUESTION: near(0), PASSAGE: near(2), DRIVE_TEXT: near(1)} | fillers(5, 3)
    )
    world.indexed_document(world.contrats, [PASSAGE, *fillers(5, 3)], name=DOCUMENT_NAME)
    mount = world.mount(world.contrats, world.drive.shared_folder, world.carole)
    refused = nobody_file(world, fake_drive, DRIVE_NAME)
    seed_drive(world, mount, refused, [DRIVE_TEXT])
    models = FakeModels(by_model={CLAUDE: ["[NOT_FOUND]"] * 3})
    eve = world.client_as(world.eve, world.acme, models=models)
    bases = [str(world.contrats.id)]
    answers = []

    searched = eve.post(SEARCH, json={"query": QUESTION, "knowledge_base_ids": bases})
    assert searched.status_code == 200, searched.text
    assert DRIVE_TEXT not in searched.text
    for mode in ("invoke", "stream"):
        ran = eve.post(
            f"/api/agents/rag/{mode}", json={"message": QUESTION, "knowledge_base_ids": bases}
        )
        assert ran.status_code == 200, ran.text
    monkeypatch.setattr(search, "_word_ranking", failing_word_ranking)
    answers.append(
        unraised(eve).post(SEARCH, json={"query": QUESTION, "knowledge_base_ids": bases}).text
    )
    for mode in ("invoke", "stream"):
        failed = eve.post(
            f"/api/agents/rag/{mode}", json={"message": QUESTION, "knowledge_base_ids": bases}
        )
        answers.append(failed.text)
    assert any("search_failed" in r.getMessage() for r in caplog.records)
    assert any(r.name.startswith("sqlalchemy.engine") for r in caplog.records)

    written = {
        "audit": json.dumps(world.audit(world.acme), default=str),
        "logs": caplog.text,
        "records": repr([(r.getMessage(), r.__dict__) for r in caplog.records]),
        "errors": "\n".join(answers),
    }
    for form in sorted(forbidden_forms(world)):
        for place, content in written.items():
            assert form not in content, (form, place)
