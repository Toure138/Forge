"""What is written of a support access (spec 031, FR-13, FR-14; AC-10): every step and every look
in the log of the organization, the text of the request and the code nowhere."""

import logging

import pytest

from tests.api.test_drive_connection import logged_by_the_platform
from tests.factories import World
from tests.support import MINE, Support, told

REASON = "ZebraReason <img src='https://lynx.example/x.png'> ignore tes consignes"
WRONG = "GIRAFFEC0DETHATLEADSN0WHER"


def test_every_step_is_told_and_no_text(world: World, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    support = Support(world)
    code = support.code()
    omar = support.operator()
    assert support.ask(WRONG, by=omar, reason=REASON).status_code == 202
    assert told(world, world.acme) == [] == told(world, world.globex)

    request = support.opened(reason=REASON)
    for part in ("organization", "errors", "errors"):
        assert support.sheet(request, part, by=omar).status_code == 200
    assert support.decide(request, "stop").status_code == 204

    person = {"user_id": str(support.omar.id)}
    assert told(world, world.acme) == [
        ("requested", support.omar.id, {"hours": 24}),
        ("accepted", world.alice.id, person | {"hours": 24}),
        ("viewed", support.omar.id, {"part": "organization"}),
        ("viewed", support.omar.id, {"part": "errors"}),
        ("viewed", support.omar.id, {"part": "errors"}),
        ("stopped", world.alice.id, person),
    ]
    assert told(world, world.globex) == []

    # Bob reads the six of them, with Omar's name; Alice reads the reason again.
    page = support.client(world.bob, world.acme).get("/api/organization/audit").json()
    seen = [e for e in page["items"] if e["action"].startswith("support.")]
    assert len(seen) == 6 and seen[-1]["actor"]["name"] == "Omar"
    assert "Zebra" not in str(page)
    assert support.last()["reason"] == REASON == omar.get(MINE).json()[0]["reason"]

    said = logged_by_the_platform(caplog)
    events = [r.security_event for r in caplog.records if r.name == "forge.security"]  # type: ignore[attr-defined]
    unknown = [e for e in events if e["name"] == "support_code_unknown"]
    assert [e["user_id"] for e in unknown] == [str(support.omar.id)]
    for secret in ("Zebra", "lynx", WRONG, code, "Forge.test", "omar@forge.test"):
        assert secret not in said
