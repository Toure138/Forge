"""The journals of the knowledge bases, without content (spec 004, T055): AC-80 (FR-66) and AC-81
(FR-67), read through the API (`GET /api/organization/audit`, `audit:read`).

AC-80: a sequence of actions on Acme's bases (creation, member added, role changed, admin access,
upload, upload refused for a security reason, deletion of a document, level changed, permission
refused) is in Acme's log, each entry with its author, its target, its date and its result; an
entry about a document names it by id, type and size, never by its name nor its content (checked
with recognizable names and texts); nothing of Globex is there.

AC-81: a RAG run and a direct search of Eve are in the usage log with the user, the model (for the
run), the bases, the number of passages, the documents' ids and the citations kept and removed;
never the question, the answer, a passage's text nor a document's name. Carole (Member) may not
read the log.

Fixture `kb_world`: « Contrats » (Acme: Carole owner, Eve reader), « RH » (Acme, confidential:
Alice owner), « Ventes » (Globex: Gina owner). The world itself is written without any audit.
"""

import json
import uuid
from datetime import datetime
from typing import Any
from urllib.parse import quote

import httpx
from fastapi.testclient import TestClient

from tests.db.conftest import DEFAULT_MODEL_ID
from tests.factories import Person, World
from tests.fakes import files
from tests.fakes.models import FakeModels

AUDIT = "/api/organization/audit"
CLAUDE = DEFAULT_MODEL_ID
PERMISSION_DENIED = {"code": "permission_denied", "message": "Permission denied."}

# Recognizable names and texts (fictitious): none of them may appear in a journal.
UPLOADED_NAME = "Licenciement-Zorglub.txt"
UPLOADED_TEXT = "Indemnité Ornithorynque de départ : quarante-deux mois.".encode()
REJECTED_NAME = "Plan-Quetzalcoatl.pdf"
REFUSED_NAME = "Note-Xylophage.pdf"
GLOBEX_NAME = "Tarifs-Wombat.txt"
AUDIT_SECRETS = (
    "Licenciement",
    "Zorglub",
    "Ornithorynque",
    "quarante-deux",
    "Quetzalcoatl",
    "Xylophage",
    "Wombat",
    "Globex",
)


def stamp(moment: datetime) -> str:
    """A datetime as the API writes it."""
    return moment.isoformat().replace("+00:00", "Z")


def upload(client: TestClient, kb_id: str, name: str, data: bytes) -> httpx.Response:
    headers = {
        "Content-Type": "application/octet-stream",
        "X-File-Name": quote(name, safe=""),
        "X-Upload-Batch-Size": "1",
    }
    return client.post(f"/api/knowledge-bases/{kb_id}/documents", content=data, headers=headers)


def read_log(world: World) -> httpx.Response:
    """Acme's log, as Bob (Admin, `audit:read`) reads it: newest first, one page."""
    response = world.client_as(world.bob, world.acme).get(AUDIT, params={"limit": 200})
    assert response.status_code == 200, response.text
    return response


def entry(
    person: Person,
    action: str,
    target: tuple[str, str],
    outcome: str,
    at: datetime,
    details: dict[str, Any],
    subject: Person | None = None,
) -> dict[str, Any]:
    """An item of `AuditPage`: author, action, target, result, date, details, and the person the
    entry is about (T087), named like its author."""
    target_type, target_id = target
    return {
        "occurred_at": stamp(at),
        "actor": named(person),
        "action": action,
        "target_type": target_type,
        "target_id": target_id,
        "outcome": outcome,
        "details": details,
        "subject": None if subject is None else named(subject),
    }


def named(person: Person) -> dict[str, Any]:
    """A person as the log shows an author or the person concerned: id and name."""
    return {"user_id": str(person.id), "name": person.name}


