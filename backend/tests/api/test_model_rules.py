"""Model rules of an organization through the API (spec 003): initial state (AC-7, FR-9), the
catalog with the rules (`GET /api/organization/models`) and their changes
(`PUT /api/organization/models`)."""

import uuid
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.llm import PLATFORM_CATALOG, Catalog
from tests.db.conftest import DEFAULT_MODEL_ID
from tests.factories import ORG_HEADER, World
from tests.fakes.catalog import TEST_CATALOG, TEST_CATALOG_V2, TEST_KEYS, retired
from tests.fakes.clock import FakeClock
from tests.fakes.models import FakeModels

# Another available entry of TEST_CATALOG (with `settings_for_tests()`, every provider is set).
OTHER_PLATFORM_DEFAULT = "google_genai:gemini-test"


def test_new_organization_starts_with_platform_default(world: World) -> None:
    """AC-7 (new organizations), FR-9: the platform default AT CREATION TIME (`LLM_MODEL` of the
    running application, not the value frozen in migration 0003) is the sole allowed model and
    the default of the new organization."""
    client = world.client_as(world.alice, settings={"llm_model": OTHER_PLATFORM_DEFAULT})

    response = client.post("/api/organizations", json={"name": "Initech"})

    assert response.status_code == 201, response.text
    org = uuid.UUID(response.json()["id"])
    assert world.query(
        org, "SELECT id, allowed_model_ids, default_model_id FROM organizations"
    ) == [
        {
            "id": org,
            "allowed_model_ids": [OTHER_PLATFORM_DEFAULT],
            "default_model_id": OTHER_PLATFORM_DEFAULT,
        }
    ]


# --- GET /api/organization/models: catalog, rules, providers (T017) ---

CLAUDE = DEFAULT_MODEL_ID  # "anthropic:claude-opus-5-5", the real entry of the platform
RETIRED = "anthropic:claude-retired-test"
GEMINI = "google_genai:gemini-test"
OPENAI = "openai:gpt-test"
UNPRICED = "openai:gpt-unpriced-test"
LOCAL = "ollama:local-test"
NO_TOOLS = "ollama:local-notools"
PROVIDERS = ("anthropic", "google_genai", "openai", "ollama")
ONLY_CLAUDE_CONFIGURED = {"google_api_key": None, "openai_api_key": None, "ollama_base_url": None}
ORGANIZATION_NOT_FOUND = {"code": "organization_not_found", "message": "Organization not found."}
PERMISSION_DENIED = {"code": "permission_denied", "message": "Permission denied."}


@pytest.mark.parametrize(
    ("llm_model", "confidential"),
    [
        pytest.param(LOCAL, [LOCAL], id="platform_default"),
        pytest.param(OTHER_PLATFORM_DEFAULT, [], id="external_default"),
    ],
)
def test_new_organization_confidential_default(
    world: World, llm_model: str, confidential: list[str]
) -> None:
    """AC-63 (new organizations), FR-53 (spec 004): at creation, the platform default is
    permitted for confidential bases if and only if its data stay on the platform (destination of
    its catalog entry); a model sending data to a provider is not."""
    client = world.client_as(world.alice, settings={"llm_model": llm_model})

    response = client.post("/api/organizations", json={"name": "Initech"})

    assert response.status_code == 201, response.text
    org = uuid.UUID(response.json()["id"])
    assert world.query(
        org, "SELECT allowed_model_ids, confidential_model_ids FROM organizations"
    ) == [{"allowed_model_ids": [llm_model], "confidential_model_ids": confidential}]


def set_rules(world: World, org: uuid.UUID, allowed: list[str], default: str) -> None:
    world.execute(
        org,
        "UPDATE organizations SET allowed_model_ids = %s, default_model_id = %s WHERE id = %s",
        allowed,
        default,
        org,
    )


def confidential_of(world: World, org: uuid.UUID) -> list[str]:
    rows = world.query(org, "SELECT confidential_model_ids FROM organizations WHERE id = %s", org)
    assert len(rows) == 1
    return list(rows[0]["confidential_model_ids"])


