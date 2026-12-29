"""What the attached files leave in the logs (spec 017, T017; FR-27, FR-28; AC-17): identifiers,
closed codes, sizes and durations. Never a name, a text, a question nor an answer; and nothing at
all in the audit log of the organization."""

import json
import logging
import threading
from typing import Any

import httpx
import pytest
from langchain_core.exceptions import ModelConnectionError

from tests.api.test_attachment_checks import headers
from tests.api.test_attachment_deletion import expire, sweep
from tests.api.test_conversations import sse_events
from tests.api.test_drive_connection import logged_by_the_platform
from tests.api.test_members import remove
from tests.api.test_rag_agent import CLAUDE, last_run_entry
from tests.api.test_rag_attachments import ask, short
from tests.attachment_helpers import RAG, add, read, reader
from tests.factories import World
from tests.fakes import zips
from tests.fakes.models import FakeModels, Script
from tests.fakes.reader import blocked, simple_document
from tests.ingestion.test_worker import wait_until, worker_in_background

# One invented word per text: ASCII, so that JSON and `repr` write it as it is.
WORDS = {
    "file": "Pangolin",
    "refused": "Ocelot",
    "dangerous": "Tapir",
    "slow": "Wombat",
    "text": "Cormoran",
    "question": "Xylophone",
    "answer": "Marabout",
}
QUESTION = f"Quel est le montant du {WORDS['question']} ?"
TEXT = f"Le montant du {WORDS['question']} chez {WORDS['text']} est de mille euros."


def contents_in(text: str) -> list[str]:
    return [word for word in WORDS.values() if word.casefold() in text.casefold()]


