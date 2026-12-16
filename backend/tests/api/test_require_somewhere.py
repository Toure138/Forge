"""`require_somewhere`: a permission held in at least one of the user's organizations, whatever
the active one (spec 006, T002; plan P15, precision 9; FR-1, FR-55; socle of AC-5).

The Drive routes arrive in T023: the route below is synthetic, mounted on a test application, and
answers with the user the gate let through.
"""

import logging
import uuid
from collections.abc import Callable, Iterator
from typing import Annotated, Any

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

from app.auth.dependencies import Principal
from app.auth.sessions import SESSION_COOKIE
from app.core import authz
from tests.conftest import client_for, create_test_app
from tests.factories import CSRF_HEADER, ORG_HEADER, Person, World

PERMISSION_DENIED = {"code": "permission_denied", "message": "Permission denied."}


def gate_router() -> APIRouter:
    router = APIRouter(prefix="/test-drive")

    @router.post("/connect")
    async def connect(
        principal: Annotated[Principal, authz.require_somewhere("drive:connect")],
    ) -> dict[str, Any]:
        return {"user_id": str(principal.user_id)}

    return router


@pytest.fixture
def gate(world: World) -> Iterator[Callable[[Person, uuid.UUID | None], TestClient]]:
    """`gate(person, org)`: `person`'s browser, active organization `org` (or none), on an
    application with the synthetic route (one application per call, like `world.client_as`)."""
    clients: list[TestClient] = []

    def _make(person: Person, org: uuid.UUID | None) -> TestClient:
        app: FastAPI = create_test_app(world.clock, world.fake_google)
        app.include_router(gate_router(), prefix="/api")
        client = client_for(app)
        client.__enter__()
        clients.append(client)
        client.cookies.set(SESSION_COOKIE, person.session_token)
        client.headers[CSRF_HEADER] = person.csrf_token
        if org is not None:
            client.headers[ORG_HEADER] = str(org)
        return client

    yield _make
    for client in clients:
        client.__exit__(None, None, None)


def security_events(caplog: pytest.LogCaptureFixture) -> list[dict[str, Any]]:
    return [
        r.security_event  # type: ignore[attr-defined]
        for r in caplog.records
        if r.name == "forge.security"
    ]


@pytest.mark.parametrize("active", ["globex", "acme", "none"])
def test_permission_in_any_organization_is_enough(
    world: World,
    gate: Callable[[Person, uuid.UUID | None], TestClient],
    active: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Precision 9: Carole, Member of Acme and Guest of Globex, may connect her Drive whatever
    the active organization (Globex, where she is a Guest, included), and nothing is logged."""
    world.add_member(world.globex, world.carole, "guest")
    org = {"globex": world.globex, "acme": world.acme, "none": None}[active]
    caplog.set_level(logging.INFO, logger="forge.security")

    response = gate(world.carole, org).post("/api/test-drive/connect")

    assert response.status_code == 200, response.text
    assert response.json() == {"user_id": str(world.carole.id)}
    assert security_events(caplog) == []


def test_guest_everywhere_is_refused_and_logged(
    world: World,
    gate: Callable[[Person, uuid.UUID | None], TestClient],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """AC-5 (socle): Dave, Guest of Acme and of nowhere else, is refused with 403
    `permission_denied`; the refusal goes to the platform log (`drive_connect_denied`, his id
    only: no token, no CSRF, no email), not to an organization's audit log."""
    caplog.set_level(logging.INFO)
    audit_before = world.audit(world.acme)

    response = gate(world.dave, world.acme).post("/api/test-drive/connect")

    assert response.status_code == 403
    assert response.json() == PERMISSION_DENIED
    assert security_events(caplog) == [
        {
            "name": "drive_connect_denied",
            "user_id": str(world.dave.id),
            "organization_id": None,
            "reason": None,
        }
    ]
    assert world.audit(world.acme) == audit_before
    secrets = [world.dave.session_token, world.dave.csrf_token, world.dave.email]
    for record in caplog.records:
        text = f"{record.getMessage()} {record.__dict__!r}"
        assert [secret for secret in secrets if secret in text] == [], record.name


def test_user_without_organization_is_refused(
    world: World,
    gate: Callable[[Person, uuid.UUID | None], TestClient],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """No membership at all: the same refusal as a Guest everywhere."""
    caplog.set_level(logging.INFO, logger="forge.security")
    frank = world.add_person("frank", "Frank", "frank@example.com")

    response = gate(frank, None).post("/api/test-drive/connect")

    assert response.status_code == 403
    assert response.json() == PERMISSION_DENIED
    assert [event["name"] for event in security_events(caplog)] == ["drive_connect_denied"]


def test_csrf_and_session_come_first(
    world: World, gate: Callable[[Person, uuid.UUID | None], TestClient]
) -> None:
    """The gate needs a valid session (401) and, on an unsafe method, the CSRF token (403
    `csrf_failed`) before it reads anything."""
    client = gate(world.carole, world.acme)
    del client.headers[CSRF_HEADER]
    assert client.post("/api/test-drive/connect").json()["code"] == "csrf_failed"

    anonymous = gate(world.carole, world.acme)
    anonymous.cookies.clear()
    assert anonymous.post("/api/test-drive/connect").status_code == 401
