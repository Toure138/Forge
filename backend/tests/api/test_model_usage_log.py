"""Usage log of the models (spec 003, FR-29, AC-32, AC-33): one `agent.run` entry of the active
organization's audit log per run (completed, provider error, agent error, interrupted) and per
refusal; written AFTER the run, in a short transaction of its own (no connection held while the
model answers). Never any content: neither the message, nor the answer, nor a provider's text.
"""

import asyncio
import json
import threading
from datetime import timedelta
from typing import Any

import pytest
from langchain_core.exceptions import ModelConnectionError
from langchain_core.messages import AIMessage

from app.auth.sessions import SESSION_COOKIE
from app.services import audit
from tests.api.test_conversations import sse_events
from tests.api.test_model_choice import CLAUDE_REF, INJECTION, answer, run
from tests.api.test_model_rules import CLAUDE, GEMINI, OPENAI, set_rules
from tests.conftest import TEST_BASE_URL, create_test_app
from tests.factories import CSRF_HEADER, ORG_HEADER, World
from tests.fakes.models import FakeEntryModel, FakeModels

SECRET_MESSAGE = "Code de la porte : 7319"
SECRET_ANSWER = "Le code 7319 est noté."
PROVIDER_TEXT = "gemini backend eu-3 refused the connection"


def usage(world: World, org: Any) -> list[dict[str, Any]]:
    return [entry for entry in world.audit(org) if entry["action"] == "agent.run"]


def test_usage_entries_for_success_error_and_refusal(world: World) -> None:
    """AC-32 (FR-29): a completed run, a run that fails at the provider, and a refusal for a model
    that is not allowed: three entries with the user, the agent, the model, the provider, the
    clock's date and the result; none holds Carole's messages or the answers; none in Globex."""
    set_rules(world, world.acme, [CLAUDE, GEMINI], CLAUDE)
    models = FakeModels(
        by_model={CLAUDE: [SECRET_ANSWER], GEMINI: ModelConnectionError(PROVIDER_TEXT)}
    )
    carole = world.client_as(world.carole, world.acme, models=models)

    assert run(carole, SECRET_MESSAGE).status_code == 200
    started = world.now
    world.clock.advance(seconds=5)
    failed = run(carole, SECRET_MESSAGE + " (bis)", mode="stream", model_id=GEMINI)
    assert [name for name, _ in sse_events(failed.text)] == ["metadata", "error", "done"]
    world.clock.advance(seconds=5)
    assert run(carole, SECRET_MESSAGE, model_id=OPENAI).status_code == 403

    entries = usage(world, world.acme)
    # Spec 013: a call that says nothing of its tokens, or fails at the network, keeps the whole
    # of what it set aside (`test_every_agent_logs_its_cost`); a refusal costs nothing.
    completed, broken = (entry["details"].pop("cost_micros") for entry in entries[:2])
    assert min(completed, broken) > 0
    assert completed + broken == world.spending(world.acme)[world.carole.id]
    assert [(e["outcome"], e["details"]) for e in entries] == [
        (
            "success",
            {
                "model_id": CLAUDE,
                "provider": "anthropic",
                "mode": "invoke",
                "result": "completed",
                "model_calls": 1,
            },
        ),
        (
            "error",
            {
                "model_id": GEMINI,
                "provider": "google_genai",
                "mode": "stream",
                "result": "provider_error",
                "category": "connection",
                "model_calls": 0,
            },
        ),
        (
            "denied",
            {
                "model_id": OPENAI,
                "provider": "openai",
                "mode": "invoke",
                "result": "refused",
                "reason": "model_not_allowed",
            },
        ),
    ]
    assert [e["occurred_at"] for e in entries] == [  # the application's clock
        started,
        started + timedelta(seconds=5),
        started + timedelta(seconds=10),
    ]
    for entry in entries:
        assert entry["actor_user_id"] == world.carole.id
        assert (entry["target_type"], entry["target_id"]) == ("agent", "assistant")
        text = json.dumps(entry, default=str)
        for forbidden in ("7319", "porte", "noté", PROVIDER_TEXT, "eu-3"):
            assert forbidden not in text
    assert usage(world, world.globex) == []


