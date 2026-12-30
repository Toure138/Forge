"""Organization-level calendar access setting, via the API (spec 029, T003).
Apart from that of the mail."""

from tests.factories import World

SETTING = "/api/organization/calendar-access"


def test_setting_permissions_audit_and_isolation(world: World) -> None:
    alice = world.client_as(world.alice, world.acme)
    bob = world.client_as(world.bob, world.acme)
    carole = world.client_as(world.carole, world.acme)
    gina = world.client_as(world.gina, world.globex)
    assert carole.get("/api/organization").json()["calendar_access"] == "off"
    assert gina.get("/api/organization").json()["calendar_access"] == "off"
    for wrong in ({"mode": "on"}, {"mode": "off", "other": True}):
        assert alice.put(SETTING, json=wrong).status_code == 422
    refused = carole.put(SETTING, json={"mode": "standard"})
    assert (refused.status_code, refused.json()["code"]) == (403, "permission_denied")
    assert alice.put(SETTING, json={"mode": "standard"}).json()["calendar_access"] == "standard"
    assert carole.get("/api/organization").json()["calendar_access"] == "standard"
    assert (
        bob.put(SETTING, json={"mode": "confidential"}).json()["calendar_access"] == "confidential"
    )
    seen = carole.get("/api/organization").json()
    assert (seen["calendar_access"], seen["mail_access"]) == ("confidential", "off")
    assert gina.get("/api/organization").json()["calendar_access"] == "off"
    assert alice.put(SETTING, json={"mode": "off"}).json()["calendar_access"] == "off"
    entries = [
        e for e in world.audit(world.acme) if e["action"] == "organization.calendar_access_changed"
    ]
    assert [(e["actor_user_id"], e["details"]) for e in entries] == [
        (alice_id, {"before": before, "after": after})
        for alice_id, before, after in (
            (world.alice.id, "off", "standard"),
            (world.bob.id, "standard", "confidential"),
            (world.alice.id, "confidential", "off"),
        )
    ]
    assert not [
        e
        for e in world.audit(world.globex)
        if e["action"] == "organization.calendar_access_changed"
    ]
    assert [
        e["details"] for e in world.audit(world.acme) if e["action"] == "permission.denied"
    ] == [{"permission": "calendar:manage"}]
