"""What the previews leave in the logs (spec 028, T019; FR-25, FR-26; AC-17): identifiers, numbers
and closed reasons. Never a name, a text, a question nor an answer; no entry for an image seen."""

import json
import logging
import uuid
from typing import Any

import httpx
import pytest

from app.ingestion import preview_backfill, previews
from app.ingestion.previews import InvalidPreviews
from tests.api.analyst import CLAUDE, GEMINI, allow
from tests.api.test_answer_blocks import Desk, answered
from tests.api.test_drive_connection import logged_by_the_platform
from tests.attachment_helpers import add, read
from tests.factories import World
from tests.fakes.reader import simple_document
from tests.ingestion.conftest import run_worker_until_idle
from tests.ingestion.test_context_backfill import command_settings
from tests.ingestion.test_preview_ingestion import previews_of
from tests.ingestion.test_worker import Script, records, status_of
from tests.preview_site import Site, add_previews
from tests.previews import png

# One invented word per text: ASCII, so that JSON and `repr` write it as it is.
WORDS = {
    "name": "Pangolin",
    "old": "Tapir",
    "text": "Cormoran",
    "question": "Xylophone",
    "answer": "Marabout",
}
# A tag, and a character that turns the reading direction.
NAME = f"<b>{WORDS['name']}\u202egnp"


def contents_in(text: str) -> list[str]:
    return [word for word in WORDS.values() if word.casefold() in text.casefold()]


def test_no_content_in_any_log(
    kb_world: World,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = kb_world
    allow(world, GEMINI, CLAUDE)
    site = Site(world)
    world.add_kb_member(site.base, world.eve, "reader")
    caplog.set_level(logging.DEBUG)
    caplog.set_level(logging.DEBUG, logger="sqlalchemy")
    seen: list[str] = []

    def done(response: httpx.Response, status: int) -> httpx.Response:
        assert response.status_code == status, response.text
        if response.headers["content-type"] != "image/jpeg":
            seen.append(response.text)
        return response

    # Made, skipped (not an image), refused (the worker does not believe the child).
    script = Script(world)
    text = simple_document(f"Selon {WORDS['text']}.")
    script.add(text, name=f"{NAME}.png", kb=site.base, content=png())
    script.add(text, name=f"{NAME} 2.png", kb=site.base, content=b"\x89PNG " + b"x" * 40)
    run_worker_until_idle(world, reader=script.reader())
    refused = script.add(text, name=f"{NAME} 3.png", kb=site.base, content=png((30, 30)))

    def lying(*args: Any) -> Any:
        raise InvalidPreviews(NAME, WORDS["text"])

    with monkeypatch.context() as patched:
        patched.setattr(previews, "collect", lying)
        run_worker_until_idle(world, reader=script.reader())
    assert status_of(world, refused) == ("indexed", None)
    client = world.client_as(world.carole, world.acme)
    attached = add(client, png((50, 50)), f"{WORDS['name']}.png")
    read(world, {png((50, 50)): f"Selon {WORDS['text']}."})

    # The backfill, its command, and an original that is lost.
    old = world.indexed_document(
        site.base, [f"Le {WORDS['text']}."], name=f"{WORDS['old']}.png", content=png((60, 60))
    )
    world.original(old)
    world.indexed_document(site.base, ["Perdu."], name=f"{WORDS['old']} 2.png")
    for command in ("enqueue", "status"):
        arguments = [command, "--organization", str(world.acme)]
        assert preview_backfill.main(arguments, settings=command_settings(), clock=world.clock) == 0
    printed = capsys.readouterr()
    assert contents_in(printed.out + printed.err) == []
    run_worker_until_idle(world, reader=script.reader())
    reasons = {
        part
        for record in records(caplog, "previews_none")
        for part in record.getMessage().split()
        if part.startswith("reason=")
    }
    assert reasons == {"reason=invalid_output", "reason=original_missing"}
    assert "skipped_unreadable=1" in caplog.text

    # An answer with its gallery, its source, the attached files.
    question = f"Que dit le {WORDS['question']} sur la façade ?"
    named = site.document(f"{NAME} 4.png", [f"Façade du {WORDS['text']}."])
    add_previews(world, named.id, 1)
    reply = f"Le {WORDS['answer']} [{named.chunks[0].hex[:8]}]."
    before = world.audit(world.acme)
    found = answered(Desk(world, site.base, named), "stream", reply, message=question)
    assert [block["kind"] for block in found.blocks] == ["gallery"]
    seen.append(found.raw)
    path = f"/api/conversations/{found.where}"
    message = done(found.client.get(path), 200).json()["exchanges"][0]["answer"]["message_id"]
    source = done(found.client.get(f"{path}/messages/{message}/citations/1"), 200).json()
    assert source["preview"]["status"] == "available"
    done(client.get(f"/api/conversations/{attached['conversation']['id']}/attachments"), 200)

    # Given, then refused in every way.
    image = f"/api/previews/{source['preview']['image']['id']}"
    done(client.get(image), 200)
    done(world.client_as(world.alice, world.acme).get(image), 403)
    done(world.client_as(world.dave, world.acme).get(image), 403)
    done(world.client_as(world.gina, world.globex).get(image), 404)
    done(client.get(f"/api/previews/{uuid.uuid4()}"), 404)

    # The contents went through the application; none is in a log.
    assert set(contents_in("\n".join(seen))) >= {"Pangolin", "Cormoran", "Xylophone", "Marabout"}
    assert "sqlalchemy.engine.Engine" in {record.name for record in caplog.records}
    leaks = {
        record.name: contents_in(caplog.handler.format(record))
        for record in caplog.records
        if contents_in(caplog.handler.format(record))
    }
    assert leaks == {}
    assert contents_in(logged_by_the_platform(caplog)) == []

    # The audit log: the question and the two refusals; nothing for the image that was seen.
    entries = world.audit(world.acme)[len(before) :]
    actions = [entry["action"] for entry in entries]
    assert actions == ["agent.run", "knowledge_base.access_denied", "permission.denied"]
    written = json.dumps(entries, default=str)
    assert contents_in(written) == []
    assert not [row for row in previews_of(world) if str(row["id"]) in written]
    assert not any("preview" in key or "gallery" in key for key in entries[0]["details"])
