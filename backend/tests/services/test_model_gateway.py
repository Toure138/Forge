"""Model gateway service (`app/services/model_gateway.py`, spec 003): the model rules of the active
organization (read, update, audit before / after).

Run on `forge_test` through `RequestDb`, like the API, on the SQL-level world of
`tests/db/conftest.py` (Acme and Globex; initial rules: Claude Opus 5.5 only, by default). The
catalog is `TEST_CATALOG`; with `settings_for_tests()`, every provider is configured.
"""

import inspect
import uuid
from collections.abc import Sequence
from typing import Any

import psycopg
import pytest

from app.agents.registry import AGENTS
from app.core.config import Settings
from app.core.errors import ApiError
from app.core.llm import PLATFORM_CATALOG, ModelEntry, model_status
from app.core.llm.catalog import Capability
from app.services import model_gateway
from app.services.model_gateway import (
    ModelRefusal,
    ModelRules,
    RefusalCode,
    decide,
    usable_models,
)
from tests.conftest import RequestDbFactory, settings_for_tests
from tests.db.conftest import DEFAULT_MODEL_ID, TwoOrgs, set_context
from tests.fakes.catalog import TEST_CATALOG
from tests.fakes.clock import FakeClock

CLAUDE = DEFAULT_MODEL_ID  # "anthropic:claude-opus-5-5"
GEMINI = "google_genai:gemini-test"
OPENAI = "openai:gpt-test"
RETIRED = "anthropic:claude-retired-test"
NO_TOOLS = "ollama:local-notools"


def set_rules(
    pg_app: psycopg.Connection, org: uuid.UUID, allowed: Sequence[str], default: str
) -> None:
    """Rules written as `forge_app` under the organization's context (committed at once)."""
    set_context(pg_app, org=org)
    pg_app.execute(
        "UPDATE organizations SET allowed_model_ids = %s, default_model_id = %s WHERE id = %s",
        (list(allowed), default, org),
    )
    pg_app.commit()


def rules_of(pg_app: psycopg.Connection, org: uuid.UUID) -> tuple[list[str], str]:
    set_context(pg_app, org=org)
    row = pg_app.execute(
        "SELECT allowed_model_ids, default_model_id FROM organizations WHERE id = %s", (org,)
    ).fetchone()
    pg_app.commit()
    assert row is not None
    return row[0], row[1]


def audit_rows(pg_app: psycopg.Connection, org: uuid.UUID) -> list[tuple[Any, ...]]:
    set_context(pg_app, org=org)
    rows = pg_app.execute(
        "SELECT actor_user_id, action, target_type, target_id, outcome, details, occurred_at"
        " FROM audit_events WHERE organization_id = %s ORDER BY id",
        (org,),
    ).fetchall()
    pg_app.commit()
    return rows


async def read(factory: RequestDbFactory, two_orgs: TwoOrgs, org: uuid.UUID) -> ModelRules:
    async with factory() as db:
        await db.set_user(two_orgs.alice, "alice@example.com")
        await db.set_organization(org)
        return await model_gateway.read_rules(db)


async def update(
    factory: RequestDbFactory,
    two_orgs: TwoOrgs,
    *,
    allowed: Sequence[str],
    default: str,
    settings: Settings | None = None,
    clock: FakeClock | None = None,
) -> ModelRules:
    """`update_rules` in Acme, as Alice, in one request transaction."""
    async with factory() as db:
        await db.set_user(two_orgs.alice, "alice@example.com")
        await db.set_organization(two_orgs.acme)
        return await model_gateway.update_rules(
            db,
            allowed=allowed,
            default=default,
            catalog=TEST_CATALOG,
            settings=settings or settings_for_tests(),
            now=(clock or FakeClock()).now(),
        )


async def test_read_rules_returns_active_org_rules(
    two_orgs: TwoOrgs, request_db_factory: RequestDbFactory, pg_app: psycopg.Connection
) -> None:
    set_rules(pg_app, two_orgs.acme, [CLAUDE, GEMINI], GEMINI)
    set_rules(pg_app, two_orgs.globex, [OPENAI], OPENAI)

    assert await read(request_db_factory, two_orgs, two_orgs.acme) == ModelRules(
        allowed_model_ids=(CLAUDE, GEMINI), default_model_id=GEMINI
    )
    assert await read(request_db_factory, two_orgs, two_orgs.globex) == ModelRules(
        allowed_model_ids=(OPENAI,), default_model_id=OPENAI
    )