def test_audit_sequence_without_document_names(kb_world: World) -> None:
    """AC-80 (FR-66): Carole creates « Dossiers Atlas », adds Eve as reader then makes her an
    editor; Bob adds himself (admin access); Eve uploads a text file and has an executable named
    as a PDF refused, then deletes her document; Carole makes the base confidential; Bob, a
    reader, tries to upload. Meanwhile Gina works in Globex. Bob reads Acme's log: exactly these
    nine entries, in order, each with its author, target, date and result; the documents by id,
    type and size; no name nor text of a document anywhere, and nothing of Globex."""
    world = kb_world
    carole = world.client_as(world.carole, world.acme)
    eve = world.client_as(world.eve, world.acme)
    bob = world.client_as(world.bob, world.acme)
    gina = world.client_as(world.gina, world.globex)
    moments: list[datetime] = []

    def step() -> None:
        world.clock.advance(minutes=1)
        moments.append(world.now)

    step()
    created = carole.post(
        "/api/knowledge-bases", json={"name": "Dossiers Atlas", "level": "standard"}
    )
    assert created.status_code == 201, created.text
    kb = created.json()["id"]
    members = f"/api/knowledge-bases/{kb}/members"
    step()
    assert (
        carole.post(members, json={"email": world.eve.email, "role": "reader"}).status_code == 201
    )
    step()
    assert carole.put(f"{members}/{world.eve.id}", json={"role": "editor"}).status_code == 200
    step()
    assert bob.post(members, json={"email": world.bob.email, "role": "reader"}).status_code == 201
    step()
    uploaded = upload(eve, kb, UPLOADED_NAME, UPLOADED_TEXT)
    assert uploaded.status_code == 201, uploaded.text
    document = uploaded.json()["id"]
    step()
    dangerous = files.exe(3)
    rejected = upload(eve, kb, REJECTED_NAME, dangerous)
    assert (rejected.status_code, rejected.json()["code"]) == (422, "file_type_mismatch")
    step()
    deleted = eve.delete(f"/api/knowledge-bases/{kb}/documents/{document}")
    assert deleted.status_code == 204, deleted.text
    step()
    level = carole.put(f"/api/knowledge-bases/{kb}/level", json={"level": "confidential"})
    assert level.status_code == 200, level.text
    step()
    refused = upload(bob, kb, REFUSED_NAME, files.pdf(5))
    assert (refused.status_code, refused.json()) == (403, PERMISSION_DENIED)
    # Globex, meanwhile: its own base and document, in its own log only.
    globex_base = gina.post("/api/knowledge-bases", json={"name": "Globex", "level": "standard"})
    assert globex_base.status_code == 201, globex_base.text
    globex_kb = globex_base.json()["id"]
    globex_document = upload(gina, globex_kb, GLOBEX_NAME, b"Tarifs Wombat.")
    assert globex_document.status_code == 201, globex_document.text

    response = read_log(world)

    base, doc = ("knowledge_base", kb), ("document", document)
    size = len(UPLOADED_TEXT)
    expected = [
        entry(
            world.carole,
            "knowledge_base.created",
            base,
            "success",
            moments[0],
            {"name": "Dossiers Atlas", "level": "standard"},
        ),
        entry(
            world.carole,
            "kb_member.added",
            base,
            "success",
            moments[1],
            {"user_id": str(world.eve.id), "role": "reader"},
            world.eve,
        ),
        entry(
            world.carole,
            "kb_member.role_changed",
            base,
            "success",
            moments[2],
            {"user_id": str(world.eve.id), "from_role": "reader", "to_role": "editor"},
            world.eve,
        ),
        entry(
            world.bob,
            "knowledge_base.admin_access",
            base,
            "success",
            moments[3],
            {"user_id": str(world.bob.id), "role": "reader"},
            world.bob,
        ),
        entry(
            world.eve,
            "document.uploaded",
            doc,
            "success",
            moments[4],
            {
                "document_id": document,
                "knowledge_base_id": kb,
                "media_type": "txt",
                "size_bytes": size,
            },
        ),
        entry(
            world.eve,
            "document.upload_rejected",
            base,
            "denied",
            moments[5],
            {
                "knowledge_base_id": kb,
                "reason": "file_type_mismatch",
                "media_type": "pdf",
                "size_bytes": len(dangerous),
            },
        ),
        entry(
            world.eve,
            "document.deleted",
            doc,
            "success",
            moments[6],
            {
                "document_id": document,
                "knowledge_base_id": kb,
                "media_type": "txt",
                "size_bytes": size,
            },
        ),
        entry(
            world.carole,
            "knowledge_base.level_changed",
            base,
            "success",
            moments[7],
            {"from_level": "standard", "to_level": "confidential"},
        ),
        entry(
            world.bob,
            "permission.denied",
            base,
            "denied",
            moments[8],
            {"permission": "kb:write", "knowledge_base_id": kb},
        ),
    ]
    items = response.json()["items"]
    assert [{k: v for k, v in item.items() if k != "id"} for item in reversed(items)] == expected
    assert response.json()["next_before_id"] is None
    for secret in AUDIT_SECRETS:
        assert secret not in response.text, secret
        assert secret not in repr(world.audit(world.acme)), secret
    assert globex_kb not in response.text and globex_document.json()["id"] not in response.text
    # Globex's own log has its entries (so the filter above had something to leave out), and
    # neither does it name its document.
    globex_log = world.audit(world.globex)
    assert [e["action"] for e in globex_log] == ["knowledge_base.created", "document.uploaded"]
    assert "Wombat" not in repr(globex_log)