def test_no_content_in_any_log(kb_world: World, caplog: pytest.LogCaptureFixture) -> None:
    """AC-17: attached, refused by each check, read, dangerous, too slow, listed, asked about
    (answered, provider and internal errors), opened, downloaded, deleted, expired, gone with a
    person: no log of any kind holds a content; the audit log holds the questions only."""
    world = kb_world
    settings = {"attachment_max_per_conversation": 4, "session_idle_timeout_hours": 100_000}
    client = world.client_as(world.carole, world.acme, settings=settings)
    before = world.audit(world.acme)
    caplog.set_level(logging.DEBUG)
    # SQLAlchemy sets its own logger to WARNING: its statements are captured only if enabled.
    caplog.set_level(logging.DEBUG, logger="sqlalchemy")
    seen: list[str] = []

    def done(response: httpx.Response, status: int) -> httpx.Response:
        assert response.status_code == status, response.text
        seen.append(response.text)
        return response

    # Attached and read: ready, dangerous, too slow.
    good, bomb, slow = TEXT.encode(), zips.docx_bomb(1_073_741_824), b"Slow. " + TEXT.encode()
    first = add(client, good, f"{WORDS['file']}.txt")
    thread, file = first["conversation"]["id"], first["attachment"]["id"]
    path = f"/api/conversations/{thread}"
    add(client, bomb, f"{WORDS['dangerous']}.docx", thread)
    add(client, slow, f"{WORDS['slow']}.txt", thread)
    release = threading.Event()
    late = blocked(release, simple_document(f"{WORDS['slow']} {TEXT}"))

    def states() -> set[tuple[str, str | None]]:
        files = client.get(f"{path}/attachments").json()["attachments"]
        return {(file["status"], file["error_reason"]) for file in files}

    with worker_in_background(world, reader=reader({good: TEXT, slow: late})):
        assert late.started.wait(10)
        world.clock.advance(minutes=10, seconds=1)
        wait_until(lambda: ("error", "timeout") in states())
        release.set()
        ended = {("indexed", None), ("error", "dangerous_content"), ("error", "timeout")}
        wait_until(lambda: states() == ended)
    done(client.get(f"{path}/attachments"), 200)

    # Refused by each check: each time, the name and the content are recognizable.
    def refused(
        code: str, status: int, *, content: bytes = b"", ends: str = "txt", **changes: Any
    ) -> None:
        name = changes.pop("name", f"{WORDS['refused']}.{ends}")
        content = content or f"{WORDS['refused']} {code}".encode()
        size, level = changes.pop("size", len(content)), changes.pop("level", "standard")
        where = changes.pop("where", f"{path}/attachments")
        response = client.post(where, content=content, headers=headers(name, size, level))
        assert response.json()["code"] == code, response.text
        done(response, status)

    refused("attachment_level_required", 422, level=f"{WORDS['refused']}")
    refused("invalid_file_name", 422, name=f"{WORDS['refused']}\x01.txt")
    refused("unsupported_format", 415, ends="exe")
    refused("file_type_mismatch", 422, ends="pdf")
    refused("invalid_text_file", 422, content=WORDS["refused"].encode() + b"\x00\xff")
    refused("file_too_large", 413, size=21 * 1024 * 1024)
    refused("duplicate_name", 409, name=f"{WORDS['file']}.txt")
    refused("duplicate_content", 409, content=good)
    add(client, b"Fourth.", f"{WORDS['file']} 4.txt", thread)
    refused("too_many_attachments", 409)
    refused("conversation_not_found", 404, where=f"/api/conversations/{file}/attachments")
    small = settings | {"attachment_personal_quota_bytes": 10}
    client = world.client_as(world.carole, world.acme, settings=small)
    refused("attachment_quota_full", 409, where=RAG)
    dave = world.client_as(world.dave, world.acme)
    denied = dave.post(RAG, content=good, headers=headers(f"{WORDS['refused']}.txt", len(good)))
    assert done(denied, 403).json()["code"] == "permission_denied"

    # Asked about: answered, then with errors that quote the contents.
    def question(script: Script) -> tuple[httpx.Client, dict[str, Any]]:
        models = FakeModels(by_model={CLAUDE: script})
        asking = world.client_as(world.carole, world.acme, models=models, settings=settings)
        return asking, dict(sse_events(done(ask(asking, thread, QUESTION), 200).text))

    answer = f"C'est le {WORDS['answer']} {short(world, file)}."
    client, events = question([answer])
    source = f"{path}/messages/{events['final']['message_id']}/citations/1"
    assert WORDS["text"] in done(client.get(source), 200).text
    usage = last_run_entry(world)["details"]
    quoted = f"{' '.join(WORDS.values())} {TEXT}"
    internal = ValueError(quoted)
    internal.__cause__ = KeyError(quoted)
    for error in (ModelConnectionError(quoted), internal):
        assert "error" in question(error)[1]
    done(client.get(path), 200)
    done(client.get(f"{path}/attachments/{file}/original"), 200)

    # Deleted, expired, gone with their person.
    done(client.delete(f"{path}/attachments/{file}"), 204)
    assert done(client.get(source), 200).json()["status"] == "document_deleted"
    done(client.delete(path), 204)
    add(client, good, f"{WORDS['file']}.txt")
    world.clock.advance(hours=25)
    assert expire(world) == 1
    add(client, good, f"{WORDS['file']}.txt")
    world.renew_sessions()
    assert remove(world, world.bob, world.carole.id).status_code == 204
    assert sweep(world) == 2

    # The contents went through the application; none is in a log.
    assert set(contents_in("\n".join(seen))) >= {"Pangolin", "Tapir", "Wombat", "Marabout"}
    loggers = {record.name for record in caplog.records}
    assert {"forge.attachments", "forge.ingestion", "forge.agents"} <= loggers
    assert "sqlalchemy.engine.Engine" in loggers
    leaks = {
        record.name: contents_in(caplog.handler.format(record))
        for record in caplog.records
        if contents_in(caplog.handler.format(record))
    }
    assert leaks == {}
    assert contents_in(logged_by_the_platform(caplog)) == []

    # The audit log: the refused permission, the questions and the departure; no file.
    entries = world.audit(world.acme)[len(before) :]
    assert contents_in(json.dumps(entries, default=str, ensure_ascii=False)) == []
    actions = [entry["action"] for entry in entries]
    assert actions[:4] == ["permission.denied", *["agent.run"] * 3]
    of_departure = {"kb_member.lost", "knowledge_base.ownerless", "member.removed"}
    assert set(actions[4:]) == of_departure
    assert file not in json.dumps(entries, default=str)
    assert usage["document_ids"] == "" and not any("attach" in key for key in usage)

    # The technical log says what happened, with closed words.
    lines = [r.getMessage() for r in caplog.records if r.name == "forge.attachments"]
    assert [line.split()[0] for line in lines].count("attachment_added") == 6
    codes = {part for line in lines for part in line.split() if part.startswith("code=")}
    assert len(codes) == 11 and "code=duplicate_name" in codes
    deleted = [line for line in lines if line.startswith("attachment_deleted")]
    assert len(deleted) == 1 and f"document_id={file}" in deleted[0]


def test_usage_tells_nothing_of_the_files(kb_world: World) -> None:
    """AC-17, FR-28: the entry of a question lists the documents of the bases, never a file nor
    how many there are."""
    world = kb_world
    document = world.indexed_document(world.contrats, [TEXT], name="Contrat.pdf")
    client = world.client_as(world.carole, world.acme)
    content = f"{TEXT} Selon Carole.".encode()
    added = add(client, content, "a.txt", knowledge_base_ids=[str(world.contrats.id)])
    thread, file = added["conversation"]["id"], added["attachment"]["id"]
    read(world, {content: content.decode()})
    models = FakeModels(by_model={CLAUDE: [f"Mille euros {short(world, file)}."]})
    asking = world.client_as(world.carole, world.acme, models=models)
    events = dict(sse_events(ask(asking, thread, QUESTION).text))
    assert [c["document_id"] for c in events["final"]["citations"]] == [file]
    details = last_run_entry(world)["details"]
    assert details["document_ids"] == str(document.id)
    assert not any("attach" in key or "file" in key for key in details)
