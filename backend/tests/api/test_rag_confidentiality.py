"""Confidential knowledge bases and the choice of the model (spec 004, phase 8 and later).

T042: the organization's rules « permitted for confidential bases » through the API
(`GET` / `PUT /api/organization/models`): default state (AC-63), Bob permits an external model
(AC-67), Carole cannot (AC-67). The runs themselves (AC-64 to AC-69 through the agent routes)
come with T046 and T047.

Acme (`tests/factories.py`): Alice Owner, Bob Admin, Carole Member; « RH » is confidential.
"""

import uuid
from typing import Any, get_args

from app.api.routes.agents import REFUSALS
from app.services.model_gateway import RefusalCode
from tests.db.conftest import DEFAULT_MODEL_ID, organization_rules
from tests.factories import World
from tests.fakes.clock import FakeClock

CLAUDE = DEFAULT_MODEL_ID  # "anthropic:claude-opus-5-5": its data go to Anthropic
LOCAL = "ollama:local-test"  # its data stay on the platform
PERMISSION_DENIED = {"code": "permission_denied", "message": "Permission denied."}


def models_by_id(body: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {model["id"]: model for model in body["models"]}


def acme_allows_claude_and_local(world: World) -> None:
    """Acme allows Claude (default) and the local model, the permitted ones filled by the rule of
    migration 0004 and of the creation of an organization (`organization_rules`, checked against
    the catalog by `tests/llm/test_catalog.py`)."""
    rules = organization_rules((CLAUDE, LOCAL))
    world.execute(
        world.acme,
        "UPDATE organizations SET allowed_model_ids = %s, default_model_id = %s,"
        " confidential_model_ids = %s WHERE id = %s",
        rules["allowed_model_ids"],
        rules["default_model_id"],
        rules["confidential_model_ids"],
        world.acme,
    )


def confidential_of(world: World, org: uuid.UUID) -> list[str]:
    rows = world.query(org, "SELECT confidential_model_ids FROM organizations WHERE id = %s", org)
    return list(rows[0]["confidential_model_ids"])


def rules_body(confidential: list[str]) -> dict[str, Any]:
    return {
        "allowed_model_ids": [CLAUDE, LOCAL],
        "default_model_id": CLAUDE,
        "confidential_model_ids": confidential,
    }


def test_default_confidential_permissions(world: World) -> None:
    """AC-63 (API part), FR-53, FR-71: Acme allows Claude and the local model; reading its rules,
    the local model is permitted for confidential bases, Claude is not, and no model that is not
    allowed is. The same for a new organization whose platform default is the local model. (The
    organizations older than the spec: `test_0004_confidential_defaults_for_existing_orgs`.)"""
    acme_allows_claude_and_local(world)

    response = world.client_as(world.bob, world.acme).get("/api/organization/models")

    assert response.status_code == 200, response.text
    permitted = {m["id"]: m["confidential"] for m in response.json()["models"]}
    assert permitted[LOCAL] is True
    assert permitted[CLAUDE] is False
    assert [model_id for model_id, value in permitted.items() if value] == [LOCAL]

    alice = world.client_as(world.alice, settings={"llm_model": LOCAL})
    created = alice.post("/api/organizations", json={"name": "Initech"})
    assert created.status_code == 201, created.text
    initech = alice.get(
        "/api/organization/models", headers={"X-Organization-Id": created.json()["id"]}
    )
    assert initech.status_code == 200, initech.text
    assert [m["id"] for m in initech.json()["models"] if m["confidential"]] == [LOCAL]


def test_admin_permits_external_model_for_confidential(world: World, clock: FakeClock) -> None:
    """AC-67 (rules part), FR-53: Bob makes Claude permitted for confidential bases. The rules
    follow (for Bob and for Alice), and Acme's audit log has the change: author Bob, the date of
    the clock, the permitted models before and after. (Alice then starting a conversation on « RH »
    with Claude: T047, `test_admin_permits_external_model_then_alice_starts_with_claude`.)"""
    acme_allows_claude_and_local(world)
    bob = world.client_as(world.bob, world.acme)
    clock.advance(minutes=3)

    response = bob.put("/api/organization/models", json=rules_body([LOCAL, CLAUDE]))

    assert response.status_code == 200, response.text
    by_id = models_by_id(response.json())
    assert (by_id[CLAUDE]["confidential"], by_id[LOCAL]["confidential"]) == (True, True)
    assert confidential_of(world, world.acme) == [LOCAL, CLAUDE]
    seen_by_alice = world.client_as(world.alice, world.acme).get("/api/organization/models")
    assert models_by_id(seen_by_alice.json())[CLAUDE]["confidential"] is True
    entries = [e for e in world.audit(world.acme) if e["action"] == "models.rules_updated"]
    assert [(e["actor_user_id"], e["outcome"], e["occurred_at"]) for e in entries] == [
        (world.bob.id, "success", clock.now())
    ]
    assert entries[0]["details"] == {
        "from_allowed_model_ids": f"{CLAUDE},{LOCAL}",
        "from_default_model_id": CLAUDE,
        "to_allowed_model_ids": f"{CLAUDE},{LOCAL}",
        "to_default_model_id": CLAUDE,
        "from_confidential_model_ids": LOCAL,
        "to_confidential_model_ids": f"{LOCAL},{CLAUDE}",
    }


def test_member_cannot_change_confidential_rules_and_denial_is_audited(world: World) -> None:
    """AC-67 (Carole), FR-53: only `models:manage` changes the permitted models. Carole, Member,
    gets 403, the rules are unchanged, and the refusal is in Acme's audit log."""
    acme_allows_claude_and_local(world)
    carole = world.client_as(world.carole, world.acme)

    response = carole.put("/api/organization/models", json=rules_body([LOCAL, CLAUDE]))

    assert (response.status_code, response.json()) == (403, PERMISSION_DENIED)
    assert confidential_of(world, world.acme) == [LOCAL]
    last = world.audit(world.acme)[-1]
    assert (last["action"], last["outcome"], last["actor_user_id"], last["details"]) == (
        "permission.denied",
        "denied",
        world.carole.id,
        {"permission": "models:manage"},
    )
    assert [e for e in world.audit(world.acme) if e["action"] == "models.rules_updated"] == []


def test_confidential_refusals_have_their_answer() -> None:
    """Plan « Contrat API » (codes) and P14: every refusal of `decide` has its answer in the agent
    routes; those of a confidential scope with the status of the plan."""
    assert set(REFUSALS) == set(get_args(RefusalCode))
    assert {code: REFUSALS[code][0] for code in REFUSALS if "confidential" in code} == {
        "model_not_confidential": 403,
        "conversation_model_not_confidential": 409,
        "no_confidential_model": 409,
    }
