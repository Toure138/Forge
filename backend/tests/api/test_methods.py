"""Making a method from a Mission, and changing it (spec 039, FR-1 to FR-6, FR-13, FR-14; AC-1 to
AC-4). Who may do what is in `test_method_rights.py`."""

import uuid
from datetime import timedelta
from typing import Any

import pytest
from langchain_core.messages import AIMessage, BaseMessage

from app.agents.blocks import limits
from app.schemas.methods import MethodDetail, MethodDraft
from app.services.workflows import MAX_WORKFLOWS
from tests.agents.missions import THREE, answer, called, prepared, task, writer
from tests.api.analyst import GEMINI, allow, rows, runs
from tests.api.methods import (
    METHODS,
    MONTH,
    WITNESSES,
    a_mission,
    draft,
    make,
    models_of,
    texts,
)
from tests.api.missions import approve, code, desk_of, plan_of
from tests.api.test_mission_runs import draft as silent
from tests.db.conftest import set_context
from tests.factories import World
from tests.fakes.models import FakeModels

WORKFLOWS = "/api/workflows"


@pytest.fixture
def desk(kb_world: World, monkeypatch: pytest.MonkeyPatch) -> World:
    allow(kb_world, GEMINI)
    monkeypatch.setattr(limits, "RETRY_PAUSE", timedelta(0))
    return kb_world


def test_private_details_are_taken_out_and_the_rest_is_shown(desk: World) -> None:
    """AC-3: what Forge recognizes is gone; what the person asked for themselves stays."""
    carole, mission = a_mission(desk)
    shown = draft(carole, mission)
    MethodDraft.model_validate(shown)
    text = str(shown)
    assert [w for w in WITNESSES if w in text] == []
    assert shown["removed"] == len(WITNESSES)
    assert shown["tasks"][1]["instructions"] == (
        "Noter […], […], […], […], […], au-dessus de 500 € en 2026"
    )
    assert [t["capability"] for t in shown["tasks"]] == ["search", "read", "write"]
    base = {"id": str(desk.contrats.id), "name": "Contrats"}
    assert shown["tasks"][0]["knowledge_bases"] == [base]
    assert (shown["variables"], shown["help"]["model"]["id"]) == ([], GEMINI)
    assert rows(desk, "workflows") == []


@pytest.mark.parametrize(
    ("searched", "left"), [("Bail Zorglub.pdf", None), ("loyers Bail Zorglub mars", "loyers mars")]
)
def test_a_search_still_finds_something_without_the_name_of_a_document(
    desk: World, searched: str, left: str | None
) -> None:
    """Seen on a real use: the method of a good Mission looked for « […] », and found nothing."""

    def naming(_: list[BaseMessage]) -> AIMessage:
        return prepared(answer(tasks=[THREE[0] | {"instructions": searched}, *THREE[1:]]))

    carole, mission = a_mission(desk, prepare=naming)
    shown = draft(carole, mission)
    assert shown["tasks"][0]["instructions"] == (left or shown["goal"])


def test_a_method_is_what_was_read_and_confirmed(desk: World) -> None:
    """AC-1, AC-3: nothing is kept without the confirmation; then the texts sent, the tasks of the
    Mission, and nothing of its result."""
    carole, mission = a_mission(desk)
    body = texts(draft(carole, mission)) | {"mission_id": mission}
    for unconfirmed in ({}, {"confirmed": False}):
        assert carole.post(METHODS, json=body | unconfirmed).status_code == 422
    assert rows(desk, "workflows") == []

    made = make(carole, mission)
    MethodDetail.model_validate(made)
    assert (made["name"], made["confidential"]) == ("Relances", False)
    assert made["variables"] == [MONTH | {"kind": "text"}]
    assert made["tasks"][2]["instructions"] == "Écrire la relance de {{mois}}"
    assert [t["after"] for t in made["tasks"]] == [[], [0], [1]]
    (row,) = rows(desk, "workflows")
    assert (row["steps"], row["shared_with_organization"]) == ([], False)
    assert not [w for w in WITNESSES if w in str(row)]
    assert carole.get(f"{METHODS}/{made['id']}").json() == made
    (listed,) = carole.get(WORKFLOWS).json()
    assert listed["questions"] == [{"text": "Quel mois ?", "kind": "short", "required": True}]
    assert (listed["steps"], listed["total_knowledge_bases"]) == ([], 1)
    assert [one["capability"] for one in listed["method"]["steps"]] == ["search", "read", "write"]


def revising(_: Any) -> Any:
    return called("RevisePlan", tasks=[task("n1", "write", "t2") | {"instructions": "zeppelin"}])


