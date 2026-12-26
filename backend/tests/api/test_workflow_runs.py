"""A run of a workflow through the API (spec 018, T013; plan « Événements SSE », « Statuts d'une
exécution », « Journal »): what the page is told, what is kept, given back and logged, whatever its
end. The approvals: `test_workflow_approval.py`; the text taken up: `test_workflow_rewriting.py`."""

import asyncio
import json
import logging
import uuid
from datetime import timedelta
from typing import Any

import pytest
from langchain_core.exceptions import ModelAuthenticationError, ModelRateLimitError
from langchain_core.messages import BaseMessage
from langgraph.pregel import Pregel

from app.agents.blocks import limits
from app.agents.workflow import prompts
from app.core.seal import SealKey, check
from app.ingestion.embedder import EmbeddingUnavailable
from app.schemas.workflows import WorkflowFinal, WorkflowRunStarted
from app.services import document_access
from app.services.drive_access import CheckBounds, LiveChecks
from tests.agents.test_workflow_graph import progress, writer
from tests.api.analyst import GEMINI_REF, data_of, events_of
from tests.api.spending import COST, USAGE
from tests.api.test_analyst_runs import Blocked
from tests.api.test_workflows import body
from tests.api.workflow import RUNS, WORKFLOWS, Office, careful, dollars, entry, usage
from tests.conftest import drive_test_settings
from tests.factories import SeededFile, World
from tests.fakes.drive import FakeDrive
from tests.fakes.embedder import FakeEmbedder
from tests.fakes.models import FakeModels
from tests.test_workflow_schemas import NEWS, read, search, write

NOTE, UNCITED, FIRST = "note-canari", "passage-canari", "Préavis de trois mois"
AT_WORK_NONE = (None, None, None, None)


def leftovers(run: dict[str, Any]) -> tuple[Any, ...]:
    """What must be erased once a run is over."""
    return run["answers"], run["pending"], run["lease_expires_at"], run["deadline"]


