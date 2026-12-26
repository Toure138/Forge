"""The organization's setting of the sending to Google (spec 022, T014; plan P6; FR-14, AC-9).

`PUT /api/organization/result-export` (`results:manage_export`: Owner and Admin) allows or stops
the sending for the whole organization, and logs `organization.result_export_changed` with its new
value only. Sending is allowed by default. Another organization is never touched. Stopped, a
sending is refused before Google is asked, and the interface hides the buttons
(`ActiveOrganization.result_export_enabled`).
"""

from tests.api.result_exports import (
    RUNS,
    authorize_export,
    code_of,
    creation_requests,
    final,
    finished_run,
    sending,
)
from tests.factories import World

SETTING = "/api/organization/result-export"


def changes(world: World, org: object) -> list[dict[str, object]]:
    return [
        {"outcome": e["outcome"], "actor": e["actor_user_id"], **e["details"]}
        for e in world.audit(org)  # type: ignore[arg-type]
        if e["action"] == "organization.result_export_changed"
    ]


def test_admin_stops_member_refused_other_organization_untouched(drive_world: World) -> None:
    """AC-9: allowed by default; Bob (Admin) stops it for Acme, Carole's sending is then refused
    without a call to Google, and Globex is not touched; Carole (Member) may not change it; the
    change is logged with its value, and nothing else."""
    world = drive_world
    carole = world.client_as(world.carole, world.acme)
    bob = world.client_as(world.bob, world.acme)
    gina = world.client_as(world.gina, world.globex)
    assert carole.get("/api/organization").json()["result_export_enabled"] is True
    assert gina.get("/api/organization").json()["result_export_enabled"] is True

    refused = carole.put(SETTING, json={"enabled": False})
    assert code_of(refused) == (403, "permission_denied")

    stopped = bob.put(SETTING, json={"enabled": False})
    assert stopped.status_code == 200, stopped.text
    assert stopped.json()["result_export_enabled"] is False
    assert stopped.json()["id"] == str(world.acme)
    assert carole.get("/api/organization").json()["result_export_enabled"] is False
    assert gina.get("/api/organization").json()["result_export_enabled"] is True

    authorize_export(world, world.carole)
    run = finished_run(world, world.carole, [world.contrats])
    response = carole.post(f"{RUNS}/{run.id}/exports", json=sending(final(run)))
    assert code_of(response) == (403, "result_export_disabled")
    check = carole.get(f"{RUNS}/{run.id}/exports/check").json()
    assert (check["allowed"], check["reason"]) == (False, "result_export_disabled")
    assert creation_requests(world) == []

    assert bob.put(SETTING, json={"enabled": True}).json()["result_export_enabled"] is True
    assert carole.post(f"{RUNS}/{run.id}/exports", json=sending(final(run))).status_code == 201

    assert changes(world, world.acme) == [
        {"outcome": "success", "actor": world.bob.id, "enabled": False},
        {"outcome": "success", "actor": world.bob.id, "enabled": True},
    ]
    assert changes(world, world.globex) == []
    denied = [e for e in world.audit(world.acme) if e["action"] == "permission.denied"]
    assert [e["details"] for e in denied] == [{"permission": "results:manage_export"}]


def test_owner_may_change_it_and_body_is_closed(drive_world: World) -> None:
    world = drive_world
    alice = world.client_as(world.alice, world.acme)
    dave = world.client_as(world.dave, world.acme)
    assert code_of(dave.put(SETTING, json={"enabled": False})) == (403, "permission_denied")
    assert alice.put(SETTING, json={"enabled": False, "other": 1}).status_code == 422
    assert alice.put(SETTING, json={"enabled": "non"}).status_code == 422
    assert alice.put(SETTING, json={"enabled": False}).status_code == 200
    rows = world.query(
        world.acme, "SELECT result_export_enabled FROM organizations WHERE id = %s", world.acme
    )
    assert rows == [{"result_export_enabled": False}]
