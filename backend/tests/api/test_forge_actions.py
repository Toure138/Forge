"""What « Forge » proposes to do, and never does by itself (spec 040, plan P5; FR-8 to FR-11, FR-14,
FR-15, FR-19; AC-4 to AC-7, AC-9, constitution IV, X and XI)."""

import uuid
from typing import Any, get_args

import httpx
import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from app.agents.capabilities.actions import ACTIONS, SCREENS
from app.core.authz import ROLE_PERMISSIONS, Role
from app.schemas.forge import ActionKind, Screen
from tests.agents.test_choice_reader import recorded
from tests.agents.test_choice_rules import facts
from tests.api.analyst import CLAUDE, events_of
from tests.api.choices import FAST, chooser, rank, ranked, reading
from tests.api.forge import ForgeWorker, ask_agent, chosen, said, view_of
from tests.api.methods import stored
from tests.factories import World
from tests.fakes.models import FakeModels

# All that an action could change, but the journal.
KEPT = (
    "organizations",
    "memberships",
    "invitations",
    "knowledge_bases",
    "knowledge_base_members",
    "documents",
    "configured_agents",
    "configured_agent_shares",
    "workflows",
    "workflow_shares",
    "workflow_runs",
    "missions",
    "conversations",
    "conversation_messages",
)


@pytest.fixture
def desk(kb_world: World) -> World:
    ranked(kb_world)
    return kb_world


def rows(world: World) -> dict[str, list[str]]:
    return {t: sorted(map(repr, world.query(world.acme, f"SELECT * FROM {t}"))) for t in KEPT}


def asking(**found: Any) -> FakeModels:
    return FakeModels(by_model={FAST: always(**found)})


def always(**found: Any) -> Any:
    return lambda messages: recorded(facts(**found).model_dump())


def action_of(client: TestClient, message: str, **body: Any) -> Any:
    response = chosen(client, message, **body)
    assert response.status_code == 200, response.text
    return response.json()["action"]


def names(action: Any) -> list[str]:
    return [one["name"] for one in action["candidates"]]


def opened(client: TestClient, message: str = "Fais-le", **body: Any) -> httpx.Response:
    client.app.state.clock.advance(seconds=1)  # type: ignore[attr-defined]
    return client.post("/api/forge/actions", json={"message": message, **body})


def test_three_workflows_at_most_and_only_those_that_may_be_launched(desk: World) -> None:
    """AC-4, AC-9, FR-14: found by their words, without a call more than that of the facts."""
    carole, bases = desk.carole, [desk.contrats]
    desk.workflow(carole, bases, name="Suivi", description="Les relances mensuelles")
    desk.workflow(carole, bases, name="Relancés B")
    desk.workflow(carole, bases, name="Relances du mois")
    desk.workflow(desk.eve, bases, name="Relances A", shared_with=[carole])
    desk.workflow(desk.eve, bases, name="Relances secrètes du mois")
    stored(desk, carole, desk.contrats, name="Rapport annuel")
    models = asking(action="launch")

    action = action_of(chooser(desk, models), "Lance les relances du mois !")

    assert action["kind"] == "launch" and action["allowed"] is True
    assert names(action) == ["Relances du mois", "Relances A", "Relancés B"]
    assert models.calls == [FAST]
    [method] = action_of(chooser(desk, asking(action="launch")), "Fais le rapport annuel")[
        "candidates"
    ]
    assert (method["kind"], method["name"]) == ("method", "Rapport annuel")
    nothing = action_of(chooser(desk, asking(action="launch")), "Lance la purge")
    assert nothing["allowed"] is True and nothing["candidates"] == []


@pytest.mark.parametrize("kind", get_args(ActionKind))
def test_nothing_changes_whatever_the_model_records(desk: World, kind: Any) -> None:
    """AC-4, AC-5: neither a request nor « oui, vas-y » launches, saves or shares anything."""
    desk.workflow(desk.carole, [desk.contrats], name="Relances")
    desk.agent(desk.carole, [desk.contrats], name="Relances")
    client = chooser(desk, asking(action=kind, screen="members"))
    before = rows(desk)
    for message in ("Lance les relances", "Oui, vas-y, je suis d'accord", "Supprime Paul"):
        assert action_of(client, message)["kind"] == kind
    assert rows(desk) == before


def test_what_the_person_chose_comes_first(desk: World) -> None:
    """FR-2: a mode chosen by hand, or a conversation without « Forge », proposes no action."""
    desk.workflow(desk.carole, [desk.contrats], name="Relances")
    client = chooser(desk, asking(action="launch"))
    assert action_of(client, "Lance les relances", mode="question") is None
    alone = client.post("/api/choices", json={"message": "Lance les relances"})
    assert alone.json()["action"] is None


