"""Confidential knowledge bases and the choice of the model (spec 004, phase 8 and later).

T042: the organization's rules « permitted for confidential bases » through the API
(`GET` / `PUT /api/organization/models`): default state (AC-63), Bob permits an external model
(AC-67), Carole cannot (AC-67).

T046: the models usable for the RAG agent on given bases (`GET /api/agents/rag/models?
knowledge_base_ids=…`, FR-54, FR-70): the bases are required for `rag` and refused for
`assistant`, each must be readable (the first one that is not refuses the request with its own
answer), and a scope holding a confidential base offers only the models permitted for it, the
others being listed in `not_permitted_for_confidential` (AC-64, AC-65, AC-69).

T047: starting a RAG conversation on a confidential base (`POST /api/agents/rag/invoke|stream`):
the model decision takes the scope's level into account, and its refusals come before any model,
any vector and any conversation, journaled `agent.run` (AC-64, AC-67, AC-68).

Acme (`tests/factories.py`): Alice Owner, Bob Admin, Carole Member; with `kb_world`, Eve Member,
« Contrats » (standard: Carole owner, Eve reader) and « RH » (confidential: Alice owner).
"""

import uuid
from collections.abc import Sequence
from typing import Any, get_args

import httpx
from fastapi.testclient import TestClient

from app.api.routes.agents import REFUSALS
from app.services.model_gateway import RefusalCode
from tests.api.test_conversations import conversations_of
from tests.api.test_rag_agent import (
    CLAUDE_REF,
    MODES,
    PASSAGE,
    assert_refused_before_anything,
    cited,
    conversation_bases,
    rag_run,
)
from tests.api.test_search import SpyEmbedder
from tests.db.conftest import DEFAULT_MODEL_ID, organization_rules
from tests.factories import KnowledgeBase, Person, World
from tests.fakes.clock import FakeClock
from tests.fakes.models import FakeModels

CLAUDE = DEFAULT_MODEL_ID  # "anthropic:claude-opus-5-5": its data go to Anthropic
LOCAL = "ollama:local-test"  # its data stay on the platform
NO_TOOLS = "ollama:local-notools"  # on the platform too, without tool calls
PERMISSION_DENIED = {"code": "permission_denied", "message": "Permission denied."}
KB_NOT_FOUND = {"code": "knowledge_base_not_found", "message": "Knowledge base not found."}
NOT_A_MEMBER = {
    "code": "not_a_knowledge_base_member",
    "message": "You are not a member of this knowledge base.",
}
KNOWLEDGE_BASES_REQUIRED = {
    "code": "knowledge_bases_required",
    "message": "This agent needs 1 to 10 distinct knowledge bases.",
}
KNOWLEDGE_BASES_NOT_SUPPORTED = {
    "code": "knowledge_bases_not_supported",
    "message": "This agent does not use knowledge bases.",
}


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


def set_rules(world: World, allowed: Sequence[str], confidential: Sequence[str]) -> None:
    """Acme allows `allowed` (the first one is the default), with `confidential` permitted."""
    world.execute(
        world.acme,
        "UPDATE organizations SET allowed_model_ids = %s, default_model_id = %s,"
        " confidential_model_ids = %s WHERE id = %s",
        list(allowed),
        allowed[0],
        list(confidential),
        world.acme,
    )


def add_kb_member(world: World, kb: KnowledgeBase, person: Person, role: str) -> None:
    """`person` becomes a member of `kb` with `role`, as `forge_app` under the base's
    organization (like the API, without audit: the test only needs the membership)."""
    world.execute(
        kb.organization_id,
        "INSERT INTO knowledge_base_members (organization_id, knowledge_base_id, user_id, role,"
        " added_as_admin_at, created_at, updated_at) VALUES (%s, %s, %s, %s, NULL, %s, %s)",
        kb.organization_id,
        kb.id,
        person.id,
        role,
        world.now,
        world.now,
    )


def usable_for(
    client: TestClient, bases: Sequence[KnowledgeBase | uuid.UUID] | None, agent: str = "rag"
) -> httpx.Response:
    """`GET /api/agents/{agent}/models`, with `knowledge_base_ids` repeated (none if None)."""
    params = None
    if bases is not None:
        ids = [str(kb.id if isinstance(kb, KnowledgeBase) else kb) for kb in bases]
        params = {"knowledge_base_ids": ids}
    return client.get(f"/api/agents/{agent}/models", params=params)