INVALID_RULES = {
    # FR-11, AC-9: a model ADDED to the rules must be available in the catalog.
    "added_not_configured": ([CLAUDE, GEMINI], CLAUDE, {"google_api_key": None}),
    "added_retired": ([CLAUDE, RETIRED], CLAUDE, {}),
    "added_unknown": ([CLAUDE, "openai:not-in-the-catalog"], CLAUDE, {}),
    # R2: a NEW default must be available too, even when it is already allowed.
    "new_default_not_available": ([CLAUDE, GEMINI], GEMINI, {"google_api_key": None}),
}


@pytest.mark.parametrize(
    ("allowed", "default", "overrides"), INVALID_RULES.values(), ids=INVALID_RULES.keys()
)
async def test_update_rules_refuses_invalid_rules_without_change(
    two_orgs: TwoOrgs,
    request_db_factory: RequestDbFactory,
    pg_app: psycopg.Connection,
    allowed: list[str],
    default: str,
    overrides: dict[str, Any],
) -> None:
    """409 `model_not_available`; neither the rules nor the audit log change."""
    if default == GEMINI:  # Gemini already allowed (and still allowed), but not the default
        set_rules(pg_app, two_orgs.acme, [CLAUDE, GEMINI], CLAUDE)
    rules_before, audit_before = rules_of(pg_app, two_orgs.acme), audit_rows(pg_app, two_orgs.acme)

    with pytest.raises(ApiError) as refused:
        await update(
            request_db_factory,
            two_orgs,
            allowed=allowed,
            default=default,
            settings=settings_for_tests(**overrides),
        )

    assert (refused.value.status_code, refused.value.code) == (409, "model_not_available")
    assert "canary" not in refused.value.message
    assert rules_of(pg_app, two_orgs.acme) == rules_before
    assert audit_rows(pg_app, two_orgs.acme) == audit_before


BROKEN_INVARIANTS = {
    "none_allowed": ([], CLAUDE),
    "over_50": ([f"openai:model-{n}" for n in range(51)], "openai:model-0"),
    "default_not_allowed": ([CLAUDE], GEMINI),
    "duplicate": ([CLAUDE, CLAUDE], CLAUDE),
}


@pytest.mark.parametrize(
    ("allowed", "default"), BROKEN_INVARIANTS.values(), ids=BROKEN_INVARIANTS.keys()
)
async def test_update_rules_checks_invariants_before_writing(
    two_orgs: TwoOrgs,
    request_db_factory: RequestDbFactory,
    pg_app: psycopg.Connection,
    allowed: list[str],
    default: str,
) -> None:
    """FR-10, second of the three checks (schema, service, CHECK constraint): refused by the
    service with a clear 422 before any write, never a database CheckViolation (a 500)."""
    rules_before, audit_before = rules_of(pg_app, two_orgs.acme), audit_rows(pg_app, two_orgs.acme)

    with pytest.raises(ApiError) as refused:
        await update(request_db_factory, two_orgs, allowed=allowed, default=default)

    assert (refused.value.status_code, refused.value.code) == (422, "invalid_model_rules")
    assert rules_of(pg_app, two_orgs.acme) == rules_before
    assert audit_rows(pg_app, two_orgs.acme) == audit_before


async def test_update_rules_keeps_allowed_model_that_became_unavailable(
    two_orgs: TwoOrgs, request_db_factory: RequestDbFactory, pg_app: psycopg.Connection
) -> None:
    """R2, FR-24: a model already allowed may stay allowed once unavailable (the organization
    stays in charge of its list), and so may the current default; only additions and a NEW
    default must be available."""
    set_rules(pg_app, two_orgs.acme, [CLAUDE, GEMINI], GEMINI)
    no_gemini = settings_for_tests(google_api_key=None)

    rules = await update(
        request_db_factory,
        two_orgs,
        allowed=[CLAUDE, GEMINI, OPENAI],
        default=GEMINI,
        settings=no_gemini,
    )

    assert rules == ModelRules(allowed_model_ids=(CLAUDE, GEMINI, OPENAI), default_model_id=GEMINI)
    assert rules_of(pg_app, two_orgs.acme) == ([CLAUDE, GEMINI, OPENAI], GEMINI)