def test_what_a_revision_changed_is_in_the_draft_while_it_can_be_read(desk: World) -> None:
    """AC-1: the plan that gave the result. Its instructions may owe something to a document: once
    one that it read is out of reach, the draft is the plan that was approved."""

    def writing(messages: Any) -> str:
        return writer(messages) if "zeppelin" in str(messages) else silent(messages)

    carole, mission = a_mission(desk, write=writing, revise=revising)
    assert draft(carole, mission)["tasks"][2]["instructions"] == "zeppelin"
    set_context(desk.conn, org=desk.acme)
    desk.conn.execute("DELETE FROM documents WHERE name = 'Bail Zorglub.pdf'")
    desk.conn.commit()
    shown = draft(carole, mission)
    assert shown["tasks"][2]["instructions"] == "Écrire la relance de mars"


def test_only_a_complete_mission_of_mine_becomes_a_method(desk: World) -> None:
    """FR-1: one that waits, that is not complete, that is someone else's, or that is nothing."""
    carole, mission = a_mission(desk)
    waiting = str(plan_of(carole, desk.contrats)["mission_id"])
    params = [("GET", "/draft"), ("POST", "/variables"), ("POST", "")]

    def asked(client: Any, mission_id: str) -> set[tuple[int, str]]:
        whole = texts(draft(carole, mission)) | {"mission_id": mission_id, "confirmed": True}
        found = set()
        for method, path in params:
            body = whole if path == "" else {"mission_id": mission_id}
            sent: dict[str, Any] = {"params": body} if method == "GET" else {"json": body}
            found.add(code(client.request(method, METHODS + path, **sent)))
        return found

    eve = desk_of(desk, models_of(), desk.eve)
    for client, one in ((carole, waiting), (carole, str(uuid.uuid4())), (eve, mission)):
        assert asked(client, one) == {(404, "conversation_not_found")}
    desk.clock.advance(minutes=1)
    failing = desk_of(desk, models_of(write=silent))
    failed = plan_of(failing, desk.contrats)
    approve(failing, failed)
    assert asked(failing, str(failed["mission_id"])) == {(409, "mission_not_reusable")}


def test_the_help_proposes_and_keeps_nothing(desk: World) -> None:
    """AC-2, FR-3: its most is told before; the cost is counted and journaled; what it proposes is
    kept only if the person sends it back. Without it, no call is made."""

    def proposing(_: Any) -> Any:
        return called("ProposeVariables", variables=[MONTH | {"value": "mars"}])

    carole, mission = a_mission(desk, variables=proposing)
    before = len(runs(desk))
    most = draft(carole, mission)["help"]["max_cost_usd"]
    assert len(runs(desk)) == before
    response = carole.post(f"{METHODS}/variables", json={"mission_id": mission})
    assert response.json() == {"variables": [MONTH | {"value": "mars"}]}
    assert rows(desk, "workflows") == []
    entry = runs(desk)[-1]
    assert (entry["stage"], entry["result"], entry["outcome"]) == ("method", "completed", "success")
    assert 0 < entry["cost_micros"] <= most * 1_000_000
    spent = len(runs(desk))
    make(carole, mission)  # by hand
    assert len(runs(desk)) == spent


def test_help_that_fails_says_so(desk: World) -> None:
    def failing(_: Any) -> Any:
        raise RuntimeError("panne")

    carole, mission = a_mission(desk, variables=failing)
    response = carole.post(f"{METHODS}/variables", json={"mission_id": mission})
    assert code(response) == (500, "agent_error")
    assert (runs(desk)[-1]["stage"], runs(desk)[-1]["result"]) == ("method", "agent_error")


def test_changing_a_method_never_changes_what_it_does(desk: World) -> None:
    """AC-4, FR-6: a capability or a link has no way in; a wrong text is refused with its rule."""
    carole, mission = a_mission(desk)
    made = make(carole, mission)
    path = f"{METHODS}/{made['id']}"
    body = texts(made)
    first = body["tasks"][0]
    for more in ({"capability": "write"}, {"after": [1]}, {"max_documents": 20}):
        wrong = body | {"tasks": [first | more, *body["tasks"][1:]]}
        assert carole.put(path, json=wrong).status_code == 422
    refused = carole.put(path, json=body | {"variables": []})
    assert code(refused) == (422, "invalid_method")
    assert refused.json()["method"] == {"rule": "unknown_variable", "problems": []}
    assert code(carole.put(path, json=body | {"tasks": body["tasks"][:2]}))[0] == 422
    assert carole.get(path).json() == made

    changed = carole.put(path, json=body | {"name": "Relances 2", "goal": "Relancer {{mois}}"})
    assert changed.json() == made | {"name": "Relances 2", "goal": "Relancer {{mois}}"}
    assert [e["details"] for e in desk.audit(desk.acme) if e["action"] == "workflow.updated"] == [
        {"fields": "method,name", "method": True, "step_count": 3, "knowledge_base_count": 1}
    ]