def test_recent_documents_only_and_nothing_found(
    kb_world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC-17, AC-24 (FR-15, FR-20, FR-25, FR-35): the documents added lately, and they alone, are
    read, then written from; the page gets each step, then the verified text with its sources and
    its real cost, and nothing else of the documents: neither the notes nor the passages. Neither
    the graph gives them out (`OUTPUT_KEYS`), nor does the database keep them. With nothing added
    lately, the run says so, without a call and for nothing."""
    world, office = kb_world, Office(kb_world)
    world.indexed_document(world.contrats, ["Préavis ancien"], name="Ancien.pdf")
    world.clock.advance(days=40)
    world.renew_sessions()
    workflow = office.workflow(NEWS)

    models = careful()
    eve = office.client(models)
    events = events_of(office.launch(eve, workflow))
    empty = data_of(events, "final")
    assert [name for name, _ in events] == ["metadata", "step", "final", "done"]
    assert (empty["outcome"], empty["text"], empty["cost_usd"]) == ("no_documents", "", 0)
    assert not empty["incomplete"]
    assert models.received == []
    run = office.run()
    assert (run["status"], *leftovers(run)) == ("empty", *AT_WORK_NONE)
    ((_, spent),) = office.reservations()
    assert (spent, office.used) == (0, 0)
    assert office.journal() == [entry(office, workflow, run["id"], "empty", **usage(0))]

    new = world.indexed_document(world.contrats, [FIRST, UNCITED], name="Nouveau.pdf")

    def reply(messages: list[BaseMessage]) -> str:
        if messages[0].content != prompts.READ_PROMPT:
            return f"# Bilan\n\nTrois mois [{new.chunks[0].hex[:8]}]"
        return writer(messages).splitlines()[0] + f" {NOTE}"

    given: list[Any] = []
    stream = Pregel.astream

    async def spied(self: Any, *args: Any, **options: Any) -> Any:
        async for chunk in stream(self, *args, **options):
            given.append(chunk)
            yield chunk

    monkeypatch.setattr(Pregel, "astream", spied)
    eve = office.client(FakeModels(default=reply, usage=USAGE))
    response = office.launch(eve, workflow)
    events = events_of(response)
    run = next(r for r in office.runs() if r["id"] != run["id"])

    started = data_of(events, "metadata")
    WorkflowRunStarted.model_validate(started)
    assert started == {
        "run_id": str(run["id"]),
        "steps": [{"block": step["block"], "name": step["name"]} for step in NEWS],
        "model": GEMINI_REF,
    }
    assert [data for name, data in events if name == "step"] == [
        progress(0, "search"),
        progress(1, "read", 0, 1),
        progress(1, "read", 1, 1),
        progress(2, "write"),
    ]
    assert [name for name, _ in events][-2:] == ["final", "done"]
    final = data_of(events, "final")
    WorkflowFinal.model_validate(final)
    assert (final["text"], final["outcome"]) == ("# Bilan\n\nTrois mois [1]", "answered")
    assert [(c["n"], c["document_name"]) for c in final["citations"]] == [(1, "Nouveau.pdf")]
    assert final["readings"] == [
        {"document_id": str(new.id), "name": "Nouveau.pdf", "reading": "full"}
    ]
    assert (final["limits"], final["incomplete"], final["truncated"], final["failed_step"]) == (
        [],
        False,
        False,
        None,
    )
    assert final["cost_usd"] == dollars(2 * COST)
    assert FIRST not in response.text
    for hidden in (NOTE, UNCITED):
        assert hidden not in response.text
        assert given and hidden not in repr(given)

    assert (run["status"], *leftovers(run)) == ("completed", *AT_WORK_NONE)
    assert [c["chunk_id"] for c in run["citations"]] == [str(new.chunks[0])]
    kept = json.dumps(run, default=str, ensure_ascii=False)
    for text in (NOTE, UNCITED, FIRST, "Nouveau.pdf", "Bilan"):
        assert text not in kept
    assert office.reservations()[-1][1] == office.used == 2 * COST
    assert office.journal()[1:] == [entry(office, workflow, run["id"], "completed", **usage(2))]


@pytest.mark.parametrize("how", ["stop", "close", "never started"])
async def test_stop_and_closed_page_end_the_run(kb_world: World, how: str) -> None:
    """AC-9 (FR-15, FR-34): Eve has seen the step at work and « 0 of 2 documents read »; she stops
    the run, or closes the page, or was gone before its first event. No other call leaves, nothing
    is shown, her answers are erased, the rest is given back, and one entry says « stopped »."""
    world, office = kb_world, Office(kb_world)
    for n in range(2):
        world.indexed_document(world.contrats, [f"Préavis {n}"], name=f"{n}.pdf")
    workflow = office.workflow(NEWS)
    blocked = Blocked(writer)
    models = FakeModels(default=blocked, usage=USAGE)
    app = office.app(models)

    def gone(message: dict[str, Any]) -> None:
        raise OSError("the client went away")

    options: dict[str, Any] = {"on_message": gone} if how == "never started" else {}
    async with app.router.lifespan_context(app):
        page = office.page(app, workflow, **options)
        if how == "never started":
            with pytest.raises(BaseException):  # noqa: B017 - whatever the server makes of it
                await page.read()
        else:
            reading = asyncio.create_task(page.read())
            try:
                await blocked.reached()
                assert page.events[-1] == ("step", progress(1, "read", 0, 2))
                running = office.run()
                assert (running["status"], running["answers"]) == ("running", [])
                if how == "stop":
                    path = f"{RUNS}/{running['id']}/stop"
                    stopped = await office.post(app, path).read()
                    assert (stopped.status, stopped.text) == (204, "")
                    assert office.run()["answers"] is None
                else:
                    page.closed.set()
                    await page.over.wait()  # while the model still thinks
            finally:
                blocked.release.set()
            await reading
            assert "event: final" not in page.text
        run = office.run()
        again = await office.post(app, f"{RUNS}/{run['id']}/stop").read()
        assert (again.status, "approval_closed" in again.text) == (409, True)

    if how == "stop":
        told = data_of(page.events, "error")
        assert (told["code"], told["step_index"], page.events[-1][0]) == ("run_stopped", 1, "done")
    assert (run["status"], run["ended_reason"], *leftovers(run)) == (
        "stopped",
        None,
        *AT_WORK_NONE,
    )
    assert run["finished_at"] is not None
    calls = 0 if how == "never started" else 1
    assert len(models.received) == calls
    ((reserved, spent),) = office.reservations()
    assert spent == office.used < reserved
    # The call that was cut never told what it used: it counts for all it could cost.
    known = (
        usage(calls)
        if how != "close"
        else {
            "model_calls": 1,
            "input_tokens": None,
            "output_tokens": None,
            "cost_micros": spent,
        }
    )
    assert spent == known["cost_micros"] or how == "close"
    assert office.journal() == [entry(office, workflow, run["id"], "stopped", **known)]


def test_names_do_not_depend_on_the_checks_of_the_search(
    drive_world: World, fake_drive: FakeDrive, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FR-29: the search asked Google about all the files it may ask about, and its answers are no
    longer kept when the run ends (here, not at all): a document that was read is still named, since
    Google is asked again, on new bounds. No longer shared by then, it is left out."""

    async def forget(*_: Any) -> None: ...

    monkeypatch.setattr(document_access, "PREPARATION", CheckBounds(files=1, seconds=20))
    monkeypatch.setattr(LiveChecks, "_remember", forget)
    world, office = drive_world, Office(drive_world)
    mount = world.mount(world.contrats, world.drive.shared_folder, world.carole)
    world.connect_drive(world.eve)
    file = fake_drive.add_file("Pangolin.pdf", parent=mount.folder_id)
    fake_drive.share(file.id, user=world.eve.email)
    seeded = SeededFile("Pangolin.pdf", blocks=("Préavis Drive",), file=file)
    world.seed_drive_documents(mount, seeded)
    cited = world.indexed_document(world.contrats, [FIRST], name="Acme.pdf")
    workflow = office.workflow(NEWS)

    def named(*, shared: bool) -> list[str]:
        def reply(messages: list[BaseMessage]) -> str:
            if messages[0].content == prompts.READ_PROMPT:
                return writer(messages)
            if not shared:
                fake_drive.unshare(file.id, world.eve.email)
            return f"Trois mois [{cited.chunks[0].hex[:8]}]"

        eve = office.client(FakeModels(default=reply, usage=USAGE))
        final = data_of(events_of(office.launch(eve, workflow)), "final")
        assert final["text"] == "Trois mois [1]"
        return sorted(reading["name"] for reading in final["readings"])

    assert named(shared=True) == ["Acme.pdf", "Pangolin.pdf"]
    assert named(shared=False) == ["Acme.pdf"]


async def test_saved_change_waits_for_the_next_launch(kb_world: World) -> None:
    """AC-3 (FR-32): Eve changes the instructions while a run is at work: that run keeps those it
    was launched with, the next one has the new ones."""
    world, office = kb_world, Office(kb_world)
    world.indexed_document(world.contrats, [FIRST], name="Un.pdf")
    steps = [search(mode="recent", text="", recent_days=30), read(), write(instructions="ANCIEN")]
    workflow = office.workflow(steps)
    blocked = Blocked(writer)
    models = FakeModels(default=blocked, usage=USAGE)
    app = office.app(models)
    async with app.router.lifespan_context(app):
        page = office.page(app, workflow)
        reading = asyncio.create_task(page.read())
        try:
            await blocked.reached()
            changed = [*steps[:2], write(instructions="NOUVEAU")]
            saved = office.client().put(
                f"{WORKFLOWS}/{workflow.id}", json=body(world.contrats, steps=changed)
            )
            assert saved.status_code == 200
        finally:
            blocked.release.set()
        await reading
        assert page.events[-2][0] == "final"
        await office.page(app, workflow).read()
    written = [str(messages[1].content) for messages in models.received[1::2]]
    assert ["ANCIEN" in text for text in written] == [True, False]
    assert ["NOUVEAU" in text for text in written] == [False, True]


class Faulty(FakeEmbedder):
    """An embedding service that does not answer the first `failures` questions."""

    def __init__(self, failures: int) -> None:
        super().__init__()
        self.failures, self.asked = failures, 0

    def embed_query(self, text: str) -> list[float]:
        self.asked += 1
        if self.asked <= self.failures:
            raise EmbeddingUnavailable(f"{NOTE} {text}")
        return super().embed_query(text)


@pytest.mark.parametrize(
    ("failing", "how"),
    [
        *((step, how) for step in (0, 1, 2) for how in ("once", "twice")),
        *((step, "refused") for step in (1, 2)),  # a search has no key of its own
    ],
)
def test_failed_step_is_tried_twice_then_named(
    kb_world: World,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    failing: int,
    how: str,
) -> None:
    """AC-16 (FR-24): « Chercher », the first or the second « Rédiger » fails. Once: the run goes
    on. Twice: it stops there, never a third time, and names the step; the text already finished,
    if any, is shown verified and « incomplete ». A refused key is not tried again. No later step
    takes place, and the logs name the failure without its text."""
    monkeypatch.setattr(limits, "RETRY_PAUSE", timedelta(0))
    world, office = kb_world, Office(kb_world)
    document = world.indexed_document(world.contrats, [f"contrat {FIRST}"], name="Acme.pdf")
    failures = {"once": 1, "twice": 2, "refused": 1}[how]
    world.embedder = embedder = Faulty(failures if failing == 0 else 0)
    first_failure = failing  # the call to the model that fails first; those before it succeed

    def reply(messages: list[BaseMessage]) -> str:
        call = len(models.received)
        if failing and first_failure <= call < first_failure + failures:
            kind = ModelAuthenticationError if how == "refused" else ModelRateLimitError
            raise kind(f"429 {NOTE}")
        return writer(messages).replace("Voici", f"Texte {call}")

    models = FakeModels(default=reply, usage=USAGE)
    workflow = office.workflow([search(), write(), write(name="Reprise"), write(name="Fin")])
    with caplog.at_level(logging.DEBUG, logger="forge"):
        events = events_of(office.launch(office.client(models), workflow))
    asked = [data["step_index"] for name, data in events if name == "step"]
    run = office.run()
    (logged,) = office.journal()
    assert NOTE not in caplog.text and FIRST not in caplog.text

    assert embedder.asked == (min(failures + 1, 2) if failing == 0 else 1)
    if how == "once":
        final = data_of(events, "final")
        assert (final["outcome"], final["incomplete"], final["failed_step"]) == (
            "answered",
            False,
            None,
        )
        assert asked == [0, 1, 2, 3]
        assert len(models.received) == (3 if failing == 0 else 4)
        assert "failed_step" not in logged
        return

    assert asked == [*range(failing + 1)]
    assert len(models.received) == (0 if failing == 0 else failing - 1 + failures)
    assert logged["failed_step"] == failing
    if failing < 2:
        told = data_of(events, "error")
        code = "agent_error" if failing == 0 else "model_unavailable"
        assert (told["code"], told["step_index"]) == (code, failing)
        assert (run["status"], run["ended_reason"], logged["result"]) == ("failed", code, "failed")
        return
    final = data_of(events, "final")
    WorkflowFinal.model_validate(final)
    assert (final["text"], final["outcome"]) == ("Texte 1. Trois mois [1]", "answered")
    assert [c["document_id"] for c in final["citations"]] == [str(document.id)]
    assert (final["incomplete"], final["failed_step"], final["limits"]) == (True, 2, [])
    assert [r["name"] for r in final["readings"]] == ["Acme.pdf"]
    assert (run["status"], *leftovers(run)) == ("completed", *AT_WORK_NONE)
    assert [c["chunk_id"] for c in run["citations"]] == [str(document.chunks[0])]
    assert (logged["result"], logged["cost_micros"]) == ("completed", office.used)
    assert "model_error" in caplog.text


def test_nothing_read_names_the_reading_and_its_limit(
    kb_world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FR-24, FR-35: the model fails twice for every document: it is « Lire » that failed, not the
    writing, which does not even start. The limit reached before is in the journal."""
    monkeypatch.setattr(limits, "RETRY_PAUSE", timedelta(0))
    world, office = kb_world, Office(kb_world)
    for n in range(2):
        world.indexed_document(world.contrats, ["Préavis " * 20] * 5, name=f"{n}.pdf")

    def reply(messages: list[BaseMessage]) -> str:
        raise ModelRateLimitError("429")

    models = FakeModels(default=reply)
    eve = office.client(models, settings={"analyst_max_characters": 500})
    events = events_of(office.launch(eve, office.workflow(NEWS)))
    told = data_of(events, "error")
    assert (told["code"], told["step_index"]) == ("agent_error", 1)
    assert [data["block"] for name, data in events if name == "step"][-1] == "read"
    assert len(models.received) == 4
    (logged,) = office.journal()
    assert (logged["failed_step"], logged["limits"]) == (1, "volume")


def test_final_is_sealed(kb_world: World) -> None:
    """Spec 022 (T005, plan P1; FR-12, H1, AC-7): the result sent to the page carries Forge's seal,
    for this run, this person and this organization, and the page can send it back as received.
    Without the installation's key, the result is not sealed (sending is then unavailable)."""
    world, office = kb_world, Office(kb_world)
    workflow = office.workflow(NEWS)
    events = events_of(office.launch(office.client(careful()), workflow))
    final = WorkflowFinal.model_validate(data_of(events, "final"))
    run_id = uuid.UUID(data_of(events, "metadata")["run_id"])
    key = SealKey.from_settings(drive_test_settings())
    assert key is not None and final.seal is not None
    ids = {"run_id": run_id, "user_id": office.person.id, "organization_id": world.acme}
    assert check(final, key=key, **ids)
    assert not check(final, key=key, **(ids | {"user_id": world.carole.id}))
    assert not check(final.model_copy(update={"text": final.text + " "}), key=key, **ids)

    unsealed = office.client(careful(), settings={"drive_token_encryption_key": None})
    assert data_of(events_of(office.launch(unsealed, workflow)), "final")["seal"] is None
