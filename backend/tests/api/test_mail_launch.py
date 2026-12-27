"""The mail launch tells the launcher what will be searched before charging anything (T015)."""

from tests.api.analyst import CLAUDE, GEMINI, GEMINI_REF, allow, rows
from tests.api.test_mail_connection import authorize_mail
from tests.api.test_mail_setting import SETTING
from tests.api.test_workflow_launch import launch_path, preview, refused
from tests.api.test_workflows import WORKFLOWS
from tests.fakes.embedder import FakeEmbedder
from tests.fakes.models import FakeModels
from tests.test_workflow_schemas import approve, ask, read, search, write


def setup(world, *, shared=False):
    allow(world, CLAUDE, GEMINI, confidential=[CLAUDE])
    models = FakeModels(default="never")
    alice = world.client_as(world.alice, world.acme)
    carole = world.client_as(
        world.carole, world.acme, models=models, embedder=FakeEmbedder(available=False)
    )
    steps = [
        ask("s"),
        search(mode="mail", text="contrat", question_indexes=[0], recent_days=7, max_documents=12),
        approve(),
        read(),
        write(),
    ]
    workflow = world.workflow(
        world.eve if shared else world.carole,
        [],
        org=world.acme,
        steps=steps,
        shared_with=[world.carole] if shared else [],
    )
    return alice, carole, workflow, models


def set_mode(alice, mode):
    assert alice.put(SETTING, json={"mode": mode}).status_code == 200


def launch(client, workflow, shown):
    return client.post(
        f"{WORKFLOWS}/{workflow.id}/runs",
        json={
            "fingerprint": shown["fingerprint"],
            "model_id": shown["model"]["id"],
            "answers": ["Acme"],
        },
    )


def nothing_started(world, models):
    assert not models.received
    assert rows(world, "workflow_runs", world.carole) == []
    assert rows(world, "spending_reservations", world.carole) == []


def test_preview_tells_everything(drive_world, fake_google):
    world = drive_world
    alice, carole, workflow, models = setup(world, shared=True)
    set_mode(alice, "standard")
    shown = preview(carole, workflow, GEMINI)
    assert shown["mail"] == {
        "days": 7,
        "words": "contrat",
        "question_indexes": [0],
        "max_emails": 12,
        "level": "standard",
        "authorization": "none",
    }
    assert shown["model"] == GEMINI_REF
    assert shown["knowledge_bases"] == [] and shown["total_knowledge_bases"] == 0
    assert shown["reads_without_approval"] is False
    assert shown["drive_notice"] is None
    assert authorize_mail(carole, fake_google, world.google_account(world.carole)) == "connected"
    authorized = preview(carole, workflow, GEMINI)
    assert authorized["mail"]["authorization"] == "active"
    nothing_started(world, models)


def test_off_cannot_launch(drive_world):
    alice, carole, workflow, models = setup(drive_world)
    set_mode(alice, "standard")
    shown = preview(carole, workflow, GEMINI)
    set_mode(alice, "off")
    assert refused(carole.get(launch_path(workflow))) == (403, "mail_disabled")
    assert refused(launch(carole, workflow, shown)) == (403, "mail_disabled")
    nothing_started(drive_world, models)


def test_confidential_level(drive_world, fake_google):
    world = drive_world
    alice, carole, workflow, models = setup(world)
    set_mode(alice, "standard")
    assert authorize_mail(carole, fake_google, world.google_account(world.carole)) == "connected"
    shown = preview(carole, workflow, CLAUDE)
    public = preview(carole, workflow, GEMINI)
    set_mode(alice, "confidential")
    assert refused(carole.get(launch_path(workflow), params={"model_id": GEMINI})) == (
        403,
        "model_not_confidential",
    )
    assert refused(launch(carole, workflow, public)) == (403, "model_not_confidential")
    assert preview(carole, workflow, CLAUDE)["fingerprint"] != shown["fingerprint"]
    assert refused(launch(carole, workflow, shown)) == (409, "launch_changed")
    nothing_started(world, models)


def test_not_authorized(drive_world):
    alice, carole, workflow, models = setup(drive_world)
    set_mode(alice, "standard")
    shown = preview(carole, workflow, GEMINI)
    assert refused(launch(carole, workflow, shown)) == (409, "mail_not_authorized")
    nothing_started(drive_world, models)