def test_usage_entries_visible_to_admin_not_member(world: World) -> None:
    """AC-33 (FR-29, decision Q3): Bob (Admin) reads the usage entries in Acme's audit log; Carole
    (Member) cannot read the log."""
    models = FakeModels(by_model={CLAUDE: ["Bonjour"]})
    carole = world.client_as(world.carole, world.acme, models=models)
    assert run(carole).status_code == 200

    as_bob = world.client_as(world.bob, world.acme).get("/api/organization/audit")
    as_carole = carole.get("/api/organization/audit")

    assert as_bob.status_code == 200
    [item] = [i for i in as_bob.json()["items"] if i["action"] == "agent.run"]
    assert item["actor"]["user_id"] == str(world.carole.id)
    assert (item["target_type"], item["target_id"], item["outcome"]) == (
        "agent",
        "assistant",
        "success",
    )
    assert item["details"]["model_id"] == CLAUDE
    assert as_carole.status_code == 403


def test_usage_log_names_conversation_model_despite_injection(world: World) -> None:
    """AC-24 (usage log): a message asking for another model, an answer asking for it too; each
    run of the conversation is journaled with Claude."""
    set_rules(world, world.acme, [CLAUDE, OPENAI], CLAUDE)
    models = FakeModels(by_model={CLAUDE: ["Je passe à openai:gpt-test.", "Encore Claude"]})
    carole = world.client_as(world.carole, world.acme, models=models)

    thread_id, model, _ = answer(run(carole, INJECTION), "invoke")
    answer(run(carole, "Et maintenant ?", mode="stream", thread_id=thread_id), "stream")

    assert model == CLAUDE_REF
    entries = usage(world, world.acme)
    assert [(e["details"]["model_id"], e["details"]["mode"]) for e in entries] == [
        (CLAUDE, "invoke"),
        (CLAUDE, "stream"),
    ]
    assert models.calls == [CLAUDE, CLAUDE]


# --- a client that disconnects in the middle of a stream ---

WAIT_SECONDS = 15


class HangingModel(FakeEntryModel):
    """A fake model that signals `entered`, then waits until `release` is set (bounded)."""

    entered: threading.Event
    release: threading.Event

    def _generate(self, *args: Any, **kwargs: Any) -> Any:
        self.entered.set()
        self.release.wait(timeout=WAIT_SECONDS)
        return super()._generate(*args, **kwargs)


async def test_interrupted_stream_is_logged(world: World) -> None:
    """R3, FR-29: the browser goes away while the model answers (an ASGI `http.disconnect`, as
    uvicorn sends it): the stream is cancelled, and the run is still journaled, `interrupted`,
    by a write protected from the cancellation."""
    model = HangingModel(
        model_id=CLAUDE,
        messages=iter([AIMessage(content="Trop tard")]),
        entered=threading.Event(),
        release=threading.Event(),
    )
    app = create_test_app(world.clock, world.fake_google, models=lambda _entry: model)
    body = json.dumps({"message": SECRET_MESSAGE}).encode()
    person = world.carole
    headers = [
        (b"host", b"testserver"),
        (b"content-type", b"application/json"),
        (b"content-length", str(len(body)).encode()),
        (b"cookie", f"{SESSION_COOKIE}={person.session_token}".encode()),
        (CSRF_HEADER.lower().encode(), person.csrf_token.encode()),
        (ORG_HEADER.lower().encode(), str(world.acme).encode()),
    ]
    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.4"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "https",
        "path": "/api/agents/assistant/stream",
        "raw_path": b"/api/agents/assistant/stream",
        "root_path": "",
        "query_string": b"",
        "headers": headers,
        "client": ("127.0.0.1", 50000),
        "server": (TEST_BASE_URL.removeprefix("https://"), 443),
        "state": {},
    }
    loop = asyncio.get_running_loop()
    disconnected = asyncio.Event()
    request_sent = False
    sent: list[dict[str, Any]] = []

    async def receive() -> dict[str, Any]:
        nonlocal request_sent
        if not request_sent:
            request_sent = True
            return {"type": "http.request", "body": body, "more_body": False}
        await disconnected.wait()
        return {"type": "http.disconnect"}

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)

    async def disconnect_once_the_model_runs() -> None:
        await loop.run_in_executor(None, model.entered.wait, WAIT_SECONDS)
        disconnected.set()

    try:
        async with app.router.lifespan_context(app):
            watcher = asyncio.create_task(disconnect_once_the_model_runs())
            await asyncio.wait_for(app(scope, receive, send), timeout=WAIT_SECONDS)
            await watcher
    finally:
        model.release.set()

    assert model.entered.is_set()
    assert sent[0]["type"] == "http.response.start" and sent[0]["status"] == 200
    streamed = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    assert b"event: metadata" in streamed and b"Trop tard" not in streamed
    [entry] = usage(world, world.acme)
    assert (entry["outcome"], entry["actor_user_id"]) == ("error", world.carole.id)
    assert entry["details"] == {
        "model_id": CLAUDE,
        "provider": "anthropic",
        "mode": "stream",
        "result": "interrupted",
        "model_calls": 0,  # none finished; the one under way stays counted (spec 013)
        "cost_micros": world.spending(world.acme)[world.carole.id],
    }


