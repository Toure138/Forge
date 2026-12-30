"""Who may open the calculations of a Mission, and until when (spec 035, T018; FR-16, FR-17; AC-9;
constitution X and XI)."""

import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.api.analyst import GEMINI, allow, leave
from tests.api.calculations import SALES, Sales
from tests.api.missions import code, desk_of
from tests.conftest import settings_for_tests
from tests.factories import World

NOT_FOUND = (404, "conversation_not_found")
GONE = (409, "calculation_unavailable")


def attempts(client: TestClient, mission: Any) -> list[tuple[int, str]]:
    path = f"/api/missions/{mission}"
    return [
        code(client.get(f"{path}/{rest}"))
        for rest in ("calculations/2", "calculations/2/rows/0", "workbook")
    ]


def test_the_calculations_of_another_person_look_missing(kb_world: World) -> None:
    """AC-9: Bob, an administrator, Alice, who reads the same base, and Gina, of another
    organization, get the answer of a Mission that does not exist."""
    world = kb_world
    allow(world, GEMINI, org=world.globex)
    world.add_kb_member(world.contrats, world.alice, "reader")
    sales = Sales(world)
    sales.result()
    mission = sales.mission["mission_id"]
    for person, organization in (
        (world.alice, world.acme),
        (world.bob, world.acme),
        (world.gina, world.globex),
    ):
        client = sales.of(person, organization)
        assert attempts(client, mission) == [NOT_FOUND] * 3, person.key
        assert attempts(client, uuid.uuid4()) == [NOT_FOUND] * 3
    assert sales.carole.get(f"{sales.path}/workbook").status_code == 200


@pytest.mark.parametrize("lost", ["base", "document", "content", "original"])
def test_a_document_lost_or_changed_closes_them(kb_world: World, lost: str) -> None:
    """AC-9: nothing says which document, nor why; what she can still see of the Mission has neither
    its title nor its result once a base is lost."""
    world = kb_world
    sales = Sales(world)
    sales.result()
    if lost == "base":
        world.add_kb_member(world.contrats, world.bob, "owner")
        leave(world, world.contrats, world.carole)
    elif lost == "document":
        path = f"/api/knowledge-bases/{world.contrats.id}/documents/{sales.file.id}"
        assert sales.carole.delete(path).status_code == 204
    elif lost == "content":
        sales.change(SALES.replace("0,85", "0,86"))
    else:
        world.store.path_for(world.acme, sales.file.id).unlink()
    assert attempts(sales.carole, sales.mission["mission_id"]) == [GONE] * 3
    if lost in ("base", "document"):
        shown = sales.carole.get(f"/api/conversations/{sales.thread}")
        assert shown.json()["exchanges"][-1]["answer"] == {"status": "hidden"}
        assert "Total par classe" not in shown.text


def test_a_deleted_or_expired_conversation_closes_them(kb_world: World) -> None:
    """AC-9: the calculations live as long as their conversation is in the history."""
    sales = Sales(kb_world)
    sales.result()
    old = sales.mission["mission_id"]
    kb_world.clock.advance(days=settings_for_tests().conversation_retention_days + 1)
    kb_world.renew_sessions()
    sales.carole = desk_of(kb_world, sales.models)
    assert attempts(sales.carole, old) == [NOT_FOUND] * 3
    sales.result()
    assert sales.carole.delete(f"/api/conversations/{sales.thread}").status_code == 204
    assert attempts(sales.carole, sales.mission["mission_id"]) == [NOT_FOUND] * 3
