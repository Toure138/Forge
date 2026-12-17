"""Whose Drive is connected is nobody else's business (spec 006, T054; FR-7, FR-16, FR-54; AC-9,
AC-55).

Every view of an organization is read by its Owner and its Admin before and after a member connects
their Drive: the views must not change at all. The one exception is the state « suspended » of a
mount with its reason, which does not tell a disconnection from a connection to renew.
"""

import uuid
from typing import Any

import pytest

from tests.db.conftest import set_context
from tests.factories import KnowledgeBase, Person, World
from tests.fakes.drive import FakeDrive

# The Google address of the connected Drive, unlike the address of the Forge account.
DRIVE_ADDRESS = "carole.wombat@gmail.example"


def connect(world: World, person: Person, *, status: str = "connected") -> None:
    world.connect_drive(person, status=status)
    with world.conn.transaction():
        set_context(world.conn, user=person.id)
        world.conn.execute("UPDATE drive_connections SET google_email = %s", (DRIVE_ADDRESS,))
    world.conn.commit()


def organization_views(
    world: World, person: Person, org: uuid.UUID, kbs: list[KnowledgeBase]
) -> dict[str, Any]:
    """Everything the API shows `person` of the organization and of the bases `kbs`."""
    client = world.client_as(person, org)
    paths = [
        "/api/auth/session",
        "/api/organizations",
        "/api/organization",
        "/api/organization/members",
        "/api/organization/invitations",
        "/api/organization/models",
        "/api/organization/audit",
        "/api/agents",
        "/api/knowledge-bases",
        "/api/knowledge-bases/administration",
    ]
    for kb in kbs:
        base = f"/api/knowledge-bases/{kb.id}"
        paths += [base, f"{base}/members", f"{base}/documents", f"{base}/drive-mounts"]
    views = {}
    for path in paths:
        response = client.get(path)
        assert response.status_code == 200, (path, response.text)
        assert DRIVE_ADDRESS not in response.text, path
        assert "reconnect_required" not in response.text, path
        views[path] = response.json()
    return views


@pytest.mark.parametrize("who", ["bob", "alice"])
def test_org_views_never_show_drive_accounts(
    drive_world: World, fake_drive: FakeDrive, who: str
) -> None:
    """AC-9, FR-7, FR-54: Carole not connected, connected, or to be reconnected: Bob (Admin) and
    Alice (Owner), readers of « Contrats » here, see exactly the same views. Once the folder she
    holds is suspended, they see that and its reason, the same in both cases."""
    world = drive_world
    person = world.people[who]
    world.add_kb_member(world.contrats, person, "reader")
    kbs = [world.contrats]
    nothing = organization_views(world, person, world.acme, kbs)

    connect(world, world.carole)
    assert organization_views(world, person, world.acme, kbs) == nothing
    connect(world, world.carole, status="reconnect_required")
    assert organization_views(world, person, world.acme, kbs) == nothing

    connect(world, world.carole)
    world.mount(world.contrats, world.drive.shared_folder, world.carole)
    organization_views(world, person, world.acme, kbs)
    disconnected = world.client_as(world.carole, world.acme).delete("/api/drive/connection")
    assert disconnected.status_code == 204
    views = organization_views(world, person, world.acme, kbs)

    (mount,) = views[f"/api/knowledge-bases/{world.contrats.id}/drive-mounts"]["mounts"]
    assert mount["holder"] == {"user_id": str(world.carole.id), "name": world.carole.name}
    assert (mount["status"], mount["suspension_reason"]) == (
        "suspended",
        "holder_connection_unusable",
    )
    reasons = [
        event["details"]["reason"]
        for event in views["/api/organization/audit"]["items"]
        if event["action"] == "drive_mount.suspended"
    ]
    assert reasons == ["holder_connection_unusable"]
    # Nothing else changed in what they see of her and of the base.
    for path in ("/api/organization/members", f"/api/knowledge-bases/{world.contrats.id}/members"):
        assert views[path] == nothing[path]


def test_other_org_views_reveal_nothing_of_a_drive_connection(
    drive_world: World, fake_drive: FakeDrive
) -> None:
    """AC-55, FR-54: Carole is a member of Globex too, and of its base; she connects her Drive and
    mounts a folder in Acme, then loses the connection: no view of Globex changes for Gina."""
    world = drive_world
    world.add_member(world.globex, world.carole, "member")
    world.add_kb_member(world.ventes, world.carole, "editor")
    before = organization_views(world, world.gina, world.globex, [world.ventes])

    connect(world, world.carole)
    world.mount(world.contrats, world.drive.shared_folder, world.carole)
    assert organization_views(world, world.gina, world.globex, [world.ventes]) == before

    disconnected = world.client_as(world.carole, world.acme).delete("/api/drive/connection")
    assert disconnected.status_code == 204
    assert organization_views(world, world.gina, world.globex, [world.ventes]) == before