def set_confidential(world: World, org: uuid.UUID, confidential: list[str]) -> None:
    world.execute(
        org, "UPDATE organizations SET confidential_model_ids = %s WHERE id = %s", confidential, org
    )


def rules_of(world: World, org: uuid.UUID) -> dict[str, Any]:
    rows = world.query(
        org, "SELECT allowed_model_ids, default_model_id FROM organizations WHERE id = %s", org
    )
    assert len(rows) == 1
    return rows[0]


def models_by_id(body: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {model["id"]: model for model in body["models"]}


def test_admin_sees_catalog_with_all_fields(world: World) -> None:
    """AC-1 (API): Bob sees every model of the catalog, retired ones included, in catalog order,
    with provider, description, sorted capabilities, context, cost, data destination, status and
    the organization's rule about it."""
    response = world.client_as(world.bob, world.acme).get("/api/organization/models")

    assert response.status_code == 200, response.text
    body = response.json()
    assert [model["id"] for model in body["models"]] == list(TEST_CATALOG.ids)
    by_id = models_by_id(body)
    assert by_id[CLAUDE] == {
        "id": CLAUDE,
        "provider": "anthropic",
        "display_name": "Claude Opus 5.5",
        "description": PLATFORM_CATALOG.require(CLAUDE).description,
        "capabilities": ["reasoning", "streaming", "tools", "vision"],
        "context_window": 1_000_000,
        "pricing": "per_token",
        "cost": {"input_usd_per_mtok": 4.0, "output_usd_per_mtok": 20.0},
        "data_destination": "anthropic",
        "status": "available",
        "allowed": True,
        "is_default": True,
        "confidential": False,  # spec 004, FR-53: its data leave the platform
    }
    assert by_id[NO_TOOLS] == {
        "id": NO_TOOLS,
        "provider": "ollama",
        "display_name": "Local sans outils (test)",
        "description": "Modèle local de test, sans appels d'outils.",
        "capabilities": ["streaming"],
        "context_window": 8_192,
        "pricing": "platform",  # hosted by the platform, no per-token billing
        "cost": None,
        "data_destination": "platform",
        "status": "available",
        "allowed": False,
        "is_default": False,
        "confidential": False,  # not allowed, so not permitted either
    }
    assert by_id[RETIRED]["status"] == "retired"
    for entry in TEST_CATALOG.entries:  # every field of every entry
        model = by_id[entry.id]
        assert model["provider"] == entry.provider
        assert model["display_name"] == entry.display_name
        assert model["description"] == entry.description
        assert model["capabilities"] == sorted(entry.capabilities)
        assert model["context_window"] == entry.context_window
        assert model["pricing"] == entry.pricing
        assert model["data_destination"] == entry.data_destination
        assert (model["allowed"], model["is_default"]) == (entry.id == CLAUDE, entry.id == CLAUDE)
        assert model["confidential"] is False  # Acme permits none (Claude only, its default)
    assert body["providers"] == [{"provider": p, "configured": True} for p in PROVIDERS]
    assert body["default_model_id"] == CLAUDE


PRICING_CASES = {
    CLAUDE: ("per_token", {"input_usd_per_mtok": 4.0, "output_usd_per_mtok": 20.0}),
    UNPRICED: ("unconfirmed", None),  # « prix non communiqué »: no figure at all
    LOCAL: ("platform", None),
}


def test_pricing_cases_on_both_routes(world: World) -> None:
    """FR-1 amended (decision of 2026-11-29, review M1): the Models screen (Bob) gives the three
    cases: a published price with its cost, a price not communicated (no figure), a model hosted
    by the platform. The models usable by Carole give the same, without the paid model whose price
    is not known (spec 013, FR-8)."""
    set_rules(world, world.acme, list(PRICING_CASES), CLAUDE)

    screen = world.client_as(world.bob, world.acme).get("/api/organization/models")
    usable = world.client_as(world.carole, world.acme).get("/api/agents/assistant/models")

    assert screen.status_code == 200 and usable.status_code == 200
    offered = [model_id for model_id in PRICING_CASES if model_id != UNPRICED]
    for body, expected in ((screen.json(), list(PRICING_CASES)), (usable.json(), offered)):
        by_id = models_by_id(body)
        assert {i: (by_id[i]["pricing"], by_id[i]["cost"]) for i in expected} == {
            i: PRICING_CASES[i] for i in expected
        }
    assert [m["id"] for m in usable.json()["models"]] == offered


def test_catalog_states_with_only_claude_configured(world: World) -> None:
    """AC-2 (API): only the Claude key set; the states come from the configuration alone, no model
    is built (and the autouse network guard is active: no provider is called)."""
    models = FakeModels()
    client = world.client_as(world.bob, world.acme, models=models, settings=ONLY_CLAUDE_CONFIGURED)

    response = client.get("/api/organization/models")

    assert response.status_code == 200, response.text
    statuses = {model["id"]: model["status"] for model in response.json()["models"]}
    assert statuses == {
        CLAUDE: "available",
        RETIRED: "retired",
        GEMINI: "provider_not_configured",
        OPENAI: "provider_not_configured",
        UNPRICED: "provider_not_configured",
        LOCAL: "provider_not_configured",
        NO_TOOLS: "provider_not_configured",
    }
    assert response.json()["providers"] == [
        {"provider": "anthropic", "configured": True},
        {"provider": "google_genai", "configured": False},
        {"provider": "openai", "configured": False},
        {"provider": "ollama", "configured": False},
    ]
    assert models.built == []
    assert models.calls == []


@pytest.mark.parametrize("settings", [{}, ONLY_CLAUDE_CONFIGURED], ids=["all", "only_claude"])
def test_provider_state_shows_only_configured_flag(world: World, settings: dict[str, Any]) -> None:
    """AC-31, FR-27: configured or not, a provider shows no part of its key, in the body or the
    headers."""
    response = world.client_as(world.bob, world.acme, settings=settings).get(
        "/api/organization/models"
    )

    assert response.status_code == 200, response.text
    assert all(set(state) == {"provider", "configured"} for state in response.json()["providers"])
    exposed = response.text + "\n".join(f"{k}: {v}" for k, v in response.headers.items())
    for key in TEST_KEYS.values():
        for fragment in (key, key[-8:], key.removeprefix("canary-")):
            assert fragment not in exposed


@pytest.mark.parametrize(
    ("default", "catalog", "settings", "status"),
    [
        # AC-26: the default model is retired from the catalog.
        (GEMINI, retired(TEST_CATALOG, GEMINI), {}, "retired"),
        # FR-24: an allowed model, not the default, whose provider is no longer configured.
        (CLAUDE, TEST_CATALOG, {"google_api_key": None}, "provider_not_configured"),
    ],
    ids=["default", "not_default"],
)
def test_anomaly_allowed_but_unavailable_is_flagged(
    world: World, default: str, catalog: Catalog, settings: dict[str, Any], status: str
) -> None:
    """FR-24, AC-26 (« anomalie »): « allowed but unavailable » (`allowed` and a status other than
    `available`), and whether it is the default; the rules are not changed."""
    set_rules(world, world.acme, [CLAUDE, GEMINI], default)
    client = world.client_as(world.bob, world.acme, catalog=catalog, settings=settings)

    response = client.get("/api/organization/models")

    assert response.status_code == 200, response.text
    gemini = models_by_id(response.json())[GEMINI]
    assert (gemini["allowed"], gemini["status"], gemini["is_default"]) == (
        True,
        status,
        default == GEMINI,
    )
    assert response.json()["default_model_id"] == default
    assert rules_of(world, world.acme) == {
        "allowed_model_ids": [CLAUDE, GEMINI],
        "default_model_id": default,
    }


def test_member_cannot_read_full_catalog(world: World) -> None:
    """FR-13: the full catalog and the rules need `models:read` (Owner, Admin); the refusal is in
    Acme's audit log (FR-15)."""
    response = world.client_as(world.carole, world.acme).get("/api/organization/models")

    assert response.status_code == 403
    assert response.json() == PERMISSION_DENIED
    last = world.audit(world.acme)[-1]
    assert (last["action"], last["outcome"], last["actor_user_id"]) == (
        "permission.denied",
        "denied",
        world.carole.id,
    )
    assert last["details"] == {"permission": "models:read"}


def test_admin_cannot_read_other_org_rules(world: World) -> None:
    """AC-16, FR-14: Bob, with Globex as active organization, gets exactly the answer given for an
    organization that does not exist."""
    bob = world.client_as(world.bob)

    other = bob.get("/api/organization/models", headers={ORG_HEADER: str(world.globex)})
    missing = bob.get("/api/organization/models", headers={ORG_HEADER: str(uuid.uuid4())})

    assert (other.status_code, other.json()) == (404, ORGANIZATION_NOT_FOUND)
    assert (missing.status_code, missing.json()) == (other.status_code, other.json())


# --- PUT /api/organization/models: allow, remove, set the default (T018) ---


def put_rules(
    client: TestClient, allowed: list[str], default: str, confidential: list[str] | None = None
) -> httpx.Response:
    """The whole rules, the models permitted for confidential bases always sent (spec 004, RP8:
    the body is the authority; none by default)."""
    return client.put(
        "/api/organization/models",
        json={
            "allowed_model_ids": allowed,
            "default_model_id": default,
            "confidential_model_ids": confidential or [],
        },
    )


def rules_entries(world: World, org: uuid.UUID) -> list[dict[str, Any]]:
    return [e for e in world.audit(org) if e["action"] == "models.rules_updated"]


def test_admin_allows_then_sets_default_with_audit(world: World, clock: FakeClock) -> None:
    """AC-8 (FR-7, FR-15): Bob allows Gemini, then makes it the default. The rules follow each
    change, and Acme's audit log has two entries: author Bob, the date of the clock, the rules
    before and after."""
    bob = world.client_as(world.bob, world.acme)

    clock.advance(minutes=5)
    allowed = put_rules(bob, [CLAUDE, GEMINI], CLAUDE)
    allowed_at = clock.now()
    assert allowed.status_code == 200, allowed.text
    by_id = models_by_id(allowed.json())
    assert (by_id[GEMINI]["allowed"], by_id[GEMINI]["is_default"]) == (True, False)
    assert allowed.json()["default_model_id"] == CLAUDE
    assert rules_of(world, world.acme) == {
        "allowed_model_ids": [CLAUDE, GEMINI],
        "default_model_id": CLAUDE,
    }

    clock.advance(minutes=5)
    made_default = put_rules(bob, [CLAUDE, GEMINI], GEMINI)
    assert made_default.status_code == 200, made_default.text
    assert models_by_id(made_default.json())[GEMINI]["is_default"] is True
    assert made_default.json()["default_model_id"] == GEMINI
    assert rules_of(world, world.acme) == {
        "allowed_model_ids": [CLAUDE, GEMINI],
        "default_model_id": GEMINI,
    }

    entries = rules_entries(world, world.acme)
    assert [(e["actor_user_id"], e["outcome"], e["target_type"]) for e in entries] == [
        (world.bob.id, "success", "organization"),
        (world.bob.id, "success", "organization"),
    ]
    assert [e["occurred_at"] for e in entries] == [allowed_at, clock.now()]
    assert [e["details"] for e in entries] == [
        {
            "from_allowed_model_ids": CLAUDE,
            "from_default_model_id": CLAUDE,
            "to_allowed_model_ids": f"{CLAUDE},{GEMINI}",
            "to_default_model_id": CLAUDE,
            "from_confidential_model_ids": "",
            "to_confidential_model_ids": "",
        },
        {
            "from_allowed_model_ids": f"{CLAUDE},{GEMINI}",
            "from_default_model_id": CLAUDE,
            "to_allowed_model_ids": f"{CLAUDE},{GEMINI}",
            "to_default_model_id": GEMINI,
            "from_confidential_model_ids": "",
            "to_confidential_model_ids": "",
        },
    ]
    assert rules_entries(world, world.globex) == []


@pytest.mark.parametrize(
    ("model_id", "catalog", "settings"),
    [
        (GEMINI, TEST_CATALOG, {"google_api_key": None}),
        (RETIRED, TEST_CATALOG, {}),
        ("openai:not-in-the-catalog", TEST_CATALOG, {}),
    ],
    ids=["not_configured", "retired", "unknown"],
)
def test_cannot_allow_model_that_is_not_available(
    world: World, model_id: str, catalog: Catalog, settings: dict[str, Any]
) -> None:
    """AC-9 (FR-11): each attempt is refused (409 `model_not_available`) and Acme's rules and
    audit log are unchanged."""
    bob = world.client_as(world.bob, world.acme, catalog=catalog, settings=settings)
    audit_before = world.audit(world.acme)

    response = put_rules(bob, [CLAUDE, model_id], CLAUDE)

    assert response.status_code == 409, response.text
    assert response.json()["code"] == "model_not_available"
    assert rules_of(world, world.acme) == {
        "allowed_model_ids": [CLAUDE],
        "default_model_id": CLAUDE,
    }
    assert world.audit(world.acme) == audit_before


def test_rules_invariants_sequence(world: World) -> None:
    """AC-10 (FR-10): Acme allows Claude (default) and Gemini. Removing Claude without another
    default is refused; removing it while making Gemini the default succeeds; removing Gemini,
    then the only allowed model, is refused. Each refusal leaves the rules unchanged."""
    set_rules(world, world.acme, [CLAUDE, GEMINI], CLAUDE)
    bob = world.client_as(world.bob, world.acme)

    without_default = put_rules(bob, [GEMINI], CLAUDE)
    assert without_default.status_code == 422, without_default.text
    assert rules_of(world, world.acme) == {
        "allowed_model_ids": [CLAUDE, GEMINI],
        "default_model_id": CLAUDE,
    }

    replaced = put_rules(bob, [GEMINI], GEMINI)
    assert replaced.status_code == 200, replaced.text
    assert rules_of(world, world.acme) == {
        "allowed_model_ids": [GEMINI],
        "default_model_id": GEMINI,
    }

    for body in (
        {"allowed_model_ids": [], "default_model_id": GEMINI, "confidential_model_ids": []},
        {"allowed_model_ids": [], "confidential_model_ids": []},
        {"allowed_model_ids": []},
    ):
        removed_last = bob.put("/api/organization/models", json=body)
        assert removed_last.status_code == 422, removed_last.text
    assert rules_of(world, world.acme) == {
        "allowed_model_ids": [GEMINI],
        "default_model_id": GEMINI,
    }


def test_model_added_to_catalog_is_allowed_nowhere(world: World) -> None:
    """AC-11 (FR-8): Acme allows a Gemini model; a second Gemini model added to the catalog
    (`TEST_CATALOG_V2`) is allowed neither in Acme nor in Globex."""
    set_rules(world, world.acme, [CLAUDE, GEMINI], CLAUDE)
    added = "google_genai:gemini-test-2"

    for person, org in ((world.bob, world.acme), (world.gina, world.globex)):
        client = world.client_as(person, org, catalog=TEST_CATALOG_V2)
        response = client.get("/api/organization/models")
        assert response.status_code == 200, response.text
        new_model = models_by_id(response.json())[added]
        assert (new_model["status"], new_model["allowed"], new_model["is_default"]) == (
            "available",
            False,
            False,
        )
        assert added not in rules_of(world, org)["allowed_model_ids"]


def test_member_cannot_change_rules_and_denial_is_audited(world: World) -> None:
    """AC-13 (FR-13, FR-15): Carole, Member, can neither allow a model nor change the default:
    403, rules unchanged, the refusal is in Acme's audit log."""
    carole = world.client_as(world.carole, world.acme)

    for allowed, default in (([CLAUDE, GEMINI], CLAUDE), ([CLAUDE, GEMINI], GEMINI)):
        response = put_rules(carole, allowed, default)
        assert (response.status_code, response.json()) == (403, PERMISSION_DENIED)

    assert rules_of(world, world.acme) == {
        "allowed_model_ids": [CLAUDE],
        "default_model_id": CLAUDE,
    }
    denials = [e for e in world.audit(world.acme) if e["action"] == "permission.denied"]
    assert [(e["actor_user_id"], e["outcome"], e["details"]) for e in denials] == [
        (world.carole.id, "denied", {"permission": "models:manage"}),
        (world.carole.id, "denied", {"permission": "models:manage"}),
    ]
    assert rules_entries(world, world.acme) == []


def test_admin_cannot_write_other_org_rules(world: World) -> None:
    """AC-16, FR-14: Bob, with Globex as active organization, gets exactly the answer given for an
    organization that does not exist, and Globex's rules are unchanged."""
    bob = world.client_as(world.bob)
    body = {
        "allowed_model_ids": [CLAUDE, GEMINI],
        "default_model_id": GEMINI,
        "confidential_model_ids": [],
    }

    other = bob.put("/api/organization/models", json=body, headers={ORG_HEADER: str(world.globex)})
    missing = bob.put(
        "/api/organization/models", json=body, headers={ORG_HEADER: str(uuid.uuid4())}
    )

    assert (other.status_code, other.json()) == (404, ORGANIZATION_NOT_FOUND)
    assert (missing.status_code, missing.json()) == (other.status_code, other.json())
    assert rules_of(world, world.globex) == {
        "allowed_model_ids": [CLAUDE],
        "default_model_id": CLAUDE,
    }
    assert rules_entries(world, world.globex) == []


# --- the models permitted for confidential bases (spec 004, T042: FR-53, FR-71, RP8) ---


def test_confidential_must_be_subset_of_allowed(world: World) -> None:
    """FR-53, RP8: the body is the authority, and its `confidential_model_ids` is always sent, a
    subset of its allowed models, without duplicates. Otherwise 422, and neither the rules nor the
    audit log change."""
    set_rules(world, world.acme, [CLAUDE, LOCAL], CLAUDE)
    set_confidential(world, world.acme, [LOCAL])
    bob = world.client_as(world.bob, world.acme)
    audit_before = world.audit(world.acme)

    refused = {
        "not_allowed": put_rules(bob, [CLAUDE, LOCAL], CLAUDE, [LOCAL, GEMINI]),
        "removed_from_allowed_but_kept": put_rules(bob, [CLAUDE], CLAUDE, [LOCAL]),
        "duplicate": put_rules(bob, [CLAUDE, LOCAL], CLAUDE, [LOCAL, LOCAL]),
        "missing": bob.put(
            "/api/organization/models",
            json={"allowed_model_ids": [CLAUDE], "default_model_id": CLAUDE},
        ),
        "null": bob.put(
            "/api/organization/models",
            json={
                "allowed_model_ids": [CLAUDE],
                "default_model_id": CLAUDE,
                "confidential_model_ids": None,
            },
        ),
    }

    assert {name: r.status_code for name, r in refused.items()} == dict.fromkeys(refused, 422)
    assert rules_of(world, world.acme) == {
        "allowed_model_ids": [CLAUDE, LOCAL],
        "default_model_id": CLAUDE,
    }
    assert confidential_of(world, world.acme) == [LOCAL]
    assert world.audit(world.acme) == audit_before


def test_removed_model_leaves_confidential_list(world: World) -> None:
    """FR-53 (« un modèle retiré des modèles autorisés perd cette permission »), RP8, and the 500
    noted after T006: Acme allows Claude and the local model, the local model permitted. Bob
    removes the local model: 200 (no CheckViolation), it leaves both lists, audited before and
    after. Allowed again, it is NOT permitted again by the server: the body says what is
    permitted (the default rule applies to the migration and to a new organization only)."""
    set_rules(world, world.acme, [CLAUDE, LOCAL], CLAUDE)
    set_confidential(world, world.acme, [LOCAL])
    bob = world.client_as(world.bob, world.acme)

    removed = put_rules(bob, [CLAUDE], CLAUDE, [])

    assert removed.status_code == 200, removed.text
    local = models_by_id(removed.json())[LOCAL]
    assert (local["allowed"], local["confidential"]) == (False, False)
    assert rules_of(world, world.acme) == {
        "allowed_model_ids": [CLAUDE],
        "default_model_id": CLAUDE,
    }
    assert confidential_of(world, world.acme) == []
    [entry] = rules_entries(world, world.acme)
    assert entry["details"] == {
        "from_allowed_model_ids": f"{CLAUDE},{LOCAL}",
        "from_default_model_id": CLAUDE,
        "to_allowed_model_ids": CLAUDE,
        "to_default_model_id": CLAUDE,
        "from_confidential_model_ids": LOCAL,
        "to_confidential_model_ids": "",
    }

    allowed_again = put_rules(bob, [CLAUDE, LOCAL], CLAUDE, [])

    assert allowed_again.status_code == 200, allowed_again.text
    local = models_by_id(allowed_again.json())[LOCAL]
    assert (local["allowed"], local["confidential"]) == (True, False)
    assert confidential_of(world, world.acme) == []


# --- spec 038 (FR-6, AC-4): the strength of the models ---

MODELS = "/api/organization/models"


def test_admin_gives_a_strength_to_allowed_models(world: World) -> None:
    """None at first. Bob gives one to three of them, a model may have two; a later change that says
    nothing of them keeps them. Each change is audited, before and after."""
    set_rules(world, world.acme, [CLAUDE, GEMINI, LOCAL], CLAUDE)
    bob = world.client_as(world.bob, world.acme)
    none = {"fast": None, "balanced": None, "strong": None}
    assert bob.get(MODELS).json()["ranks"] == none
    body = {
        "allowed_model_ids": [CLAUDE, GEMINI, LOCAL],
        "default_model_id": CLAUDE,
        "confidential_model_ids": [],
    }
    ranks = {"fast": GEMINI, "balanced": GEMINI, "strong": CLAUDE}

    ranked = bob.put(MODELS, json={**body, "ranks": ranks})
    kept = put_rules(bob, [CLAUDE, GEMINI, LOCAL], GEMINI)

    assert (ranked.status_code, ranked.json()["ranks"]) == (200, ranks)
    assert (kept.status_code, kept.json()["ranks"]) == (200, ranks)
    first, second = (entry["details"] for entry in rules_entries(world, world.acme))
    assert [first[f"from_{rank}_model_id"] for rank in none] == [None, None, None]
    assert [first[f"to_{rank}_model_id"] for rank in none] == [GEMINI, GEMINI, CLAUDE]
    assert "to_fast_model_id" not in second

    emptied = bob.put(MODELS, json={**body, "ranks": none})
    assert emptied.json()["ranks"] == none


def test_only_an_allowed_model_has_a_strength(world: World) -> None:
    """Refused when it is given, and when the model leaves the allowed ones with its strength."""
    set_rules(world, world.acme, [CLAUDE, GEMINI], CLAUDE)
    bob = world.client_as(world.bob, world.acme)
    body = {"allowed_model_ids": [CLAUDE], "default_model_id": CLAUDE, "confidential_model_ids": []}
    strong = {"fast": None, "balanced": None, "strong": GEMINI}

    assert bob.put(MODELS, json={**body, "ranks": strong}).status_code == 422
    both = {**body, "allowed_model_ids": [CLAUDE, GEMINI], "ranks": strong}
    assert bob.put(MODELS, json=both).status_code == 200
    left = bob.put(MODELS, json=body)

    assert (left.status_code, left.json()["code"]) == (422, "invalid_model_rules")
    assert bob.get(MODELS).json()["ranks"] == strong
