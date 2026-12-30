"""What an organization allows of the sending of emails, via the API (spec 041, T003, AC-10)."""

from tests.factories import World

SETTING = "/api/organization/mail-sending"
OFF = {
    "mode": "off",
    "domain": None,
    "batch_limit": 30,
    "person_limit": 50,
    "organization_limit": 200,
}
ACTION = "organization.mail_sending_changed"


def test_setting_permissions_audit_and_isolation(world: World) -> None:
    alice = world.client_as(world.alice, world.acme)
    bob = world.client_as(world.bob, world.acme)
    carole = world.client_as(world.carole, world.acme)
    gina = world.client_as(world.gina, world.globex)
    assert alice.get(SETTING).json() == OFF
    assert carole.get("/api/organization").json()["mail_sending"] == "off"
    for wrong in (
        {"mode": "on"},
        {"mode": "domain"},  # which one?
        {"domain": "acme"},
        {"domain": "acme.example/x"},
        {"domain": "carole@acme.example"},
        {"batch_limit": 31},
        {"person_limit": 51},
        {"organization_limit": 201},
        {"batch_limit": 0},
        {"other": True},
    ):
        assert alice.put(SETTING, json=OFF | wrong).status_code == 422, wrong
    for call in (carole.get(SETTING), carole.put(SETTING, json=OFF | {"mode": "any"})):
        assert (call.status_code, call.json()["code"]) == (403, "permission_denied")
    domain = OFF | {"mode": "domain", "domain": "acme.example", "batch_limit": 5}
    assert alice.put(SETTING, json=domain | {"domain": " @Acme.Example "}).json() == domain
    assert alice.put(SETTING, json=domain).json() == domain  # nothing new, nothing written
    assert carole.get("/api/organization").json()["mail_sending"] == "domain"
    assert bob.put(SETTING, json=OFF | {"mode": "any"}).json() == OFF | {"mode": "any"}
    assert gina.get(SETTING).json() == OFF

    limits = {"batch_limit": 30, "person_limit": 50, "organization_limit": 200}
    assert [
        (e["actor_user_id"], e["details"]) for e in world.audit(world.acme) if e["action"] == ACTION
    ] == [
        (world.alice.id, limits | {"before": "off", "after": "domain", "batch_limit": 5}),
        (world.bob.id, limits | {"before": "domain", "after": "any"}),
    ]
    assert not [e for e in world.audit(world.globex) if e["action"] == ACTION]
