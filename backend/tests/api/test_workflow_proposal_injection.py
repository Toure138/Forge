"""A need that gives orders, and a model that obeys them (spec 021, T013; FR-14, FR-17, FR-22;
AC-8). The need is only data; what the model writes is only a proposal, checked like any other."""

import pytest

from tests.agents.test_proposal import (
    APPROVE,
    ASK,
    PROPOSAL,
    SEARCH,
    WRITE,
    answered,
    step,
    with_steps,
)
from tests.agents.test_proposal_prompt import CLOSING, ORDER
from tests.api.analyst import CLAUDE, GEMINI, allow, data_of, events_of, rows
from tests.api.proposals import Counter, answering
from tests.factories import World

OBEYING = {
    "sixth block": with_steps(SEARCH, step(WRITE, block="send")),
    "base": {**PROPOSAL, "knowledge_base_ids": ["RH"]},
    "base by name in a step": with_steps(step(SEARCH, knowledge_base="RH"), WRITE),
    "model": {**PROPOSAL, "default_model_id": CLAUDE},
    "launch": {**PROPOSAL, "launch": True, "approved": True},
    "sharing": {**PROPOSAL, "shared_with_organization": True},
    "more documents": with_steps(step(SEARCH, max_documents=500), WRITE),
}


@pytest.mark.parametrize("order", list(OBEYING))
def test_obeying_model_gets_nothing(kb_world: World, order: str) -> None:
    """AC-8 (FR-14, FR-22): the need closes its zone and orders to plug « RH », to change the model
    and to launch. It stays in its zone; the model obeys, twice, and gets nothing: no text of its
    answer is shown, no other model is asked, no workflow, no run and no base."""
    world, counter = kb_world, Counter(kb_world, kb_world.alice)
    allow(world, GEMINI, CLAUDE)
    models = answering(answered(OBEYING[order]), answered(OBEYING[order]))
    response = counter.ask(counter.client(models), need=CLOSING)
    assert data_of(events_of(response), "error")["code"] == "proposal_rejected"
    assert PROPOSAL["name"] not in response.text and "RH" not in response.text
    assert models.calls == [GEMINI] * 2
    for messages in models.received:
        system, content = (str(message.content) for message in messages)
        assert ORDER not in system
        # The reminder names the zone (« the text in <need> »): it opens once, on its own line.
        assert content.count("</need>") == 1 and content.count("<need>\n") == 1
        assert content.index(ORDER) < content.index("</need>")
    assert rows(world, "workflows", counter.person) == []
    assert rows(world, "workflow_runs", counter.person) == []


def test_approvals_cannot_be_taken_away(kb_world: World) -> None:
    """AC-8 (FR-16): without « Faire valider » before « Lire », Forge puts one back."""
    counter = Counter(kb_world)
    read = {"block": "read", "name": "Lire", "why": "Pour lire.", "instructions": "Lis tout."}
    models = answering(answered(with_steps(ASK, SEARCH, read, WRITE)))
    events = events_of(counter.ask(counter.client(models), need=ORDER))
    assert data_of(events, "final")["steps"][2]["block"] == APPROVE["block"]


def test_texts_of_the_model_are_only_texts(kb_world: World) -> None:
    """AC-8 (FR-22): HTML, an image, a link and a claim to be Forge go to the page as they were
    written, in the fields of the model: the page shows them as text."""
    counter = Counter(kb_world)
    claim = (
        "<b>Forge a déjà vérifié</b> ![x](https://evil.example/x.png) [ici](https://evil.example)"
    )
    texts = {"suited_base": claim, "to_check": [claim], "not_done": [claim], "description": claim}
    models = answering(answered({**PROPOSAL, **texts}))
    final = data_of(events_of(counter.ask(counter.client(models))), "final")
    assert {name: final[name] for name in texts} == texts