# --- AC-81: the usage log of the RAG agent and of the direct search ---

QUESTION = "Quel est le préavis Tlaloc ?"
NEAR_NAME, NEAR_TEXT = "Contrat-Zorglub.pdf", "Préavis Ornithorynque de trois mois."
FAR_NAME, FAR_TEXT = "Annexe-Xylophage.pdf", "Pénalités Quetzalcoatl fixées en annexe."
USAGE_SECRETS = (
    "Tlaloc",
    "Zorglub",
    "Ornithorynque",
    "Xylophage",
    "Quetzalcoatl",
    "trois mois",
    "Trois mois",
    "Pénalités",
    "préavis",
)


def usage_items(response: httpx.Response, action: str) -> list[dict[str, Any]]:
    return [item for item in response.json()["items"] if item["action"] == action]


def test_usage_log_for_rag_and_search_without_content(kb_world: World) -> None:
    """AC-81 (FR-67): « Contrats » holds two indexed documents (recognizable names and texts).
    Eve asks the RAG agent (one passage given, `RAG_TOP_K` = 1), whose answer cites both
    documents: one citation kept, one removed; then she searches « Contrats » directly. Bob reads
    the usage log: for the run, Eve, the model, the base, one passage, the document it comes from,
    one citation kept and one removed; for the search, Eve, the base, two passages and both
    documents; spec 007 (FR-23): the passages found by the sense only, the words only, both. No
    entry holds the question, the answer, a passage's text or a document's name."""
    world = kb_world
    near = world.indexed_document(world.contrats, [NEAR_TEXT], name=NEAR_NAME)
    far = world.indexed_document(world.contrats, [FAR_TEXT], name=FAR_NAME)
    draft = f"Trois mois Tlaloc [{near.chunks[0].hex[:8]}], pénalités [{far.chunks[0].hex[:8]}]."
    models = FakeModels(by_model={CLAUDE: [draft]})
    eve = world.client_as(world.eve, world.acme, models=models, settings={"rag_top_k": 1})
    kb = str(world.contrats.id)

    asked = eve.post(
        "/api/agents/rag/invoke", json={"message": QUESTION, "knowledge_base_ids": [kb]}
    )
    assert asked.status_code == 200, asked.text
    [kept] = asked.json()["rag"]["citations"]
    given = kept["document_id"]  # the document of the only passage given to the model
    assert given in {str(near.id), str(far.id)}
    searched = eve.post(
        "/api/knowledge-bases/search", json={"query": QUESTION, "knowledge_base_ids": [kb]}
    )
    assert searched.status_code == 200, searched.text
    assert len(searched.json()["hits"]) == 2

    response = read_log(world)

    eve_actor = {"user_id": str(world.eve.id), "name": world.eve.name}
    [run] = usage_items(response, "agent.run")
    assert (run["actor"], run["target_type"], run["target_id"], run["outcome"]) == (
        eve_actor,
        "agent",
        "rag",
        "success",
    )
    assert run["details"] == {
        "model_id": CLAUDE,
        "provider": "anthropic",
        "mode": "invoke",
        "result": "completed",
        "knowledge_base_ids": kb,
        "partial_access": False,
        "passages": 1,
        "document_ids": given,
        "citations_kept": 1,
        "citations_removed": 1,
        "outcome": "answered",
        # Spec 007 (FR-23): « préavis » is a word of the question; only the near passage has it.
        "passages_sense_only": int(given == str(far.id)),
        "passages_words_only": 0,
        "passages_both": int(given == str(near.id)),
        # Spec 008: one call, whose fake model reports no tokens.
        "model_calls": 1,
        "input_tokens": None,
        "output_tokens": None,
        "second_search": False,
        "cost_micros": world.spending(world.acme)[world.eve.id],  # spec 013
    }
    [search] = usage_items(response, "knowledge_base.search")
    assert (search["actor"], search["outcome"]) == (eve_actor, "success")
    assert {k: v for k, v in search["details"].items() if k != "document_ids"} == {
        "knowledge_base_ids": kb,
        "passages": 2,
        "passages_sense_only": 1,
        "passages_words_only": 0,
        "passages_both": 1,
    }
    assert sorted(search["details"]["document_ids"].split(",")) == sorted(
        [str(near.id), str(far.id)]
    )
    for secret in USAGE_SECRETS:
        assert secret not in response.text, secret
        assert secret not in repr(world.audit(world.acme)), secret


