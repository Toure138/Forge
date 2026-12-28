from tests.api.test_conversation_reading import seed_rag
from tests.api.test_members import remove


def test_departure_erases_history_in_one_organization(world):
    thread = seed_rag(world, 1)
    carole = world.client_as(world.carole, world.acme)
    assert carole.get(f"/api/conversations/{thread}").status_code == 200
    assert carole.post("/api/organization/leave").status_code == 204
    world.add_member(world.acme, world.carole, "member")
    assert carole.get(f"/api/conversations/{thread}").status_code == 404
    assert carole.post("/api/conversations/list", json={}).json()["entries"] == []


def test_removal_erases_history_before_reinvitation(world):
    thread = seed_rag(world, 1)
    assert remove(world, world.bob, world.carole.id).status_code == 204
    world.add_member(world.acme, world.carole, "member")
    carole = world.client_as(world.carole, world.acme)
    assert carole.get(f"/api/conversations/{thread}").status_code == 404