# How the runs of each agent end; the one of `rag` is never stopped by a limit (it skips steps),
# and no model of the platform suits the Analyst.
COSTS = [
    *((agent, case) for agent in ("rag", "configured") for case in ("completed", "free")),
    *(("assistant", case) for case in ("completed", "free", "stopped", "stopped by invoke")),
    *(("analyst", case) for case in ("completed", "stopped")),
    *(
        (agent, case)
        for agent in ("rag", "configured", "assistant", "analyst")
        for case in ("refused", "closed")
    ),
]


@pytest.mark.parametrize(("agent", "case"), COSTS)
async def test_every_agent_logs_its_cost(kb_world: World, agent: str, case: str) -> None:
    """AC-4, AC-19 (spec 013, FR-22): each entry holds what the account of its run went up by, also
    when the page was closed during a call, whose tokens nobody knows; 0 for a model of the
    platform; a refusal and a stop name the limit reached, without any amount."""
    from tests.api.analyst import Worker, approve, data_of
    from tests.api.spending import COST, GEMINI, LOCAL, OUTPUT, USAGE, Desk
    from tests.api.test_rag_agent import stream_until_disconnect
    from tests.api.test_spending_runs import ClosedPage, Script, delegation

    world = kb_world
    world.indexed_document(world.contrats, ["Le préavis est de trois mois."])
    desk = Desk(world)
    worker = Worker()
    script = Script(delegation("Je délègue."), "Trois mois.")
    default = {"analyst": worker, "assistant": script}.get(agent, lambda messages: "Trois mois.")
    # Without a usage, a call keeps its whole reservation: that is how a budget runs out.
    models = FakeModels(default=default, usage=None if "stopped" in case else USAGE)
    eve = world.client_as(desk.person, world.acme, models=models)
    match case:
        case "refused":
            desk.reach("organization")
            assert desk.ask(eve, agent).status_code == 409
        case "closed":
            page = ClosedPage(model_id=GEMINI, messages=iter(()), entered=threading.Event())
            app = create_test_app(
                world.clock, world.fake_google, models=lambda _entry: page, embedder=world.embedder
            )
            body, path = json.dumps(desk.body(agent)).encode(), desk.path(agent, "stream")
            await stream_until_disconnect(app, world, desk.person, path, body, page.entered)
        case "free":
            assert desk.ask(eve, agent, model_id=LOCAL).status_code == 200
        case _:
            if "stopped" in case:
                world.set_spending_limits(world.acme, member=60_000)
            mode = "invoke" if "invoke" in case else "stream"
            response = desk.ask(eve, agent, mode)
            assert response.status_code == 200, response.text
            if (agent, case) == ("analyst", "completed"):
                assert approve(eve, data_of(sse_events(response.text), "plan")).status_code == 200

    entries = [entry["details"] for entry in usage(world, world.acme)]
    used = desk.used.get(desk.person.id, 0)
    if case == "refused":
        (entry,) = entries
        assert (entry["reason"], entry["spending_limit"]) == (
            "spending_limit_reached",
            "organization",
        )
        assert "cost_micros" not in entry and used == 0
        return
    assert sum(entry["cost_micros"] for entry in entries) == used
    results = {entry["result"] for entry in entries}
    calls = [entry["model_calls"] for entry in entries]
    match case:
        case "completed":
            assert results == {"completed"}
            # `assistant`: its sub-agent included; the Analyst: the preparation, then the analysis.
            assert calls == {"assistant": [3], "analyst": [2, 2]}.get(agent, [1])
            assert used == sum(calls) * COST
        case "free":
            assert (results, used) == ({"completed"}, 0)
            assert calls == [3 if agent == "assistant" else 1]
        case "closed":
            assert results == {"interrupted"} and used > OUTPUT
        case _:
            (entry,) = entries
            assert (entry["result"], entry["reason"], entry["spending_limit"]) == (
                "stopped",
                "spending_limit_reached",
                "person",
            )
            assert calls == [1] and used > OUTPUT
    if "stopped" not in case:
        assert all("spending_limit" not in entry for entry in entries)