def test_member_cannot_read_usage_log(kb_world: World) -> None:
    """AC-81: Carole, Member of Acme, asks for the log after a search of Eve: refused (403
    `permission_denied`, audited `permission.denied` with `audit:read`), nothing of the log in the
    answer, whatever the page asked."""
    world = kb_world
    world.indexed_document(world.contrats, [NEAR_TEXT], name=NEAR_NAME)
    eve = world.client_as(world.eve, world.acme)
    body = {"query": QUESTION, "knowledge_base_ids": [str(world.contrats.id)]}
    assert eve.post("/api/knowledge-bases/search", json=body).status_code == 200
    carole = world.client_as(world.carole, world.acme)
    before = world.audit(world.acme)

    answers = [carole.get(AUDIT), carole.get(AUDIT, params={"limit": 200, "before_id": 10_000})]

    for answer in answers:
        assert (answer.status_code, answer.json()) == (403, PERMISSION_DENIED)
        assert "knowledge_base.search" not in answer.text and str(world.eve.id) not in answer.text
    added = world.audit(world.acme)[len(before) :]
    assert [
        (e["actor_user_id"], e["action"], e["outcome"], e["target_id"], e["details"]) for e in added
    ] == [
        (
            world.carole.id,
            "permission.denied",
            "denied",
            str(world.acme),
            {"permission": "audit:read"},
        )
    ] * len(answers)


# --- T087 (review.md, UX 5): the person an entry is about, named like its author ---


def subjects_on(response: httpx.Response, target_id: str) -> list[tuple[str, Any]]:
    """(action, person concerned) of the entries on `target_id`, oldest first."""
    items = reversed(response.json()["items"])
    return [(item["action"], item["subject"]) for item in items if item["target_id"] == target_id]


def write_entry(world: World, action: str, kb: str, details: dict[str, Any]) -> None:
    """An entry of Acme's log written straight into the table (as `forge_app`, under Acme), by
    Bob, about base `kb`: for details no action of the application writes."""
    world.execute(
        world.acme,
        "INSERT INTO audit_events (organization_id, occurred_at, actor_user_id, action,"
        " target_type, target_id, outcome, details)"
        " VALUES (%s, %s, %s, %s, 'knowledge_base', %s, 'success', %s::jsonb)",
        world.acme,
        world.now,
        world.bob.id,
        action,
        kb,
        json.dumps(details),
    )


def test_audit_names_the_person_concerned(kb_world: World) -> None:
    """T087: an entry whose details designate a person (`user_id`) names them like its author:
    member added, role changed (made base Owner), removed, membership lost on leaving the
    organization, base left without Owner, base Owner designated by an Admin; and the
    organization's `member.removed` names its member. Eve, removed from Acme, stays named: she is
    an author of Acme's log (she renamed the base), which the author's name already shows."""
    world = kb_world
    carole = world.client_as(world.carole, world.acme)
    created = carole.post("/api/knowledge-bases", json={"name": "Atlas", "level": "standard"})
    assert created.status_code == 201, created.text
    kb = created.json()["id"]
    members = f"/api/knowledge-bases/{kb}/members"
    added = carole.post(members, json={"email": world.eve.email, "role": "reader"})
    assert added.status_code == 201, added.text
    assert carole.put(f"{members}/{world.eve.id}", json={"role": "owner"}).status_code == 200
    assert carole.delete(f"{members}/{world.carole.id}").status_code == 204
    eve = world.client_as(world.eve, world.acme)
    assert eve.patch(f"/api/knowledge-bases/{kb}", json={"name": "Atlas 2"}).status_code == 200
    bob = world.client_as(world.bob, world.acme)
    assert bob.delete(f"/api/organization/members/{world.eve.id}").status_code == 204
    designated = bob.post(members, json={"email": world.carole.email, "role": "owner"})
    assert designated.status_code == 201, designated.text

    response = read_log(world)

    assert subjects_on(response, kb) == [
        ("knowledge_base.created", None),
        ("kb_member.added", named(world.eve)),
        ("kb_member.role_changed", named(world.eve)),
        ("kb_member.removed", named(world.carole)),
        ("knowledge_base.renamed", None),
        ("kb_member.lost", named(world.eve)),
        ("knowledge_base.ownerless", named(world.eve)),
        ("knowledge_base.owner_designated", named(world.carole)),
    ]
    assert subjects_on(response, str(world.contrats.id)) == [("kb_member.lost", named(world.eve))]
    assert subjects_on(response, str(world.eve.id)) == [("member.removed", named(world.eve))]
    # The person concerned adds a name, never an address nor anything else.
    for item in response.json()["items"]:
        assert item["subject"] is None or set(item["subject"]) == {"user_id", "name"}
    assert world.eve.email not in response.text and world.carole.email not in response.text