def usable_ok(
    client: TestClient, bases: Sequence[KnowledgeBase | uuid.UUID] | None, agent: str = "rag"
) -> dict[str, Any]:
    response = usable_for(client, bases, agent)
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def ids_of(models: list[dict[str, Any]]) -> list[str]:
    return [model["id"] for model in models]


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


# --- T046: GET /api/agents/{name}/models?knowledge_base_ids=… ---


def test_confidential_base_offers_local_only(kb_world: World) -> None:
    """AC-64 (list), FR-54, FR-70: Acme allows Claude (default) and the local model; for a RAG
    conversation on « RH » (confidential), Alice gets the local model only, no usable default
    (Claude is not permitted), the scope flagged confidential, and Claude listed among the models
    left out by confidentiality alone (the explanation of FR-70). The same models for `assistant`
    are unchanged, and so is a standard scope (Carole on « Contrats »)."""
    world = kb_world
    acme_allows_claude_and_local(world)
    alice = world.client_as(world.alice, world.acme)

    body = usable_ok(alice, [world.rh])

    assert ids_of(body["models"]) == [LOCAL]
    assert body["default_model_id"] is None
    assert body["confidential_scope"] is True
    assert ids_of(body["not_permitted_for_confidential"]) == [CLAUDE]
    standard = usable_ok(world.client_as(world.carole, world.acme), [world.contrats])
    assert (ids_of(standard["models"]), standard["default_model_id"]) == ([CLAUDE, LOCAL], CLAUDE)
    assert (standard["confidential_scope"], standard["not_permitted_for_confidential"]) == (
        False,
        [],
    )
    assistant = usable_ok(alice, None, agent="assistant")
    assert ids_of(assistant["models"]) == [CLAUDE, LOCAL]
    assert (assistant["confidential_scope"], assistant["not_permitted_for_confidential"]) == (
        False,
        [],
    )


def test_strictest_level_applies_to_mixed_scope(kb_world: World) -> None:
    """AC-65 (FR-54): Alice, member of « Contrats » (standard) and « RH » (confidential): on
    « Contrats » alone, both models; on both bases, in either order, the local model only."""
    world = kb_world
    acme_allows_claude_and_local(world)
    add_kb_member(world, world.contrats, world.alice, "reader")
    alice = world.client_as(world.alice, world.acme)

    standard = usable_ok(alice, [world.contrats])
    mixed = usable_ok(alice, [world.contrats, world.rh])
    reversed_order = usable_ok(alice, [world.rh, world.contrats])

    assert (ids_of(standard["models"]), standard["confidential_scope"]) == ([CLAUDE, LOCAL], False)
    for body in (mixed, reversed_order):
        assert (ids_of(body["models"]), body["confidential_scope"]) == ([LOCAL], True)
        assert ids_of(body["not_permitted_for_confidential"]) == [CLAUDE]
        assert body["default_model_id"] is None


def test_local_model_without_tools_usable_for_rag_only(kb_world: World) -> None:
    """AC-69 (FR-42, FR-54): the local model declared without tool calls, allowed and permitted
    for confidential bases (data on the platform), is proposed for the RAG agent (on « RH » for
    Alice, on « Contrats » for Carole), and not for `assistant` (Carole)."""
    world = kb_world
    set_rules(world, [CLAUDE, NO_TOOLS], [NO_TOOLS])
    carole = world.client_as(world.carole, world.acme)

    on_rh = usable_ok(world.client_as(world.alice, world.acme), [world.rh])
    on_contrats = usable_ok(carole, [world.contrats])
    assistant = usable_ok(carole, None, agent="assistant")

    assert ids_of(on_rh["models"]) == [NO_TOOLS]
    assert ids_of(on_contrats["models"]) == [CLAUDE, NO_TOOLS]
    assert ids_of(assistant["models"]) == [CLAUDE]