async def test_update_rules_audits_before_and_after(
    two_orgs: TwoOrgs, request_db_factory: RequestDbFactory, pg_app: psycopg.Connection
) -> None:
    """FR-15: author, date (the injected clock) and the rules before and after, as flat
    `details` (comma-separated ids: model ids contain no comma)."""
    clock = FakeClock()
    clock.advance(days=3, minutes=7)
    audit_before = audit_rows(pg_app, two_orgs.acme)

    rules = await update(
        request_db_factory, two_orgs, allowed=[CLAUDE, GEMINI], default=GEMINI, clock=clock
    )

    assert rules == ModelRules(allowed_model_ids=(CLAUDE, GEMINI), default_model_id=GEMINI)
    assert rules_of(pg_app, two_orgs.acme) == ([CLAUDE, GEMINI], GEMINI)
    assert audit_rows(pg_app, two_orgs.acme) == [
        *audit_before,
        (
            two_orgs.alice,
            "models.rules_updated",
            "organization",
            str(two_orgs.acme),
            "success",
            {
                "from_allowed_model_ids": CLAUDE,
                "from_default_model_id": CLAUDE,
                "to_allowed_model_ids": f"{CLAUDE},{GEMINI}",
                "to_default_model_id": GEMINI,
            },
            clock.now(),
        ),
    ]
    assert audit_rows(pg_app, two_orgs.globex)[-1][1] != "models.rules_updated"


@pytest.mark.parametrize(
    "allowed", [[CLAUDE, GEMINI], [GEMINI, CLAUDE]], ids=["same_order", "reordered"]
)
async def test_update_rules_without_change_writes_no_audit(
    two_orgs: TwoOrgs,
    request_db_factory: RequestDbFactory,
    pg_app: psycopg.Connection,
    allowed: list[str],
) -> None:
    """The same rules (the allowed models are a set: their order is no change) write nothing."""
    set_rules(pg_app, two_orgs.acme, [CLAUDE, GEMINI], CLAUDE)
    audit_before = audit_rows(pg_app, two_orgs.acme)

    rules = await update(request_db_factory, two_orgs, allowed=allowed, default=CLAUDE)

    assert rules == ModelRules(allowed_model_ids=(CLAUDE, GEMINI), default_model_id=CLAUDE)
    assert rules_of(pg_app, two_orgs.acme) == ([CLAUDE, GEMINI], CLAUDE)
    assert audit_rows(pg_app, two_orgs.acme) == audit_before


async def test_update_rules_does_not_check_capabilities(
    two_orgs: TwoOrgs, request_db_factory: RequestDbFactory, pg_app: psycopg.Connection
) -> None:
    """AC-23: a model without tool calls can be allowed (and be the default); it is only kept out
    of the agents that need tools, when choosing (`decide`, phase 4)."""
    rules = await update(request_db_factory, two_orgs, allowed=[CLAUDE, NO_TOOLS], default=NO_TOOLS)

    assert rules == ModelRules(allowed_model_ids=(CLAUDE, NO_TOOLS), default_model_id=NO_TOOLS)
    assert rules_of(pg_app, two_orgs.acme) == ([CLAUDE, NO_TOOLS], NO_TOOLS)


# --- decide() and usable_models(): pure functions, no database, no network (T020) ---

LOCAL = "ollama:local-test"
TOOLS: frozenset[Capability] = frozenset({"tools"})
NONE_REQUIRED: frozenset[Capability] = frozenset()


def make_rules(*allowed: str, default: str | None = None) -> ModelRules:
    return ModelRules(allowed_model_ids=allowed, default_model_id=default or allowed[0])


def run_decide(
    model_rules: ModelRules,
    *,
    requested: str | None = None,
    conversation: str | None = None,
    required: frozenset[Capability] = TOOLS,
    settings: Settings | None = None,
) -> ModelEntry | ModelRefusal:
    return decide(
        rules=model_rules,
        catalog=TEST_CATALOG,
        settings=settings or settings_for_tests(),
        required=required,
        requested_model_id=requested,
        conversation_model_id=conversation,
    )


def refusal(code: RefusalCode, model_id: str | None) -> ModelRefusal:
    return ModelRefusal(code=code, model_id=model_id)