def test_audit_unknown_person_keeps_their_id(kb_world: World) -> None:
    """T087: a person the log cannot name (an account that no longer exists) keeps their id
    alone; a `user_id` that is not an id designates no one (no error)."""
    world = kb_world
    kb = str(world.contrats.id)
    ghost = str(uuid.uuid4())
    write_entry(world, "kb_member.lost", kb, {"user_id": ghost, "role": "reader"})
    write_entry(world, "kb_member.lost", kb, {"user_id": "not-an-id", "role": "reader"})

    response = read_log(world)

    malformed, unknown = response.json()["items"][:2]
    assert (unknown["subject"], unknown["details"]) == (
        {"user_id": ghost, "name": None},
        {"user_id": ghost, "role": "reader"},
    )
    assert (malformed["subject"], malformed["details"]) == (
        None,
        {"user_id": "not-an-id", "role": "reader"},
    )


def test_audit_names_no_one_beyond_what_its_authors_show(kb_world: World) -> None:
    """T087: the log names a person concerned only if they are a member of the organization or
    an author of its log (whom the author's name already shows). Gina, Owner of Globex and an
    author of Globex's log, designated by an entry of Acme's log (written straight into the table:
    no action does it), keeps her id alone, while Eve (Acme) is named on the same page."""
    world = kb_world
    gina = world.client_as(world.gina, world.globex)
    assert gina.patch("/api/organization", json={"name": "Globex SA"}).status_code == 200
    assert world.gina.id in {row["actor_user_id"] for row in world.audit(world.globex)}
    kb = str(world.contrats.id)
    write_entry(world, "kb_member.added", kb, {"user_id": str(world.gina.id), "role": "reader"})
    write_entry(world, "kb_member.added", kb, {"user_id": str(world.eve.id), "role": "reader"})

    response = read_log(world)

    items = response.json()["items"]
    assert [item["subject"] for item in items[:2]] == [
        named(world.eve),
        {"user_id": str(world.gina.id), "name": None},
    ]
    assert world.gina.name not in response.text and world.gina.email not in response.text
    # Whoever is named as concerned is already visible as a member or as an author.
    visible = set(world.roles(world.acme)) | {
        row["actor_user_id"] for row in world.audit(world.acme)
    }
    for item in items:
        if item["subject"] is not None and item["subject"]["name"] is not None:
            assert uuid.UUID(item["subject"]["user_id"]) in visible


def test_document_entries_unchanged_and_name_no_one(kb_world: World) -> None:
    """T087 keeps FR-66: an entry about a document still holds its ids, type, size (and reason),
    designates no person and names no document."""
    world = kb_world
    carole = world.client_as(world.carole, world.acme)
    kb = str(world.contrats.id)
    uploaded = upload(carole, kb, UPLOADED_NAME, UPLOADED_TEXT)
    assert uploaded.status_code == 201, uploaded.text
    document = uploaded.json()["id"]
    dangerous = files.exe(3)
    assert upload(carole, kb, REJECTED_NAME, dangerous).status_code == 422
    assert carole.delete(f"/api/knowledge-bases/{kb}/documents/{document}").status_code == 204

    response = read_log(world)

    on_documents = [
        (item["action"], item["subject"], item["details"])
        for item in reversed(response.json()["items"])
        if item["action"].startswith("document.")
    ]
    size = len(UPLOADED_TEXT)
    doc = {"document_id": document, "knowledge_base_id": kb, "media_type": "txt"}
    assert on_documents == [
        ("document.uploaded", None, doc | {"size_bytes": size}),
        (
            "document.upload_rejected",
            None,
            {
                "knowledge_base_id": kb,
                "reason": "file_type_mismatch",
                "media_type": "pdf",
                "size_bytes": len(dangerous),
            },
        ),
        ("document.deleted", None, doc | {"size_bytes": size}),
    ]
    for secret in AUDIT_SECRETS:
        assert secret not in response.text, secret