@pytest.mark.parametrize("agent", ["rag", "configured", "assistant", "analyst"])
async def test_page_closed_before_the_first_call_is_logged(kb_world: World, agent: str) -> None:
    """FR-22, AC-19 (spec 013): the conversation exists, but the person was gone before the first
    event: one entry all the same, with the fields of a page closed during a call. What was set
    aside for the first call is given back before it is written: it tells the real cost, 0."""
    from tests.api.analyst import Page
    from tests.api.spending import GEMINI, Desk
    from tests.api.test_spending_runs import ClosedPage

    world, desk = kb_world, Desk(kb_world)
    world.indexed_document(world.contrats, ["Le préavis est de trois mois."])
    model = ClosedPage(model_id=GEMINI, messages=iter(()), entered=threading.Event())
    app = create_test_app(
        world.clock, world.fake_google, models=lambda _entry: model, embedder=world.embedder
    )

    def gone(message: dict[str, Any]) -> None:
        raise OSError("the client went away")

    async def closed(**options: Any) -> dict[str, Any]:
        """The only entry that the page leaves."""
        before = len(usage(world, world.acme))
        path = desk.path(agent, "stream")
        page = Page(app, world, path, desk.body(agent), person=desk.person, **options)
        if options:
            with pytest.raises(BaseException):  # noqa: B017 - whatever the server makes of it
                await page.read()
        else:
            reading = asyncio.create_task(page.read())
            assert await asyncio.to_thread(model.entered.wait, WAIT_SECONDS)
            page.closed.set()
            await reading
        (entry,) = usage(world, world.acme)[before:]
        assert (entry["outcome"], entry["actor_user_id"]) == ("error", desk.person.id)
        return dict(entry["details"])

    async with app.router.lifespan_context(app):
        never_started = await closed(on_message=gone)
        assert not model.entered.is_set() and desk.used == {desk.person.id: 0}
        during_a_call = await closed()

    assert never_started["cost_micros"] == 0 < during_a_call["cost_micros"]
    unknown = {"cost_micros"}
    if agent == "analyst":  # it also counts the call that was cut, whose tokens nobody knows
        unknown |= {"model_calls", "input_tokens", "output_tokens"}
    assert never_started.keys() == during_a_call.keys()
    for key in never_started.keys() - unknown:
        assert never_started[key] == during_a_call[key], key
    assert (never_started["result"], never_started["model_calls"]) == ("interrupted", 0)


def test_rag_and_search_usage_count_drive_checks(drive_world: World) -> None:
    """AC-60, FR-57: a RAG run and a direct search of Eve, which gave Drive passages and left Drive
    documents out (one by the filter of the SQL, one by Google): each entry holds, for the operator
    of the platform, the Drive passages given, the documents left out by each, the checks and
    their time, and whether Eve's connection was usable; no name, path, question nor text. The
    organization's log gives none of it, to Bob (Admin) nor to Alice (Owner) (FR-42, FR-54)."""
    from tests.api.test_drive_intersection import QUESTION, index_drive, nobody_file

    world = drive_world
    world.connect_drive(world.eve)
    assert world.fake_drive is not None
    d = world.drive
    secret = nobody_file(world, world.fake_drive, "Direction-secrète.pdf")
    files = [(d.amendment, "ZORGLUB avenant"), (secret, "ZORGLUB direction")]
    files += [(d.framework_contract, "ZORGLUB contrat"), (d.tariffs, "ZORGLUB tarifs")]
    index_drive(world, files)
    world.fake_drive.fail("delay", operation="files.get", seconds=0.1)
    models = FakeModels(by_model={CLAUDE: ["[NOT_FOUND]"]})
    eve = world.client_as(world.eve, world.acme, models=models)

    ran = eve.post(
        "/api/agents/rag/invoke",
        json={"message": QUESTION, "knowledge_base_ids": [str(world.contrats.id)]},
    )
    searched = eve.post(
        "/api/knowledge-bases/search",
        json={"query": QUESTION, "knowledge_base_ids": [str(world.contrats.id)]},
    )

    assert (ran.status_code, searched.status_code) == (200, 200)
    runs = ("agent.run", "knowledge_base.search")
    entries = {e["action"]: e["details"] for e in world.audit(world.acme) if e["action"] in runs}
    rag_checks = {"drive_checks": 3, "drive_checks_ms": 300}
    # The answers of the RAG run, kept: no file asked again, only whether Drive accepts the token.
    search_checks = {"drive_checks": 0, "drive_checks_ms": 100}
    for action, checks in (("agent.run", rag_checks), ("knowledge_base.search", search_checks)):
        details = entries[action]
        assert {k: v for k, v in details.items() if k.startswith("drive_")} == {
            "drive_passages": 2,
            "drive_prefiltered": 1,
            "drive_excluded_live": 1,
            **checks,
            "drive_connection": "usable",
        }, action
        assert {k for k in details if k.startswith("drive_")} == audit.OPERATOR_ONLY_DETAILS
    for reader in (world.bob, world.alice):
        page = world.client_as(reader, world.acme).get("/api/organization/audit")
        assert page.status_code == 200, page.text
        shown = {e["action"]: e["details"] for e in page.json()["items"] if e["action"] in runs}
        assert shown == {
            action: {k: v for k, v in details.items() if not k.startswith("drive_")}
            for action, details in entries.items()
        }
    written = json.dumps([*entries.values()], default=str) + page.text
    for word in ("ZORGLUB", "Direction", "Contrats partagés", "Contrat-cadre", QUESTION):
        assert word not in written