def test_rag_models_require_bases_and_assistant_refuses_them(kb_world: World) -> None:
    """Plan « Routes modifiées » (FR-46, FR-51): for `rag`, 1 to `RAG_MAX_KNOWLEDGE_BASES`
    distinct bases are required (none, eleven or a duplicate: 422 `knowledge_bases_required`,
    before any base is read); a lower bound set by the operator applies too. For `assistant`,
    any base is refused (422 `knowledge_bases_not_supported`). An id that is not a UUID is a 422
    of validation."""
    world = kb_world
    eve = world.client_as(world.eve, world.acme)
    eleven = [uuid.uuid4() for _ in range(11)]

    none = usable_for(eve, None)
    too_many = usable_for(eve, eleven)
    duplicate = usable_for(eve, [world.contrats, world.contrats])
    for_assistant = usable_for(eve, [world.contrats], agent="assistant")
    not_uuid = eve.get("/api/agents/rag/models", params={"knowledge_base_ids": "abc"})
    operator_bound = usable_for(
        world.client_as(world.eve, world.acme, settings={"rag_max_knowledge_bases": 1}),
        [world.contrats, uuid.uuid4()],
    )

    for response in (none, too_many, duplicate):
        assert (response.status_code, response.json()) == (422, KNOWLEDGE_BASES_REQUIRED)
    assert (for_assistant.status_code, for_assistant.json()) == (
        422,
        KNOWLEDGE_BASES_NOT_SUPPORTED,
    )
    assert not_uuid.status_code == 422
    assert not_uuid.json()["detail"][0]["loc"] == ["query", "knowledge_base_ids", 0]
    assert (operator_bound.status_code, operator_bound.json()) == (
        422,
        {
            "code": "knowledge_bases_required",
            "message": "This agent needs 1 to 1 distinct knowledge bases.",
        },
    )


def test_rag_models_on_unreadable_base_is_not_found(kb_world: World) -> None:
    """FR-46, FR-4, FR-13 (plan « Routes à plusieurs bases »): Carole is not a member of « RH »:
    the answer of a base that does not exist, identical for an unknown id and for « Ventes » (of
    Globex), even next to « Contrats », which she can read. Bob, Admin of Acme but not a member of
    « RH », gets 403 `not_a_knowledge_base_member`, in Acme's audit log."""
    world = kb_world
    acme_allows_claude_and_local(world)
    carole = world.client_as(world.carole, world.acme)

    on_rh = usable_for(carole, [world.rh])
    with_readable = usable_for(carole, [world.contrats, world.rh])
    unknown = usable_for(carole, [uuid.uuid4()])
    other_org = usable_for(carole, [world.ventes])
    by_bob = usable_for(world.client_as(world.bob, world.acme), [world.rh])

    for response in (on_rh, with_readable, unknown, other_org):
        assert (response.status_code, response.json()) == (404, KB_NOT_FOUND)
    assert (by_bob.status_code, by_bob.json()) == (403, NOT_A_MEMBER)
    last = world.audit(world.acme)[-1]
    assert (last["actor_user_id"], last["action"], last["target_id"]) == (
        world.bob.id,
        "knowledge_base.access_denied",
        str(world.rh.id),
    )


# --- T047: starting a RAG conversation on a confidential base ---

MODEL_NOT_CONFIDENTIAL = {
    "code": "model_not_confidential",
    "message": "This model is not permitted for confidential knowledge bases in your organization.",
}
NO_CONFIDENTIAL_MODEL = {
    "code": "no_confidential_model",
    "message": (
        "No model is permitted for confidential knowledge bases in your organization. Contact an "
        "administrator."
    ),
}
DEFAULT_MODEL_UNAVAILABLE = {
    "code": "default_model_unavailable",
    "message": (
        "The default model of your organization is unavailable. Choose another model or contact "
        "an administrator."
    ),
}


def assert_run_refusal_journaled(
    world: World, person: Person, mode: str, model_id: str, provider: str, reason: str
) -> None:
    last = world.audit(world.acme)[-1]
    assert (last["actor_user_id"], last["action"], last["outcome"]) == (
        person.id,
        "agent.run",
        "denied",
    )
    assert (last["target_type"], last["target_id"]) == ("agent", "rag")
    assert last["details"] == {
        "model_id": model_id,
        "provider": provider,
        "mode": mode,
        "result": "refused",
        "reason": reason,
    }