ACME_RULES = make_rules(CLAUDE, GEMINI)  # AC-18: Claude (default) and Gemini
GEMINI_DECONFIGURED: dict[str, Any] = {"google_api_key": None}

# One row per situation of the plan's table « Décision unique », plus the cases listed by T020:
# (rules, decide arguments, settings overrides, expected entry id or refusal).
DECISIONS: dict[str, tuple[ModelRules, dict[str, Any], dict[str, Any], str | ModelRefusal]] = {
    "conversation_other_model_requested": (
        ACME_RULES,
        {"conversation": CLAUDE, "requested": GEMINI},
        {},
        refusal("conversation_model_fixed", GEMINI),
    ),
    "conversation_model_no_longer_allowed": (
        make_rules(CLAUDE),
        {"conversation": GEMINI},
        {},
        refusal("conversation_model_unavailable", GEMINI),
    ),
    "conversation_model_retired": (
        make_rules(CLAUDE, RETIRED),
        {"conversation": RETIRED},
        {},
        refusal("conversation_model_unavailable", RETIRED),
    ),
    "conversation_model_provider_not_configured": (
        ACME_RULES,
        {"conversation": GEMINI},
        GEMINI_DECONFIGURED,
        refusal("conversation_model_unavailable", GEMINI),
    ),
    "conversation_model_incompatible": (
        make_rules(CLAUDE, NO_TOOLS),
        {"conversation": NO_TOOLS},
        {},
        refusal("conversation_model_unavailable", NO_TOOLS),
    ),
    "conversation_model_usable": (ACME_RULES, {"conversation": GEMINI}, {}, GEMINI),
    "conversation_same_model_requested": (
        ACME_RULES,
        {"conversation": GEMINI, "requested": GEMINI},
        {},
        GEMINI,
    ),
    "new_requested_usable": (ACME_RULES, {"requested": GEMINI}, {}, GEMINI),
    "new_requested_unknown": (
        ACME_RULES,
        {"requested": "openai:does-not-exist"},
        {},
        refusal("model_not_allowed", "openai:does-not-exist"),
    ),
    "new_requested_not_allowed": (
        ACME_RULES,
        {"requested": OPENAI},
        {},
        refusal("model_not_allowed", OPENAI),
    ),
    # Allowed only in another organization: `rules` are the active organization's, nothing else.
    "new_requested_allowed_only_elsewhere": (
        make_rules(CLAUDE),
        {"requested": OPENAI},
        {},
        refusal("model_not_allowed", OPENAI),
    ),
    "new_requested_retired": (
        make_rules(CLAUDE, RETIRED),
        {"requested": RETIRED},
        {},
        refusal("model_not_allowed", RETIRED),
    ),
    "new_requested_provider_not_configured": (
        ACME_RULES,
        {"requested": GEMINI},
        GEMINI_DECONFIGURED,
        refusal("model_not_allowed", GEMINI),
    ),
    "new_requested_incompatible": (
        make_rules(CLAUDE, NO_TOOLS),
        {"requested": NO_TOOLS},
        {},
        refusal("model_not_allowed", NO_TOOLS),
    ),
    "new_no_choice_no_usable_model": (
        make_rules(NO_TOOLS),
        {},
        {},
        refusal("no_usable_model", None),
    ),
    "new_no_choice_default_unusable": (
        make_rules(CLAUDE, GEMINI, default=GEMINI),
        {},
        GEMINI_DECONFIGURED,
        refusal("default_model_unavailable", GEMINI),
    ),
    "new_no_choice_default_incompatible": (
        make_rules(CLAUDE, NO_TOOLS, default=NO_TOOLS),
        {},
        {},
        refusal("default_model_unavailable", NO_TOOLS),
    ),
    "new_no_choice_default_usable": (ACME_RULES, {}, {}, CLAUDE),
    "new_no_choice_agent_without_requirement": (
        make_rules(NO_TOOLS),
        {"required": NONE_REQUIRED},
        {},
        NO_TOOLS,
    ),
}


@pytest.mark.parametrize("case", list(DECISIONS))
def test_decide(case: str) -> None:
    """Plan « Décision unique » (FR-16 to FR-20, FR-25, FR-30): one row per situation."""
    model_rules, kwargs, overrides, expected = DECISIONS[case]

    result = run_decide(model_rules, settings=settings_for_tests(**overrides), **kwargs)

    if isinstance(expected, ModelRefusal):
        assert result == expected
    else:
        assert result == TEST_CATALOG.require(expected)