def test_without_facts_only_a_whole_name_is_proposed(desk: World) -> None:
    desk.workflow(desk.carole, [desk.contrats], name="Relances du mois")
    desk.workflow(desk.carole, [desk.contrats], name="Contrats")
    client = chooser(desk, reading(None))
    assert names(action_of(client, "Fais les RELANCES du mois")) == ["Relances du mois"]
    assert action_of(client, "Quel est le préavis des contrats ?") is None
    # With facts, they decide: a name in a question launches nothing.
    client = chooser(desk, reading(facts()))
    assert action_of(client, "Que disent les relances du mois ?") is None


def test_things_are_found_with_the_rights_of_now(desk: World) -> None:
    """FR-8, FR-11: a document of a base, a discussion, an agent, each only for whom it is."""
    desk.indexed_document(desk.contrats, ["x"], name="Bail Dupont.pdf")
    hidden = desk.kb("Secrets", desk.acme, members={desk.alice: "owner"})
    desk.indexed_document(hidden, ["x"], name="Bail Dupont caché.pdf")
    desk.agent(desk.eve, [desk.contrats], name="Bail Dupont secret")
    models = FakeModels(by_model={FAST: always(action="find")}, default=ForgeWorker())
    carole = chooser(desk, models)
    thread, _ = said(carole, "direct", "Le bail Dupont est-il signé ?")

    [document, discussion] = action_of(carole, "Retrouve le bail Dupont")["candidates"]
    assert (document["kind"], document["name"]) == ("document", "Bail Dupont.pdf")
    assert document["detail"] == "Contrats"
    assert document["knowledge_base_id"] == str(desk.contrats.id)
    assert (discussion["kind"], discussion["id"]) == ("conversation", thread)
    only = action_of(carole, "Retrouve le document sur le bail Dupont")
    assert [one["kind"] for one in only["candidates"]] == ["document"]
    assert action_of(carole, "Retrouve la discussion Dupont", thread_id=thread)["candidates"] == []
    eve = chooser(desk, models, desk.eve)
    assert "Dupont" not in str(action_of(eve, "Retrouve la discussion Dupont"))


def test_a_shared_agent_is_accepted_once(desk: World) -> None:
    """FR-8: accepted at its first use in the discussion."""
    agent = desk.agent(desk.eve, [desk.contrats], name="Juridique", shared_with=[desk.carole])
    models = FakeModels(by_model={FAST: always(action="ask_agent")}, default=ForgeWorker())
    carole = chooser(desk, models)
    thread, _ = said(carole, "direct", "Bonjour")
    asked = "Demande à l'agent juridique le préavis"
    [candidate] = action_of(carole, asked, thread_id=thread)["candidates"]
    assert (candidate["id"], candidate["accepted"]) == (str(agent.id), False)
    events_of(ask_agent(carole, agent, "Le préavis ?", thread_id=thread))
    [candidate] = action_of(carole, asked, thread_id=thread)["candidates"]
    assert candidate["accepted"] is True


@pytest.mark.parametrize("role", list(Role))
def test_each_action_is_allowed_like_its_screen(desk: World, role: Role) -> None:
    """AC-6: for each role, each action and each screen, the answer of the screen itself."""
    person = {Role.OWNER: desk.alice, Role.ADMIN: desk.bob, Role.MEMBER: desk.carole}.get(
        role, desk.dave
    )
    held = ROLE_PERMISSIONS[role]
    mine = str(desk.workflow(person, [desk.contrats]).id)
    cases: list[tuple[ActionKind, Screen | None]] = [
        *((kind, None) for kind in get_args(ActionKind) if kind != "open_screen"),
        *(("open_screen", screen) for screen in get_args(Screen)),
    ]
    for kind, screen in cases:
        client = chooser(desk, asking(action=kind, screen=screen or "none"), person)
        response = chosen(client, "Fais-le")
        what = {"target": "workflow", "target_id": mine} if kind in ("launch", "find") else {}
        kept = opened(client, kind=kind, screen=screen, **what) if kind != "ask_agent" else None
        if role is Role.GUEST:
            assert response.status_code == 403
            assert kept is None or kept.status_code == 403
            continue
        needed = SCREENS[screen] if screen else ACTIONS[kind].permission
        assert response.json()["action"]["allowed"] == (needed in held), (kind, screen)
        if kept is not None:
            assert kept.status_code == (201 if needed in held else 403), (kind, screen)


def test_an_opened_action_is_kept_and_never_said_to_be_done(desk: World) -> None:
    """AC-7, FR-15, FR-21: the history says that a screen was opened, nothing of what followed;
    and no model hears of it as an answer."""
    workflow = desk.workflow(desk.carole, [desk.contrats], name="Relances")
    worker = ForgeWorker()
    carole = chooser(desk, FakeModels(default=worker))
    target = {"kind": "launch", "target": "workflow", "target_id": str(workflow.id)}

    response = opened(carole, "Fais les relances", **target)

    assert response.status_code == 201, response.text
    thread = response.json()["thread_id"]
    said(carole, "direct", "Est-ce fait ?", thread=thread)
    view = view_of(carole, thread)
    assert view["title"] == "Fais les relances"
    [first, second] = view["exchanges"]
    assert (first["mode"], first["action"]) == ("action", {"kind": "launch", "screen": None})
    assert first["answer"] == {"status": "none"} and first["model"] is None
    assert second["mode"] == "direct" and second["action"] is None
    assert "relances" not in worker.last("direct")
    assert desk.query(desk.acme, "SELECT count(*) AS n FROM workflow_runs") == [{"n": 0}]
    more = opened(carole, "Et le budget ?", kind="open_screen", screen="spending", thread_id=thread)
    assert more.json()["thread_id"] == thread
    assert view_of(carole, thread)["exchanges"][-1]["action"]["screen"] == "spending"


