"""AC-47 (FR-37): an id from another organization gets exactly the answer of an id that does not
exist, and changes nothing there."""

import uuid
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from tests.factories import SeededFile, World
from tests.fakes.drive import FakeDrive

NOT_FOUND = {"code": "not_found", "message": "Not found."}

Operation = Callable[[TestClient, uuid.UUID], httpx.Response]
OPERATIONS: dict[str, tuple[str, Operation]] = {
    "patch_member": (
        "member",
        lambda c, target: c.patch(f"/api/organization/members/{target}", json={"role": "guest"}),
    ),
    "delete_member": (
        "member",
        lambda c, target: c.delete(f"/api/organization/members/{target}"),
    ),
    "member_spending_limit": (  # spec 013
        "member",
        lambda c, target: c.put(
            f"/api/organization/members/{target}/spending-limit", json={"limit_usd": 5}
        ),
    ),
    "revoke_invitation": (
        "invitation",
        lambda c, target: c.delete(f"/api/organization/invitations/{target}"),
    ),
}


def snapshot(response: httpx.Response) -> tuple[int, list[tuple[str, str]], bytes]:
    return response.status_code, list(response.headers.multi_items()), response.content


def globex_state(world: World) -> dict[str, Any]:
    org = world.globex
    return {
        "memberships": world.query(
            org, "SELECT * FROM memberships WHERE organization_id = %s ORDER BY user_id", org
        ),
        "invitations": world.query(
            org, "SELECT * FROM invitations WHERE organization_id = %s ORDER BY id", org
        ),
        "audit": world.audit(org),
    }


@pytest.mark.parametrize("actor", ["bob", "alice"], ids=["admin", "owner"])
@pytest.mark.parametrize("operation", list(OPERATIONS))
def test_foreign_ids_look_like_missing_ids(world: World, operation: str, actor: str) -> None:
    """An Admin (and an Owner) of Acme aims at a member or an invitation of Globex: status,
    headers and body are those of a random uuid; nothing changes in Globex, nothing is written in
    Acme's audit log either."""
    hugo = world.add_person("hugo", "Hugo Faure", "hugo@globex.example")
    world.add_member(world.globex, hugo, "member")
    invitation = world.add_invitation(world.globex, "ivy@globex.example", "member", world.gina)
    kind, call = OPERATIONS[operation]
    foreign_id = hugo.id if kind == "member" else invitation
    globex_before = globex_state(world)
    acme_audit_before = world.audit(world.acme)
    client = world.client_as(world.people[actor], world.acme)

    foreign = call(client, foreign_id)
    missing = call(client, uuid.uuid4())

    assert foreign.status_code == 404
    assert foreign.json() == NOT_FOUND
    assert snapshot(foreign) == snapshot(missing)
    assert globex_state(world) == globex_before
    assert world.audit(world.acme) == acme_audit_before


# --- spec 006 ---

# operation → (method, path after the base; `{id}`: the mount, or the document)
DRIVE_OPERATIONS = {
    "lire": ("GET", "/drive-mounts"),
    "fichiers": ("GET", "/drive-mounts/{id}/files"),
    "resynchroniser": ("POST", "/drive-mounts/{id}/sync"),
    "reprendre": ("POST", "/drive-mounts/{id}/takeover"),
    "debrancher": ("DELETE", "/drive-mounts/{id}"),
    "lien": ("GET", "/documents/{id}/drive-link"),
    "original": ("GET", "/documents/{id}/original"),
    "supprimer": ("DELETE", "/documents/{id}"),
}


