"""Memory of the RAG conversations (spec 004, phase 9; plan « Conversations et mémoire »; FR-61,
FR-62, AC-44, AC-62).

The memory of a RAG conversation is `conversation_messages`: per exchange, the question (`user`)
and the displayed, verified answer (`assistant`) with its outcome, its citations as references
only (`{n, chunk_id, document_id, knowledge_base_id, address}`) and its partial access. It never
holds a passage text nor a document name: they are read again, with the rights of the moment, when
a citation is opened (T051). The tests read the table raw (every column of every row as JSON).

Fixture `kb_world`: « Contrats » (Acme, standard: Carole owner, Eve reader), « RH » (Acme,
confidential: Alice owner), « Ventes » (Globex: Gina owner).
"""

from typing import Any

from app.agents.rag.prompts import UNANSWERED_ANSWER
from tests.api.test_rag_agent import CLAUDE, QUESTION, messages_of, rag_run
from tests.factories import Block, World
from tests.fakes.models import FakeModels

SECRET_TEXTS = ("Clause Quetzalcoatl de résiliation anticipée", "Pénalité Quetzalcoatl de retard")
SECRET_NAME = "Contrat-Tlaloc.pdf"
HEADING = "Article 12 Sortie"


def reference(citation: dict[str, Any]) -> dict[str, Any]:
    """What the memory keeps of a citation of the API: everything but its text and its name."""
    return {key: value for key, value in citation.items() if key not in ("text", "document_name")}


def test_rag_memory_has_no_passage_text(kb_world: World) -> None:
    """FR-62 (AC-62, AC-44, memory side): after a RAG answer citing two passages, the stored
    memory holds the question, the displayed answer, its outcome and the references of its two
    citations (the same as the API's, minus the text and the document name), and, read raw, no
    passage text and no document name anywhere; the same for an answer without citation."""
    world = kb_world
    document = world.indexed_document(
        world.contrats,
        [Block(text, heading_path=(HEADING,), page=3) for text in SECRET_TEXTS],
        name=SECRET_NAME,
    )
    first, second = document.chunks
    draft = f"Résiliation anticipée [{second.hex[:8]}] et retard [{first.hex[:8]}]."
    models = FakeModels(by_model={CLAUDE: [draft, "Sans aucune source."]})
    eve = world.client_as(world.eve, world.acme, models=models)

    response = rag_run(eve, [world.contrats])
    unsourced = rag_run(eve, [world.contrats], "Et la durée ?")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["output"] == "Résiliation anticipée [1] et retard [2]."
    question, answer = messages_of(world, world.eve, body["thread_id"])
    assert {key: question[key] for key in ("seq", "role", "content", "outcome", "citations")} == {
        "seq": 0,
        "role": "user",
        "content": QUESTION,
        "outcome": None,
        "citations": [],
    }
    assert question["partial_access"] is None
    assert {key: answer[key] for key in ("seq", "role", "content", "outcome")} == {
        "seq": 1,
        "role": "assistant",
        "content": body["output"],
        "outcome": "answered",
    }
    assert answer["citations"] == [reference(c) for c in body["rag"]["citations"]]
    assert [c["chunk_id"] for c in answer["citations"]] == [str(second), str(first)]
    assert answer["citations"][0]["address"]["heading_path"] == [HEADING]
    assert answer["partial_access"] is None
    assert str(answer["id"]) == body["rag"]["message_id"]
    for row in (question, answer):
        assert (row["organization_id"], row["user_id"]) == (world.acme, world.eve.id)

    assert unsourced.status_code == 200, unsourced.text
    rows = messages_of(world, world.eve, body["thread_id"]) + messages_of(
        world, world.eve, unsourced.json()["thread_id"]
    )
    assert [row["outcome"] for row in rows] == [None, "answered", None, "no_source"]
    assert rows[3]["content"] == "" and rows[3]["citations"] == []
    raw = "\n".join(row["raw"] for row in rows)
    for secret in (*SECRET_TEXTS, "Quetzalcoatl", SECRET_NAME, "Tlaloc"):
        assert secret not in raw


def test_second_message_gets_history_and_fresh_passages_only(kb_world: World) -> None:
    """AC-62 (FR-62): a RAG conversation of two messages; when the second is handled, the fake
    model receives the first question and its answer (without its citation marker), and only the
    passages of the second search (`RAG_TOP_K` = 1: the first passage is no longer given); the
    stored memory holds no passage text."""
    world = kb_world
    first_text, second_text = (
        "Le préavis Quetzalcoatl est de trois mois.",
        "La durée Tlaloc est de deux ans.",
    )
    document = world.indexed_document(world.contrats, [first_text, second_text])
    first, second = document.chunks
    models = FakeModels(
        by_model={CLAUDE: [f"Trois mois [{first.hex[:8]}].", f"Deux ans [{second.hex[:8]}]."]}
    )
    eve = world.client_as(world.eve, world.acme, models=models, settings={"rag_top_k": 1})

    one = rag_run(eve, [world.contrats], "Quel est le préavis Quetzalcoatl ?")
    two = rag_run(eve, None, "Quelle est la durée Tlaloc ?", thread_id=one.json()["thread_id"])

    assert one.status_code == 200 and two.status_code == 200, two.text
    assert two.json()["output"] == "Deux ans [1]."
    assert [c["chunk_id"] for c in two.json()["rag"]["citations"]] == [str(second)]
    given = models.received[1]
    assert [message.type for message in given] == ["system", "human", "ai", "human"]
    assert (given[1].content, given[2].content) == (
        "Quel est le préavis Quetzalcoatl ?",
        "Trois mois.",
    )
    assert second_text in str(given[3].content)
    assert first_text not in "\n".join(str(message.content) for message in given)
    rows = messages_of(world, world.eve, one.json()["thread_id"])
    assert [(row["seq"], row["role"]) for row in rows] == [
        (0, "user"),
        (1, "assistant"),
        (2, "user"),
        (3, "assistant"),
    ]
    raw = "\n".join(row["raw"] for row in rows)
    assert first_text not in raw and second_text not in raw and "Contrat" not in raw


def test_history_keeps_the_last_turns_with_a_fixed_text_for_unanswered(kb_world: World) -> None:
    """Plan « Conversations et mémoire »: the model receives the last `RAG_HISTORY_TURNS` turns
    only (here 2 of 3), oldest first; an answer without a verifiable source (`no_source`) is sent
    back as a fixed text, never as an empty answer."""
    world = kb_world
    document = world.indexed_document(world.contrats, ["Le préavis est de trois mois."])
    cite = f"[{document.chunks[0].hex[:8]}]"
    models = FakeModels(
        by_model={CLAUDE: [f"Un {cite}.", "Deux sans source.", f"Trois {cite}.", f"Quatre {cite}."]}
    )
    eve = world.client_as(world.eve, world.acme, models=models, settings={"rag_history_turns": 2})

    thread_id = rag_run(eve, [world.contrats], "Question 1 ?").json()["thread_id"]
    for n in (2, 3, 4):
        response = rag_run(eve, None, f"Question {n} ?", thread_id=thread_id)
        assert response.status_code == 200, response.text

    history = [(m.type, m.content) for m in models.received[3][1:-1]]
    assert history == [
        ("human", "Question 2 ?"),
        ("ai", UNANSWERED_ANSWER),
        ("human", "Question 3 ?"),
        ("ai", "Trois."),
    ]
    assert messages_of(world, world.eve, thread_id)[3]["content"] == ""
