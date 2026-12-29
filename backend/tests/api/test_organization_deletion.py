"""Asking for the deletion of an organization, and taking it back (spec 030, FR-1 to FR-8, FR-16;
AC-1, 2, 5, 6, 7, 8)."""

from datetime import timedelta

import psycopg
import pytest

from tests.api.test_suspended_routes import DELETION, schedule
from tests.factories import World


def decisions(world: World) -> list[tuple[str, object]]:
    return [
        (e["action"], e["actor_user_id"])
        for e in world.audit(world.acme)
        if e["action"].startswith("organization.deletion")
    ]


def test_an_owner_alone_schedules(world: World) -> None:
    """AC-1."""
    for person in (world.bob, world.carole, world.dave):
        client = world.client_as(person, world.acme)
        for method in ("GET", "POST", "DELETE"):
            answer = client.request(method, DELETION, json={"name": "Acme"})
            assert (answer.status_code, answer.json()["code"]) == (403, "permission_denied")
    assert decisions(world) == []

    alice = world.client_as(world.alice, world.acme)
    answer = alice.post(DELETION, json={"name": "Acme"})
    due_at = world.now + timedelta(days=14)
    assert answer.json() == {
        "due_at": due_at.isoformat().replace("+00:00", "Z"),
        "can_cancel": True,
    }
    assert decisions(world) == [("organization.deletion_scheduled", world.alice.id)]
    # A second Owner who asks at the same moment: one decision, one entry.
    assert alice.post(DELETION, json={"name": "Acme"}).status_code == 409
    assert len(decisions(world)) == 1
    assert decisions(world) and world.audit(world.globex) == []


@pytest.mark.parametrize("name", ["acme", "Acme Corp", "Globex", "x"])
def test_the_exact_name(world: World, name: str) -> None:
    """AC-2: compared by the server."""
    alice = world.client_as(world.alice, world.acme)
    answer = alice.post(DELETION, json={"name": name})
    assert (answer.status_code, answer.json()["code"]) == (409, "organization_name_mismatch")
    assert alice.get("/api/organization").status_code == 200
    assert decisions(world) == []


def test_three_counts(kb_world: World) -> None:
    """AC-2: numbers, even of a base the Owner does not read, never of another organization; a
    file attached to a conversation is not told (017)."""
    world = kb_world
    world.document(world.contrats, "a.pdf")
    world.document(world.rh, "b.pdf")
    world.document(world.ventes, "c.pdf")
    answer = world.client_as(world.alice, world.acme).get(DELETION)
    assert answer.json() == {
        "due_at": (world.now + timedelta(days=14)).isoformat().replace("+00:00", "Z"),
        "members": 5,
        "knowledge_bases": 2,
        "documents": 2,
    }


def test_the_list_tells_the_date(world: World) -> None:
    """AC-5: to each member, and who may take it back."""
    world.add_member(world.globex, world.bob, "member")
    due_at = schedule(world).isoformat().replace("+00:00", "Z")
    for person, can_cancel in ((world.alice, True), (world.bob, False), (world.dave, False)):
        mine = world.client_as(person).get("/api/organizations").json()
        told = {o["name"]: o["deletion"] for o in mine}
        assert told["Acme"] == {"due_at": due_at, "can_cancel": can_cancel}
        assert told.get("Globex") is None
    assert "Acme" not in world.client_as(world.gina).get("/api/organizations").text


def test_a_member_leaves(world: World) -> None:
    """AC-5; the last Owner still cannot."""
    schedule(world)
    carole = world.client_as(world.carole, world.acme)
    assert carole.post("/api/organization/leave").status_code == 204
    assert carole.get("/api/organizations").json() == []
    alice = world.client_as(world.alice, world.acme)
    assert alice.post("/api/organization/leave").json()["code"] == "last_owner"


def test_invitations_end(world: World) -> None:
    """AC-6: revoked for good; one created at the same moment is neither shown nor accepted."""
    asked = world.add_invitation(world.acme, world.gina.email, "member", world.alice)
    gina = world.client_as(world.gina)
    assert len(gina.get("/api/invitations/mine").json()) == 1
    schedule(world)
    late = world.add_invitation(world.acme, world.gina.email, "member", world.alice)
    assert gina.get("/api/invitations/mine").json() == []
    for invitation in (asked, late):
        for answer in ("accept", "decline"):
            assert gina.post(f"/api/invitations/{invitation}/{answer}").status_code == 404
    assert world.role_of(world.acme, world.gina) is None
    (entry,) = [e for e in world.audit(world.acme) if e["action"].endswith("deletion_scheduled")]
    assert entry["details"]["invitations"] == 1

    assert world.client_as(world.alice, world.acme).delete(DELETION).status_code == 204
    revoked = world.invitation(world.acme, asked)
    assert revoked is not None and revoked["status"] == "revoked"


def test_cancelling_brings_all_back(world: World) -> None:
    """AC-7: by any Owner, and nobody else; everything answers as before."""
    world.add_member(world.acme, world.gina, "owner")
    before = world.client_as(world.dave, world.acme).get("/api/organization").json()
    schedule(world)
    bob = world.client_as(world.bob, world.acme)
    assert bob.delete(DELETION).json()["code"] == "permission_denied"
    gina = world.client_as(world.gina, world.acme)
    assert gina.delete(DELETION).status_code == 204
    assert world.client_as(world.dave, world.acme).get("/api/organization").json() == before
    assert gina.get("/api/organizations").json()[0]["deletion"] is None
    assert decisions(world) == [
        ("organization.deletion_scheduled", world.alice.id),
        ("organization.deletion_cancelled", world.gina.id),
    ]
    again = gina.delete(DELETION)
    assert (again.status_code, again.json()["code"]) == (409, "deletion_not_scheduled")


def test_an_erasure_begun_is_never_taken_back(world: World, pg_owner: psycopg.Connection) -> None:
    """AC-8: whatever the clocks say."""
    schedule(world)
    pg_owner.execute("SET ROLE forge_eraser")
    pg_owner.execute(
        "UPDATE organizations SET deletion_started_at = %s WHERE id = %s", (world.now, world.acme)
    )
    pg_owner.commit()
    answer = world.client_as(world.alice, world.acme).delete(DELETION)
    assert (answer.status_code, answer.json()["code"]) == (404, "organization_not_found")
    assert [a for a, _ in decisions(world)] == ["organization.deletion_scheduled"]