@pytest.mark.parametrize("operation", list(DRIVE_OPERATIONS))
def test_drive_ids_of_another_org_look_nonexistent(
    drive_world: World, fake_drive: FakeDrive, operation: str
) -> None:
    """AC-54 (FR-53): Gina, Owner of Globex and of « Ventes », connected, and to whom the very
    file is shared in Drive, uses the identifiers of a mount and of a Drive document of Acme:
    through her own base or through Acme's, the answer is that of random identifiers; nothing
    changes, nothing is audited in Acme, and Google is asked nothing."""
    world, item = drive_world, drive_world.drive.framework_contract
    fake_drive.share(item.id, user=world.gina.email)
    for person in (world.carole, world.gina):
        world.connect_drive(person)
    mount = world.mount(world.contrats, world.drive.shared_folder, world.carole)
    (seeded,) = world.seed_drive_documents(mount, SeededFile(item.name, file=item))
    method, suffix = DRIVE_OPERATIONS[operation]
    target = seeded.document_id if "/documents/" in suffix else mount.id
    rows = [
        world.query(world.acme, f"SELECT * FROM {table} ORDER BY id")
        for table in ("drive_mounts", "drive_items", "documents")
    ]
    audits = world.audit(world.acme), world.audit(world.globex)
    fake_drive.clear_requests()
    gina = world.client_as(world.gina, world.globex)

    def call(base: uuid.UUID, identifier: uuid.UUID | None) -> httpx.Response:
        path = f"/api/knowledge-bases/{base}{suffix.format(id=identifier)}"
        return gina.request(method, path)

    through_acme = call(world.contrats.id, target)
    assert through_acme.status_code == 404
    assert snapshot(through_acme) == snapshot(call(uuid.uuid4(), uuid.uuid4()))
    if operation != "lire":  # no identifier but the base's
        through_hers = call(world.ventes.id, target)
        assert through_hers.status_code == 404
        assert snapshot(through_hers) == snapshot(call(world.ventes.id, uuid.uuid4()))
    assert rows == [
        world.query(world.acme, f"SELECT * FROM {table} ORDER BY id")
        for table in ("drive_mounts", "drive_items", "documents")
    ]
    assert (world.audit(world.acme), world.audit(world.globex)) == audits
    assert fake_drive.requests == []


# --- spec 020 ---

# operation → (method, path after the workflow, body)
SHARING_OPERATIONS: dict[str, tuple[str, str, Any]] = {
    "partager_avec_tous": ("PUT", "/sharing", {"shared_with_organization": True}),
    "partager": ("POST", "/shares", {"email": "bob@acme.example"}),
    "retirer": ("DELETE", "/shares/{user_id}", None),
    "supprimer": ("DELETE", "", None),
    "designer": ("PUT", "/owner", None),  # the body names the person
    "modeles": ("GET", "/models", None),
}


@pytest.mark.parametrize("operation", list(SHARING_OPERATIONS))
def test_workflows_of_another_org_look_nonexistent(kb_world: World, operation: str) -> None:
    """Spec 020 (FR-6): Alice, Owner of Acme, aims at a workflow of Globex shared with all of it:
    the answer of a random identifier. On a workflow of her own, someone of Globex answers as
    someone who does not exist. Nothing changes nor is audited, on either side."""
    world = kb_world
    world.add_member(world.globex, world.eve, "member")
    theirs = world.workflow(
        world.gina, [world.ventes], shared_with=[world.eve], shared_with_organization=True
    )
    hers = world.workflow(world.alice, [world.contrats])
    method, suffix, sent = SHARING_OPERATIONS[operation]
    alice = world.client_as(world.alice, world.acme)

    def state() -> list[Any]:
        rows = [world.workflow_row(workflow) for workflow in (theirs, hers)]
        return [*rows, world.audit(world.acme), world.audit(world.globex)]

    def call(
        workflow: uuid.UUID, user_id: uuid.UUID = world.eve.id, sent: Any = sent
    ) -> httpx.Response:
        path = f"/api/workflows/{workflow}{suffix.format(user_id=user_id)}"
        if operation == "designer":
            sent = {"user_id": str(user_id)}
        return alice.request(method, path, json=sent)

    before = state()
    foreign = call(theirs.id)
    assert (foreign.status_code, foreign.json()) == (404, NOT_FOUND)
    assert snapshot(foreign) == snapshot(call(uuid.uuid4()))
    if operation in ("retirer", "designer"):
        answers = [call(hers.id, user_id) for user_id in (world.gina.id, uuid.uuid4())]
    elif operation == "partager":
        people = (world.gina.email, "personne@inconnu.example")
        answers = [call(hers.id, sent={"email": email}) for email in people]
    else:
        answers = []
    refusals = {"retirer": [404] * 2, "partager": [422] * 2, "designer": [422] * 2}
    assert [a.status_code for a in answers] == refusals.get(operation, [])
    assert len({repr(snapshot(answer)) for answer in answers}) <= 1
    assert state() == before