ORIGINS = ("passages_sense_only", "passages_words_only", "passages_both")


def test_usage_counts_passages_by_channel_after_intersection(drive_world: World) -> None:
    """AC-22, FR-23, FR-24 (spec 007): a RAG run and a direct search of Eve give 8 passages: one
    found by the words only (beyond the 50 first by the sense), one found by both rankings, six
    by the sense only; a Drive document Eve may not open, first by both rankings, was a candidate
    and was refused. Bob reads the three counters, visible like `passages`, whose sum is the
    number of passages given; the refused document is in none of them (counted after the
    intersection); no entry holds a word of the question."""
    from tests.api.test_drive_intersection import nobody_file
    from tests.api.test_hybrid_drive import near, seed_drive
    from tests.fakes.embedder import FakeEmbedder

    world = drive_world
    world.connect_drive(world.eve)
    assert world.fake_drive is not None
    question = "Quel est le montant ZORGLUB ?"
    both, words_only = "Montant ZORGLUB du contrat-cadre.", "ZORGLUB."
    secret = "Montant ZORGLUB de la direction."
    fillers = {f"Remplissage neutre {i}.": near(i) for i in range(3, 63)}
    world.embedder = FakeEmbedder(
        overrides={question: near(0), secret: near(1), both: near(2), words_only: near(90)}
        | fillers
    )
    world.indexed_document(world.contrats, [both, words_only, *fillers], name="Lot.pdf")
    mount = world.mount(world.contrats, world.drive.shared_folder, world.carole)
    seed_drive(world, mount, nobody_file(world, world.fake_drive, "Direction.pdf"), [secret])
    models = FakeModels(by_model={CLAUDE: ["[NOT_FOUND]"]})
    eve = world.client_as(world.eve, world.acme, models=models)
    kb = [str(world.contrats.id)]

    ran = eve.post("/api/agents/rag/invoke", json={"message": question, "knowledge_base_ids": kb})
    searched = eve.post(
        "/api/knowledge-bases/search",
        json={"query": question, "knowledge_base_ids": kb, "limit": 8},
    )

    assert (ran.status_code, searched.status_code) == (200, 200)
    assert secret not in searched.text
    page = world.client_as(world.bob, world.acme).get("/api/organization/audit")
    assert page.status_code == 200, page.text
    runs = ("agent.run", "knowledge_base.search")
    shown = {e["action"]: e["details"] for e in page.json()["items"] if e["action"] in runs}
    for action in runs:
        details = shown[action]
        assert {key: details[key] for key in ORIGINS} == {
            "passages_sense_only": 6,
            "passages_words_only": 1,
            "passages_both": 1,
        }, action
        assert sum(details[key] for key in ORIGINS) == details["passages"] == 8
    assert not set(ORIGINS) & audit.OPERATOR_ONLY_DETAILS
    for word in ("ZORGLUB", "zorglub", "Montant", "montant", question):
        assert word not in page.text and word not in json.dumps(
            world.audit(world.acme), default=str
        )
