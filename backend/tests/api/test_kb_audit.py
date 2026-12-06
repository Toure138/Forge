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
) -> dict[str, Any]:
    """An item of `AuditPage`: author, action, target, result, date, details."""
    target_type, target_id = target
    return {
        "occurred_at": stamp(at),
        "actor": {"user_id": str(person.id), "name": person.name},
        "action": action,
        "target_type": target_type,
        "target_id": target_id,
        "outcome": outcome,
        "details": details,
    }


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
        ),
        entry(
            world.carole,
            "kb_member.role_changed",
            base,
            "success",
            moments[2],
            {"user_id": str(world.eve.id), "from_role": "reader", "to_role": "editor"},
        ),
        entry(
            world.bob,
            "knowledge_base.admin_access",
            base,
            "success",
            moments[3],
            {"user_id": str(world.bob.id), "role": "reader"},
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
    documents. No entry holds the question, the answer, a passage's text or a document's name."""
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
    }
    [search] = usage_items(response, "knowledge_base.search")
    assert (search["actor"], search["outcome"]) == (eve_actor, "success")
    assert {k: v for k, v in search["details"].items() if k != "document_ids"} == {
        "knowledge_base_ids": kb,
        "passages": 2,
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