def test_usable_models_are_allowed_available_and_compatible() -> None:
    """FR-16, FR-20: allowed AND in the catalog AND available AND with the required capabilities,
    in catalog order (not the order of the rules)."""
    model_rules = make_rules(
        LOCAL, NO_TOOLS, RETIRED, "openai:unknown", GEMINI, CLAUDE, default=GEMINI
    )

    usable = usable_models(model_rules, TEST_CATALOG, settings_for_tests(), TOOLS)
    without_gemini = usable_models(
        model_rules, TEST_CATALOG, settings_for_tests(**GEMINI_DECONFIGURED), TOOLS
    )
    anything = usable_models(model_rules, TEST_CATALOG, settings_for_tests(), NONE_REQUIRED)

    assert [entry.id for entry in usable] == [CLAUDE, GEMINI, LOCAL]
    assert [entry.id for entry in without_gemini] == [CLAUDE, LOCAL]
    assert [entry.id for entry in anything] == [CLAUDE, GEMINI, LOCAL, NO_TOOLS]


def test_decide_takes_no_content() -> None:
    """FR-22, AC-24 (signature): the decision sees the rules, the catalog, the configuration, the
    agent's capabilities and the user's explicit choice, nothing else: no message, prompt or tool
    output can reach it."""
    parameters = inspect.signature(decide).parameters

    assert list(parameters) == [
        "rules",
        "catalog",
        "settings",
        "required",
        "requested_model_id",
        "conversation_model_id",
    ]
    assert all(p.kind is inspect.Parameter.KEYWORD_ONLY for p in parameters.values())


def test_decide_never_substitutes_another_model() -> None:
    """FR-19, FR-25: an unusable default is refused, even when another model is usable; never the
    other one (nor the first one that works)."""
    model_rules = make_rules(CLAUDE, GEMINI, LOCAL, default=GEMINI)
    settings = settings_for_tests(**GEMINI_DECONFIGURED)
    assert usable_models(model_rules, TEST_CATALOG, settings, TOOLS)  # others are usable

    assert run_decide(model_rules, settings=settings) == refusal(
        "default_model_unavailable", GEMINI
    )
    assert run_decide(model_rules, conversation=GEMINI, settings=settings) == refusal(
        "conversation_model_unavailable", GEMINI
    )
    assert run_decide(model_rules, requested=GEMINI, settings=settings) == refusal(
        "model_not_allowed", GEMINI
    )


def test_platform_local_model_is_not_usable_for_assistant() -> None:
    """FR-20, AC-23 on the REAL catalog entry (decision Q4 revised on 2026-11-27): the local model,
    declared without tool calls, is not usable for `assistant` (which requires them), and asking
    for it explicitly is refused like a model that is not allowed."""
    local = "ollama:qwen3:1.7b"
    required = AGENTS["assistant"].required_capabilities
    model_rules = make_rules(CLAUDE, local)
    settings = settings_for_tests(ollama_base_url="http://127.0.0.1:11434")
    assert model_status(PLATFORM_CATALOG.require(local), settings) == "available"

    usable = usable_models(model_rules, PLATFORM_CATALOG, settings, required)
    chosen = decide(
        rules=model_rules,
        catalog=PLATFORM_CATALOG,
        settings=settings,
        required=required,
        requested_model_id=local,
        conversation_model_id=None,
    )

    assert [entry.id for entry in usable] == [CLAUDE]
    assert chosen == refusal("model_not_allowed", local)


def test_conversation_model_absent_from_catalog_is_unavailable() -> None:
    """Point left open in phase 3 (tasks.md, T017): an id allowed in the database but absent from
    the catalog is unavailable for the decision (never built, never replaced by another)."""
    gone = "anthropic:claude-gone"
    model_rules = make_rules(CLAUDE, gone)

    assert run_decide(model_rules, conversation=gone) == refusal(
        "conversation_model_unavailable", gone
    )
    assert run_decide(model_rules, requested=gone) == refusal("model_not_allowed", gone)
    assert run_decide(make_rules(gone, CLAUDE)) == refusal("default_model_unavailable", gone)
    usable = usable_models(model_rules, TEST_CATALOG, settings_for_tests(), TOOLS)
    assert [entry.id for entry in usable] == [CLAUDE]