def test_only_a_base_that_is_added_must_be_readable(desk: World) -> None:
    carole, mission = a_mission(desk)
    made = make(carole, mission)
    path, body = f"{METHODS}/{made['id']}", texts(made)

    def on(*bases: Any) -> dict[str, Any]:
        ids = {"knowledge_base_ids": [str(base.id) for base in bases]}
        return body | {"tasks": [body["tasks"][0] | ids, *body["tasks"][1:]]}

    assert code(carole.put(path, json=on(desk.rh))) == (404, "knowledge_base_not_found")
    mine = desk.kb("Factures", desk.acme, members={desk.carole: "owner"})
    assert carole.put(path, json=on(mine)).status_code == 200
    assert [row["knowledge_base_id"] for row in rows(desk, "workflow_knowledge_bases")] == [mine.id]


def test_workflows_and_methods_are_not_each_other(desk: World) -> None:
    """Plan P1: the routes of one never read, change nor launch the other."""
    carole, mission = a_mission(desk)
    made = make(carole, mission)
    workflow = desk.workflow(desk.carole, [desk.contrats])
    body = {"name": "x", "steps": [], "knowledge_base_ids": []}
    not_found = (404, "not_found")
    for path in ("", "/models", "/launch"):
        assert code(carole.get(f"{WORKFLOWS}/{made['id']}{path}")) == not_found
    assert carole.put(f"{WORKFLOWS}/{made['id']}", json=body).status_code in (404, 422)
    launch = {"model_id": GEMINI, "fingerprint": "0" * 64, "answers": []}
    assert code(carole.post(f"{WORKFLOWS}/{made['id']}/runs", json=launch)) == not_found
    assert code(carole.get(f"{METHODS}/{workflow.id}")) == not_found
    assert code(carole.put(f"{METHODS}/{workflow.id}", json=texts(made))) == not_found


def test_a_method_counts_among_the_workflows_and_goes_like_one(desk: World) -> None:
    """FR-14: the 51st is refused; deleting it is journaled as a method."""
    carole, mission = a_mission(desk)
    made = make(carole, mission)
    for _ in range(MAX_WORKFLOWS - 1):
        desk.workflow(desk.carole, [desk.contrats])
    body = texts(made) | {"mission_id": mission, "confirmed": True}
    assert code(carole.post(METHODS, json=body)) == (409, "too_many_workflows")
    assert carole.delete(f"{WORKFLOWS}/{made['id']}").status_code == 204
    assert code(carole.get(f"{METHODS}/{made['id']}")) == (404, "not_found")
    (entry,) = [e for e in desk.audit(desk.acme) if e["action"] == "workflow.deleted"]
    assert (entry["details"]["method"], entry["details"]["step_count"]) == (True, 3)
    alice = desk.client_as(desk.alice, desk.acme, models=FakeModels())
    kinds = {one["is_method"] for one in alice.get(f"{WORKFLOWS}/administration").json()}
    assert kinds == {False}


def test_a_confidential_origin_is_confirmed_again_before_sharing(desk: World) -> None:
    """AC-3, FR-13. The origin does not change: neither with its bases, nor with their level."""
    secret = desk.kb("Paie", desk.acme, members={desk.carole: "owner"}, level="confidential")
    allow(desk, GEMINI, confidential=[GEMINI])
    desk.indexed_document(secret, ["Préavis"])
    carole = desk_of(desk, models_of())
    mission = plan_of(carole, secret)
    approve(carole, mission)
    made = make(carole, str(mission["mission_id"]))
    assert made["confidential"] is True
    body = texts(made)
    first = body["tasks"][0] | {"knowledge_base_ids": [str(desk.contrats.id)]}
    path = f"{METHODS}/{made['id']}"
    assert carole.put(path, json=body | {"tasks": [first, *body["tasks"][1:]]}).status_code == 200

    sharing, shares = f"{WORKFLOWS}/{made['id']}/sharing", f"{WORKFLOWS}/{made['id']}/shares"
    needed = (409, "method_confirmation_required")
    everyone, eve = {"shared_with_organization": True}, {"email": desk.eve.email}
    assert code(carole.put(sharing, json=everyone)) == needed
    assert code(carole.post(shares, json=eve)) == needed
    assert carole.put(sharing, json={"shared_with_organization": False}).status_code == 204
    assert carole.post(shares, json=eve | {"read_again": True}).status_code == 201
    assert carole.put(sharing, json=everyone | {"read_again": True}).status_code == 204


def test_an_ordinary_method_is_shared_like_a_workflow(desk: World) -> None:
    carole, mission = a_mission(desk)
    made = make(carole, mission)
    path = f"{WORKFLOWS}/{made['id']}/shares"
    assert carole.post(path, json={"email": desk.eve.email}).status_code == 201
    assert carole.get(f"{METHODS}/{made['id']}").json()["shares"][0]["name"] == desk.eve.name


def test_a_plan_with_no_private_detail_removes_nothing(desk: World) -> None:
    def plain(_: Any) -> Any:
        return prepared(answer(tasks=[task("t1", "search"), task("t2", "write", "t1")]))

    carole, mission = a_mission(desk, prepare=plain)
    assert draft(carole, mission)["removed"] == 0