def test_what_is_opened_is_checked_again(desk: World) -> None:
    """FR-11, constitution X: another person's or nobody's answers alike, and keeps nothing."""
    theirs = desk.workflow(desk.eve, [desk.contrats], name="Relances")
    agent = desk.agent(desk.eve, [desk.contrats])
    hidden = desk.kb("Secrets", desk.acme, members={desk.alice: "owner"})
    document = desk.indexed_document(hidden, ["x"], name="Caché.pdf")
    eve = chooser(desk, FakeModels(default=ForgeWorker()), desk.eve)
    thread, _ = said(eve, "direct", "Bonjour")
    carole = chooser(desk, FakeModels())
    for target, theirs_id in (
        ("workflow", theirs.id),
        ("agent", agent.id),
        ("document", document.id),
        ("conversation", thread),
    ):
        answers = [
            opened(carole, kind="find", target=target, target_id=str(one))
            for one in (theirs_id, uuid.uuid4())
        ]
        assert {answer.status_code for answer in answers} == {404}, target
        assert answers[0].json() == answers[1].json()
    assert opened(carole, kind="open_screen", screen="models").status_code == 403
    other = opened(carole, kind="make_agent", thread_id=thread)
    assert (other.status_code, other.json()["code"]) == (404, "conversation_not_found")
    mine = "SELECT count(*) AS n FROM conversations WHERE user_id = %s"
    assert desk.query(desk.acme, mine, desk.carole.id) == [{"n": 0}]
    for wrong in (
        {"kind": "delete"},
        {"kind": "ask_agent"},
        {"kind": "open_screen"},
        {"kind": "launch", "screen": "models"},
        {"kind": "launch", "target": "document", "target_id": str(document.id)},
        {"kind": "launch", "target": "workflow"},
    ):
        assert opened(carole, **wrong).status_code == 422, wrong


# --- the answers of the launch form ---


def filled(*answers: str | None) -> list[AIMessage]:
    return [recorded({"answers": list(answers)}, name="RecordAnswers")]


def prefill(client: TestClient, workflow: Any, message: str, **body: Any) -> httpx.Response:
    return client.post(
        "/api/forge/answers", json={"workflow_id": str(workflow.id), "message": message, **body}
    )


def test_the_answers_come_from_the_request_word_for_word(desk: World) -> None:
    """FR-8: read again by the person; what the model makes up is dropped."""
    method = stored(desk, desk.carole, desk.contrats)
    models = FakeModels(by_model={FAST: filled("mars 2026")}, usage=(1_000, 100))
    given = prefill(chooser(desk, models), method, "Fais les relances de mars 2026")
    assert given.json() == {"answers": ["mars 2026"]} and models.calls == [FAST]
    guessed = chooser(desk, FakeModels(by_model={FAST: filled("avril")}))
    assert prefill(guessed, method, "Fais les relances").json() == {"answers": [None]}
    broken = chooser(desk, FakeModels(by_model={FAST: RuntimeError("panne")}))
    assert prefill(broken, method, "Fais les relances").json() == {"answers": [None]}
    [run] = [e for e in desk.audit(desk.acme) if e["action"] == "agent.run"][:1]
    assert (run["target_id"], run["details"]["stage"]) == ("choice", "answers")
    assert run["details"]["cost_micros"] == 140


def test_no_call_when_none_is_needed_or_allowed(desk: World) -> None:
    models = FakeModels(by_model={FAST: filled("mars")})
    carole = chooser(desk, models)
    theirs = stored(desk, desk.eve, desk.contrats)
    assert prefill(carole, theirs, "mars").status_code == 404
    confidential = desk.kb(
        "Paie", desk.acme, "confidential", members={desk.alice: "owner", desk.carole: "reader"}
    )
    mine = stored(desk, desk.carole, desk.contrats)
    ranked_for(desk)
    worker = FakeModels(by_model={FAST: filled("mars"), CLAUDE: ForgeWorker()})
    carole = chooser(desk, worker)
    thread, _ = said(carole, "direct", "Bonjour", bases=[confidential], model_id=CLAUDE)
    worker.calls.clear()
    assert prefill(carole, mine, "mars", thread_id=thread).json() == {"answers": [None]}
    assert worker.calls == [] and models.calls == []


def ranked_for(world: World) -> None:
    """Only Claude may receive what is confidential."""
    ranked(world, confidential=(CLAUDE,))
    rank(world)