def test_confidential_base_refuses_claude_before_execution(kb_world: World) -> None:
    """AC-64 (refusal), FR-54: Alice asks for a conversation on « RH » (confidential) with Claude,
    allowed by Acme but not permitted for confidential bases: 403 `model_not_confidential`, in
    both modes in JSON, before any model is built or called (Claude's included), before the
    question is embedded, no conversation created, the refusal journaled. Without a choice, the
    default (Claude) is not usable for this scope while the local model is: 409
    `default_model_unavailable` (the user chooses explicitly, FR-54)."""
    world = kb_world
    acme_allows_claude_and_local(world)
    world.indexed_document(world.rh, [PASSAGE])
    models = FakeModels(default=["Jamais"])
    embedder = SpyEmbedder()
    alice = world.client_as(world.alice, world.acme, models=models, embedder=embedder)
    marker = "temoinconfidentialiteforge"
    question = f"Quel est le montant associé à {marker} ?"

    for mode in MODES:
        response = rag_run(alice, [world.rh], question, mode=mode, model_id=CLAUDE)

        assert_refused_before_anything(response, 403, MODEL_NOT_CONFIDENTIAL, models)
        assert_run_refusal_journaled(
            world, world.alice, mode, CLAUDE, "anthropic", "model_not_confidential"
        )
    without_choice = rag_run(alice, [world.rh], question)

    assert_refused_before_anything(without_choice, 409, DEFAULT_MODEL_UNAVAILABLE, models)
    assert embedder.queries == []
    assert conversations_of(world, world.acme, world.alice) == []
    assert marker not in str(world.audit(world.acme)).lower()


def test_no_model_permitted_for_confidential(kb_world: World) -> None:
    """AC-68 (FR-54): Acme allows Claude only, and no model is permitted for confidential bases.
    The models usable on « RH » are none, Claude being left out by confidentiality alone; Alice
    starting a conversation on « RH » without a choice gets 409 `no_confidential_model` (the
    message of AC-68), journaled, before any model and without any conversation. With Claude
    asked for explicitly, the requested model is judged first: 403 `model_not_confidential`
    (decision (a) after T042)."""
    world = kb_world
    world.indexed_document(world.rh, [PASSAGE])
    models = FakeModels(default=["Jamais"])
    alice = world.client_as(world.alice, world.acme, models=models)

    listed = usable_ok(alice, [world.rh])
    responses = {mode: rag_run(alice, [world.rh], mode=mode) for mode in MODES}
    explicit = rag_run(alice, [world.rh], model_id=CLAUDE)

    assert (listed["models"], listed["default_model_id"], listed["confidential_scope"]) == (
        [],
        None,
        True,
    )
    assert ids_of(listed["not_permitted_for_confidential"]) == [CLAUDE]
    for response in responses.values():
        assert_refused_before_anything(response, 409, NO_CONFIDENTIAL_MODEL, models)
    assert_refused_before_anything(explicit, 403, MODEL_NOT_CONFIDENTIAL, models)
    entries = [e for e in world.audit(world.acme) if e["action"] == "agent.run"]
    assert [(e["outcome"], e["details"]["reason"], e["details"]["mode"]) for e in entries] == [
        ("denied", "no_confidential_model", "invoke"),
        ("denied", "no_confidential_model", "stream"),
        ("denied", "model_not_confidential", "invoke"),
    ]
    assert entries[0]["details"]["model_id"] is None
    assert conversations_of(world, world.acme, world.alice) == []


def test_admin_permits_external_model_then_alice_starts_with_claude(kb_world: World) -> None:
    """AC-67 (US-8, FR-53, FR-54): once Bob makes Claude permitted for confidential bases, the
    models usable on « RH » are Claude (the default) and the local model, and Alice starts a
    conversation on « RH » with Claude: Claude answers once from a passage of « RH », and the
    conversation has Claude as its model and « RH » as its only base."""
    world = kb_world
    acme_allows_claude_and_local(world)
    document = world.indexed_document(world.rh, [PASSAGE])
    bob = world.client_as(world.bob, world.acme)
    assert bob.put("/api/organization/models", json=rules_body([LOCAL, CLAUDE])).status_code == 200
    models = FakeModels(by_model={CLAUDE: [cited(document.chunks[0])]})
    alice = world.client_as(world.alice, world.acme, models=models)

    listed = usable_ok(alice, [world.rh])
    response = rag_run(alice, [world.rh], model_id=CLAUDE)

    assert (ids_of(listed["models"]), listed["default_model_id"]) == ([CLAUDE, LOCAL], CLAUDE)
    assert listed["not_permitted_for_confidential"] == []
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["model"], body["output"]) == (CLAUDE_REF, "Le préavis est de trois mois [1].")
    assert models.calls == [CLAUDE]
    [conversation] = conversations_of(world, world.acme, world.alice)
    assert (str(conversation["id"]), conversation["model_id"]) == (body["thread_id"], CLAUDE)
    assert conversation_bases(world, world.alice, body["thread_id"]) == {world.rh.id}


# --- T049: the level is checked again at each message ---


