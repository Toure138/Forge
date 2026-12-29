"""No name in the logs nor in the audit log when an organization is deleted (spec 030; AC-12)."""

import logging

import pytest

from tests.api.test_drive_connection import logged_by_the_platform
from tests.api.test_suspended_routes import DELETION, schedule
from tests.factories import World

NAME = "ZebraOrganization"


def test_no_name_is_logged(world: World, caplog: pytest.LogCaptureFixture) -> None:
    world.execute(world.acme, "UPDATE organizations SET name = %s WHERE id = %s", NAME, world.acme)
    invited = "lynx-invited@example.test"
    world.add_invitation(world.acme, invited, "member", world.alice)
    caplog.set_level(logging.DEBUG)
    alice = world.client_as(world.alice, world.acme)
    assert alice.get(DELETION).status_code == 200
    typed = "GiraffeTypedName"
    assert alice.post(DELETION, json={"name": typed}).status_code == 409
    schedule(world)
    assert alice.get("/api/organization").status_code == 409
    assert world.client_as(world.bob, world.acme).delete(DELETION).status_code == 403
    assert alice.delete(DELETION).status_code == 204

    said = logged_by_the_platform(caplog)
    entries = [e for e in world.audit(world.acme) if e["action"].startswith("organization.del")]
    assert [set(e["details"]) for e in entries] == [{"due_at", "invitations"}, set()]
    for secret in (NAME, typed, invited, world.alice.email):
        assert secret not in said + str(entries)