def test_level_change_blocks_running_conversation_without_fallback(kb_world: World) -> None:
    """AC-66 (FR-55, FR-56): Eve talks with Claude about « Contrats » (standard); Carole, its base
    Owner, makes it confidential; Eve's next message is refused before execution (409
    `conversation_model_not_confidential`, journaled), no model is called, the local model
    (permitted for confidential bases) is not substituted, and Eve did not sign in again; the
    change is in Acme's log. Carole makes it standard again: Eve starts a new conversation with
    Claude. Eve, a reader, may not change the level herself (refused, unchanged)."""
    world = kb_world
    acme_allows_claude_and_local(world)
    document = world.indexed_document(world.contrats, [PASSAGE])
    models = FakeModels(by_model={CLAUDE: [cited(document.chunks[0])] * 2, LOCAL: ["Jamais"]})
    eve = world.client_as(world.eve, world.acme, models=models)
    carole = world.client_as(world.carole, world.acme)
    first = rag_run(eve, [world.contrats])
    assert first.status_code == 200, first.text
    thread_id = first.json()["thread_id"]

    made_confidential = carole.put(
        f"/api/knowledge-bases/{world.contrats.id}/level", json={"level": "confidential"}
    )
    refused = [
        rag_run(eve, None, "Et la durée ?", mode=mode, thread_id=thread_id) for mode in MODES
    ]

    assert made_confidential.status_code == 200, made_confidential.text
    status, message = REFUSALS["conversation_model_not_confidential"]
    for response in refused:
        assert response.status_code == status == 409, response.text
        assert response.headers["content-type"] == "application/json"
        assert response.json() == {
            "code": "conversation_model_not_confidential",
            "message": message,
        }
    assert models.calls == [CLAUDE] and LOCAL not in models.built
    runs = [e for e in world.audit(world.acme) if e["action"] == "agent.run"]
    assert [(e["outcome"], e["details"]["model_id"], e["details"].get("reason")) for e in runs] == [
        ("success", CLAUDE, None),
        ("denied", CLAUDE, "conversation_model_not_confidential"),
        ("denied", CLAUDE, "conversation_model_not_confidential"),
    ]
    [change] = [e for e in world.audit(world.acme) if e["action"] == "knowledge_base.level_changed"]
    assert (change["actor_user_id"], change["details"]) == (
        world.carole.id,
        {"from_level": "standard", "to_level": "confidential"},
    )
    assert eve.get("/api/auth/session").status_code == 200

    back = carole.put(f"/api/knowledge-bases/{world.contrats.id}/level", json={"level": "standard"})
    again = rag_run(eve, [world.contrats], model_id=CLAUDE)
    by_eve = eve.put(
        f"/api/knowledge-bases/{world.contrats.id}/level", json={"level": "confidential"}
    )

    assert back.status_code == 200, back.text
    assert again.status_code == 200, again.text
    assert again.json()["model"] == CLAUDE_REF and again.json()["thread_id"] != thread_id
    assert models.calls == [CLAUDE, CLAUDE]
    assert by_eve.status_code == 403, by_eve.text
    level = world.query(
        world.acme, "SELECT level FROM knowledge_bases WHERE id = %s", world.contrats.id
    )
    assert level == [{"level": "standard"}]


def test_drive_documents_follow_confidential_rules(drive_world: World) -> None:
    """AC-52, FR-50: a Drive folder mounted on « RH » (confidential): Claude is refused before
    anything, Google included; with the local model, the Drive passage Alice may read is given."""
    from tests.api.test_drive_intersection import index_drive, received

    world = drive_world
    acme_allows_claude_and_local(world)
    world.connect_drive(world.alice)
    contract = world.drive.framework_contract  # shared with Alice
    indexed = index_drive(world, [(contract, "Montant ZORGLUB du contrat")], kb=world.rh)
    assert world.fake_drive is not None
    world.fake_drive.clear_requests()
    models = FakeModels(default=["[NOT_FOUND]"])
    alice = world.client_as(world.alice, world.acme, models=models)

    refused = rag_run(alice, [world.rh], "Montant ZORGLUB ?", model_id=CLAUDE)
    assert_refused_before_anything(refused, 403, MODEL_NOT_CONFIDENTIAL, models)
    assert world.fake_drive.requests == []

    allowed = rag_run(alice, [world.rh], "Montant ZORGLUB ?", model_id=LOCAL)
    assert allowed.status_code == 200, allowed.text
    assert set(models.calls) == {LOCAL}
    assert indexed.texts[contract.id] in received(models)
    assert {r.account for r in world.fake_drive.requests} == {world.alice.email}
