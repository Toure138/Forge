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
from app.api.routes.agents import REFUSALS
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
    not_permitted_for_confidential,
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
LOCAL = "ollama:local-test"
UNPRICED = "openai:gpt-unpriced-test"  # paid, at a price that is not known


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


def confidential_of(pg_app: psycopg.Connection, org: uuid.UUID) -> list[str]:
    set_context(pg_app, org=org)
    row = pg_app.execute(
        "SELECT confidential_model_ids FROM organizations WHERE id = %s", (org,)
    ).fetchone()
    pg_app.commit()
    assert row is not None
    return list(row[0])


def set_confidential(
    pg_app: psycopg.Connection, org: uuid.UUID, confidential: Sequence[str]
) -> None:
    set_context(pg_app, org=org)
    pg_app.execute(
        "UPDATE organizations SET confidential_model_ids = %s WHERE id = %s",
        (list(confidential), org),
    )
    pg_app.commit()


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
    confidential: Sequence[str] = (),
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
            confidential=confidential,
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
        allowed_model_ids=(CLAUDE, GEMINI), default_model_id=GEMINI, confidential_model_ids=()
    )
    assert await read(request_db_factory, two_orgs, two_orgs.globex) == ModelRules(
        allowed_model_ids=(OPENAI,), default_model_id=OPENAI, confidential_model_ids=()
    )


async def test_read_rules_includes_confidential_ids(
    two_orgs: TwoOrgs, request_db_factory: RequestDbFactory, pg_app: psycopg.Connection
) -> None:
    """Spec 004, FR-53: the rules carry the models permitted for confidential bases, in the order
    stored, each organization its own."""
    set_context(pg_app, org=two_orgs.acme)
    pg_app.execute(
        "UPDATE organizations SET allowed_model_ids = %s, default_model_id = %s,"
        " confidential_model_ids = %s WHERE id = %s",
        ([CLAUDE, NO_TOOLS, LOCAL], CLAUDE, [LOCAL, CLAUDE], two_orgs.acme),
    )
    pg_app.commit()

    assert await read(request_db_factory, two_orgs, two_orgs.acme) == ModelRules(
        allowed_model_ids=(CLAUDE, NO_TOOLS, LOCAL),
        default_model_id=CLAUDE,
        confidential_model_ids=(LOCAL, CLAUDE),
    )
    globex = await read(request_db_factory, two_orgs, two_orgs.globex)
    assert globex.confidential_model_ids == ()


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


BROKEN_INVARIANTS: dict[str, tuple[list[str], str, list[str]]] = {
    "none_allowed": ([], CLAUDE, []),
    "over_50": ([f"openai:model-{n}" for n in range(51)], "openai:model-0", []),
    "default_not_allowed": ([CLAUDE], GEMINI, []),
    "duplicate": ([CLAUDE, CLAUDE], CLAUDE, []),
    # Spec 004 (FR-53, RP8): the models permitted for confidential bases are allowed models, once.
    "confidential_not_allowed": ([CLAUDE], CLAUDE, [GEMINI]),
    "confidential_removed_from_allowed": ([GEMINI], GEMINI, [GEMINI, CLAUDE]),
    "confidential_duplicate": ([CLAUDE, GEMINI], CLAUDE, [GEMINI, GEMINI]),
}


@pytest.mark.parametrize(
    ("allowed", "default", "confidential"),
    BROKEN_INVARIANTS.values(),
    ids=BROKEN_INVARIANTS.keys(),
)
async def test_update_rules_checks_invariants_before_writing(
    two_orgs: TwoOrgs,
    request_db_factory: RequestDbFactory,
    pg_app: psycopg.Connection,
    allowed: list[str],
    default: str,
    confidential: list[str],
) -> None:
    """FR-10, second of the three checks (schema, service, CHECK constraint): refused by the
    service with a clear 422 before any write, never a database CheckViolation (a 500)."""
    set_confidential(pg_app, two_orgs.acme, [CLAUDE])
    rules_before, audit_before = rules_of(pg_app, two_orgs.acme), audit_rows(pg_app, two_orgs.acme)

    with pytest.raises(ApiError) as refused:
        await update(
            request_db_factory,
            two_orgs,
            allowed=allowed,
            default=default,
            confidential=confidential,
        )

    assert (refused.value.status_code, refused.value.code) == (422, "invalid_model_rules")
    assert rules_of(pg_app, two_orgs.acme) == rules_before
    assert confidential_of(pg_app, two_orgs.acme) == [CLAUDE]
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

    assert rules == ModelRules(
        allowed_model_ids=(CLAUDE, GEMINI, OPENAI),
        default_model_id=GEMINI,
        confidential_model_ids=(),
    )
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
        request_db_factory,
        two_orgs,
        allowed=[CLAUDE, GEMINI],
        default=GEMINI,
        confidential=[GEMINI],
        clock=clock,
    )

    assert rules == ModelRules(
        allowed_model_ids=(CLAUDE, GEMINI),
        default_model_id=GEMINI,
        confidential_model_ids=(GEMINI,),
    )
    assert rules_of(pg_app, two_orgs.acme) == ([CLAUDE, GEMINI], GEMINI)
    assert confidential_of(pg_app, two_orgs.acme) == [GEMINI]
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
                "from_confidential_model_ids": "",
                "to_confidential_model_ids": GEMINI,
            },
            clock.now(),
        ),
    ]
    assert audit_rows(pg_app, two_orgs.globex)[-1][1] != "models.rules_updated"


@pytest.mark.parametrize(
    ("allowed", "confidential"),
    [([CLAUDE, GEMINI], [CLAUDE, GEMINI]), ([GEMINI, CLAUDE], [GEMINI, CLAUDE])],
    ids=["same_order", "reordered"],
)
async def test_update_rules_without_change_writes_no_audit(
    two_orgs: TwoOrgs,
    request_db_factory: RequestDbFactory,
    pg_app: psycopg.Connection,
    allowed: list[str],
    confidential: list[str],
) -> None:
    """The same rules (the allowed models and the permitted ones are sets: their order is no
    change) write nothing."""
    set_rules(pg_app, two_orgs.acme, [CLAUDE, GEMINI], CLAUDE)
    set_confidential(pg_app, two_orgs.acme, [CLAUDE, GEMINI])
    audit_before = audit_rows(pg_app, two_orgs.acme)

    rules = await update(
        request_db_factory, two_orgs, allowed=allowed, default=CLAUDE, confidential=confidential
    )

    assert rules == ModelRules(
        allowed_model_ids=(CLAUDE, GEMINI),
        default_model_id=CLAUDE,
        confidential_model_ids=(CLAUDE, GEMINI),
    )
    assert rules_of(pg_app, two_orgs.acme) == ([CLAUDE, GEMINI], CLAUDE)
    assert confidential_of(pg_app, two_orgs.acme) == [CLAUDE, GEMINI]
    assert audit_rows(pg_app, two_orgs.acme) == audit_before


async def test_update_rules_confidential_change_alone_is_a_change(
    two_orgs: TwoOrgs, request_db_factory: RequestDbFactory, pg_app: psycopg.Connection
) -> None:
    """FR-53 (spec 004): permitting an allowed model for confidential bases, the allowed models and
    the default unchanged, is stored and audited with the lists before and after. No availability
    is required for it (the model is already allowed: R2 of spec 003)."""
    set_rules(pg_app, two_orgs.acme, [CLAUDE, GEMINI], CLAUDE)
    set_confidential(pg_app, two_orgs.acme, [GEMINI])

    rules = await update(
        request_db_factory,
        two_orgs,
        allowed=[CLAUDE, GEMINI],
        default=CLAUDE,
        confidential=[CLAUDE, GEMINI],
        settings=settings_for_tests(google_api_key=None),
    )

    assert rules.confidential_model_ids == (CLAUDE, GEMINI)
    assert confidential_of(pg_app, two_orgs.acme) == [CLAUDE, GEMINI]
    last = audit_rows(pg_app, two_orgs.acme)[-1]
    assert (last[1], last[5]) == (
        "models.rules_updated",
        {
            "from_allowed_model_ids": f"{CLAUDE},{GEMINI}",
            "from_default_model_id": CLAUDE,
            "to_allowed_model_ids": f"{CLAUDE},{GEMINI}",
            "to_default_model_id": CLAUDE,
            "from_confidential_model_ids": GEMINI,
            "to_confidential_model_ids": f"{CLAUDE},{GEMINI}",
        },
    )


async def test_update_rules_removed_model_leaves_confidential_list(
    two_orgs: TwoOrgs, request_db_factory: RequestDbFactory, pg_app: psycopg.Connection
) -> None:
    """FR-53, RP8 (spec 004): a model removed from the allowed ones leaves the permitted ones with
    it (the body says so: it is not sent there); never a CheckViolation of
    `ck_organizations_confidential_models` (the 500 noted after T006)."""
    set_rules(pg_app, two_orgs.acme, [CLAUDE, LOCAL], CLAUDE)
    set_confidential(pg_app, two_orgs.acme, [LOCAL])

    rules = await update(request_db_factory, two_orgs, allowed=[CLAUDE], default=CLAUDE)

    assert rules == ModelRules(
        allowed_model_ids=(CLAUDE,), default_model_id=CLAUDE, confidential_model_ids=()
    )
    assert rules_of(pg_app, two_orgs.acme) == ([CLAUDE], CLAUDE)
    assert confidential_of(pg_app, two_orgs.acme) == []


async def test_update_rules_does_not_check_capabilities(
    two_orgs: TwoOrgs, request_db_factory: RequestDbFactory, pg_app: psycopg.Connection
) -> None:
    """AC-23: a model without tool calls can be allowed (and be the default); it is only kept out
    of the agents that need tools, when choosing (`decide`, phase 4)."""
    rules = await update(request_db_factory, two_orgs, allowed=[CLAUDE, NO_TOOLS], default=NO_TOOLS)

    assert rules == ModelRules(
        allowed_model_ids=(CLAUDE, NO_TOOLS), default_model_id=NO_TOOLS, confidential_model_ids=()
    )
    assert rules_of(pg_app, two_orgs.acme) == ([CLAUDE, NO_TOOLS], NO_TOOLS)


# --- decide() and usable_models(): pure functions, no database, no network (T020) ---

TOOLS: frozenset[Capability] = frozenset({"tools"})
NONE_REQUIRED: frozenset[Capability] = frozenset()


def make_rules(
    *allowed: str, default: str | None = None, confidential: Sequence[str] = ()
) -> ModelRules:
    return ModelRules(
        allowed_model_ids=allowed,
        default_model_id=default or allowed[0],
        confidential_model_ids=tuple(confidential),
    )


def run_decide(
    model_rules: ModelRules,
    *,
    requested: str | None = None,
    conversation: str | None = None,
    agent_default: str | None = None,
    required: frozenset[Capability] = TOOLS,
    settings: Settings | None = None,
    confidential: bool = False,
    requires_known_price: bool = False,
) -> ModelEntry | ModelRefusal:
    return decide(
        rules=model_rules,
        catalog=TEST_CATALOG,
        settings=settings or settings_for_tests(),
        required=required,
        requested_model_id=requested,
        conversation_model_id=conversation,
        agent_default_model_id=agent_default,
        confidential=confidential,
        requires_known_price=requires_known_price,
    )


def refusal(code: RefusalCode, model_id: str | None) -> ModelRefusal:
    return ModelRefusal(code=code, model_id=model_id)


ACME_RULES = make_rules(CLAUDE, GEMINI)  # AC-18: Claude (default) and Gemini
# The scope of a run: standard (spec 003, and a RAG scope without any confidential base) or
# confidential (spec 004, FR-54: at least one readable base of the scope is confidential).
# No known price is required (spec 012): the case of every agent but the analyst.
STANDARD: dict[str, bool] = {"confidential": False, "requires_known_price": False}
CONFIDENTIAL: dict[str, bool] = {"confidential": True, "requires_known_price": False}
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

    usable = usable_models(model_rules, TEST_CATALOG, settings_for_tests(), TOOLS, **STANDARD)
    without_gemini = usable_models(
        model_rules, TEST_CATALOG, settings_for_tests(**GEMINI_DECONFIGURED), TOOLS, **STANDARD
    )
    anything = usable_models(
        model_rules, TEST_CATALOG, settings_for_tests(), NONE_REQUIRED, **STANDARD
    )

    assert [entry.id for entry in usable] == [CLAUDE, GEMINI, LOCAL]
    assert [entry.id for entry in without_gemini] == [CLAUDE, LOCAL]
    assert [entry.id for entry in anything] == [CLAUDE, GEMINI, LOCAL, NO_TOOLS]


def test_decide_takes_no_content() -> None:
    """FR-22, AC-24 (signature): the decision sees the rules, the catalog, the configuration, the
    agent's capabilities, the user's explicit choice and, since spec 004 (FR-54, P14), whether the
    scope is confidential (a flag computed from the levels of the bases alone), and since spec 009
    the default model of the configured agent (an id of the catalog, never its instructions), and
    since spec 012 whether the agent requires a known price (a constant of its spec), nothing else:
    no message, prompt, document, passage or tool output can reach it."""
    parameters = inspect.signature(decide).parameters

    assert list(parameters) == [
        "rules",
        "catalog",
        "settings",
        "required",
        "requested_model_id",
        "conversation_model_id",
        "agent_default_model_id",
        "confidential",
        "requires_known_price",
    ]
    assert all(p.kind is inspect.Parameter.KEYWORD_ONLY for p in parameters.values())
    for name in ("confidential", "requires_known_price"):
        assert parameters[name].annotation in (bool, "bool")
    for name in ("agent_default_model_id", "confidential", "requires_known_price"):  # explicit
        assert parameters[name].default is inspect.Parameter.empty


def test_decide_never_substitutes_another_model() -> None:
    """FR-19, FR-25: an unusable default is refused, even when another model is usable; never the
    other one (nor the first one that works)."""
    model_rules = make_rules(CLAUDE, GEMINI, LOCAL, default=GEMINI)
    settings = settings_for_tests(**GEMINI_DECONFIGURED)
    # Others are usable.
    assert usable_models(model_rules, TEST_CATALOG, settings, TOOLS, **STANDARD)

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

    usable = usable_models(model_rules, PLATFORM_CATALOG, settings, required, **STANDARD)
    chosen = decide(
        rules=model_rules,
        catalog=PLATFORM_CATALOG,
        settings=settings,
        required=required,
        requested_model_id=local,
        conversation_model_id=None,
        agent_default_model_id=None,
        **STANDARD,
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
    usable = usable_models(model_rules, TEST_CATALOG, settings_for_tests(), TOOLS, **STANDARD)
    assert [entry.id for entry in usable] == [CLAUDE]


# --- the confidential scope (spec 004, T041: FR-54, FR-56, P14) ---

# Acme of spec 004 (AC-63): Claude (default) and the local model, the local model alone permitted
# for confidential bases.
CONFIDENTIAL_RULES = make_rules(CLAUDE, LOCAL, confidential=[LOCAL])

# One row per new situation of the plan's table (« Confidentialité et choix du modèle »), and the
# rows of spec 003 seen in a confidential scope: (rules, decide arguments, settings overrides,
# expected entry id or refusal). Every row is decided with `confidential=True`.
CONFIDENTIAL_DECISIONS: dict[
    str, tuple[ModelRules, dict[str, Any], dict[str, Any], str | ModelRefusal]
] = {
    # FR-56, AC-66: the model of the conversation is not permitted: refused, never another one.
    "conversation_model_not_confidential": (
        CONFIDENTIAL_RULES,
        {"conversation": CLAUDE},
        {},
        refusal("conversation_model_not_confidential", CLAUDE),
    ),
    "conversation_model_permitted": (CONFIDENTIAL_RULES, {"conversation": LOCAL}, {}, LOCAL),
    # Usability first (spec 003): an unusable model is unusable, permitted or not.
    "conversation_model_unusable_and_not_permitted": (
        make_rules(CLAUDE, GEMINI, LOCAL, confidential=[LOCAL]),
        {"conversation": GEMINI},
        GEMINI_DECONFIGURED,
        refusal("conversation_model_unavailable", GEMINI),
    ),
    "conversation_model_permitted_but_unusable": (
        make_rules(CLAUDE, GEMINI, confidential=[GEMINI]),
        {"conversation": GEMINI},
        GEMINI_DECONFIGURED,
        refusal("conversation_model_unavailable", GEMINI),
    ),
    "conversation_other_model_requested": (
        CONFIDENTIAL_RULES,
        {"conversation": CLAUDE, "requested": LOCAL},
        {},
        refusal("conversation_model_fixed", LOCAL),
    ),
    # AC-64: usable without the confidentiality, but not permitted.
    "model_not_confidential": (
        CONFIDENTIAL_RULES,
        {"requested": CLAUDE},
        {},
        refusal("model_not_confidential", CLAUDE),
    ),
    # The requested model comes first, as in spec 003 (`model_not_allowed` before
    # `no_usable_model`): even when no model at all is permitted.
    "model_not_confidential_none_permitted": (
        make_rules(CLAUDE, LOCAL),
        {"requested": CLAUDE},
        {},
        refusal("model_not_confidential", CLAUDE),
    ),
    "requested_permitted": (CONFIDENTIAL_RULES, {"requested": LOCAL}, {}, LOCAL),
    "requested_not_allowed": (
        CONFIDENTIAL_RULES,
        {"requested": OPENAI},
        {},
        refusal("model_not_allowed", OPENAI),
    ),
    "requested_permitted_but_unusable": (
        make_rules(CLAUDE, GEMINI, confidential=[GEMINI]),
        {"requested": GEMINI},
        GEMINI_DECONFIGURED,
        refusal("model_not_allowed", GEMINI),
    ),
    "requested_permitted_but_incompatible": (
        make_rules(CLAUDE, NO_TOOLS, confidential=[NO_TOOLS]),
        {"requested": NO_TOOLS},
        {},
        refusal("model_not_allowed", NO_TOOLS),
    ),
    # AC-68: models are usable, none is permitted.
    "no_confidential_model": (
        make_rules(CLAUDE, GEMINI),
        {},
        {},
        refusal("no_confidential_model", None),
    ),
    "no_confidential_model_permitted_one_unusable": (
        make_rules(CLAUDE, GEMINI, confidential=[GEMINI]),
        {},
        GEMINI_DECONFIGURED,
        refusal("no_confidential_model", None),
    ),
    # No model is usable at all, permitted or not: the refusal of spec 003.
    "no_usable_model": (
        make_rules(NO_TOOLS, confidential=[NO_TOOLS]),
        {},
        {},
        refusal("no_usable_model", None),
    ),
    # FR-54: the default is not permitted, another model is: the user chooses explicitly.
    "default_model_unavailable": (
        CONFIDENTIAL_RULES,
        {},
        {},
        refusal("default_model_unavailable", CLAUDE),
    ),
    "default_permitted": (
        make_rules(CLAUDE, LOCAL, default=LOCAL, confidential=[LOCAL]),
        {},
        {},
        LOCAL,
    ),
    # AC-67: Bob permitted Claude for confidential bases.
    "external_model_permitted": (
        make_rules(CLAUDE, LOCAL, confidential=[LOCAL, CLAUDE]),
        {"requested": CLAUDE},
        {},
        CLAUDE,
    ),
}


@pytest.mark.parametrize("case", list(CONFIDENTIAL_DECISIONS))
def test_decide_confidential(case: str) -> None:
    """Plan P14 and « Confidentialité et choix du modèle » (FR-54, FR-56, AC-64, AC-66, AC-68): in
    a confidential scope, a model is usable only if it is also permitted for confidential bases;
    a model that is not is refused, never replaced by another one (no « bascule »)."""
    model_rules, kwargs, overrides, expected = CONFIDENTIAL_DECISIONS[case]

    result = run_decide(
        model_rules, settings=settings_for_tests(**overrides), **CONFIDENTIAL, **kwargs
    )

    if isinstance(expected, ModelRefusal):
        assert result == expected
    else:
        assert result == TEST_CATALOG.require(expected)


@pytest.mark.parametrize("case", list(DECISIONS))
def test_standard_scope_ignores_confidential_list(case: str) -> None:
    """FR-54: the list of models permitted for confidential bases only matters in a confidential
    scope. In a standard scope, every row of spec 003 is decided the same, whatever the list."""
    model_rules, kwargs, overrides, expected = DECISIONS[case]
    settings = settings_for_tests(**overrides)

    for permitted in ((), model_rules.allowed_model_ids):
        rules = make_rules(
            *model_rules.allowed_model_ids,
            default=model_rules.default_model_id,
            confidential=permitted,
        )
        result = run_decide(rules, settings=settings, **STANDARD, **kwargs)
        if isinstance(expected, ModelRefusal):
            assert result == expected
        else:
            assert result == TEST_CATALOG.require(expected)


def test_usable_models_confidential_and_not_permitted_list() -> None:
    """FR-54, AC-64, AC-65, plan « `not_permitted_for_confidential` »: in a confidential scope,
    the usable models are those of spec 003 that are ALSO permitted, in catalog order; the models
    set aside are the ones usable without the confidentiality and excluded by it alone (never an
    unusable one, never one of another organization)."""
    model_rules = make_rules(
        CLAUDE, GEMINI, OPENAI, LOCAL, NO_TOOLS, RETIRED, confidential=[NO_TOOLS, LOCAL, GEMINI]
    )
    settings = settings_for_tests(**GEMINI_DECONFIGURED)

    standard = usable_models(model_rules, TEST_CATALOG, settings, TOOLS, **STANDARD)
    confidential = usable_models(model_rules, TEST_CATALOG, settings, TOOLS, **CONFIDENTIAL)
    excluded = not_permitted_for_confidential(
        model_rules, TEST_CATALOG, settings, TOOLS, requires_known_price=False
    )

    assert [entry.id for entry in standard] == [CLAUDE, OPENAI, LOCAL]
    assert [entry.id for entry in confidential] == [LOCAL]
    # GEMINI is permitted but unusable; NO_TOOLS is permitted but incompatible; RETIRED unusable.
    assert [entry.id for entry in excluded] == [CLAUDE, OPENAI]

    nothing_permitted = make_rules(CLAUDE, LOCAL)
    assert usable_models(nothing_permitted, TEST_CATALOG, settings, TOOLS, **CONFIDENTIAL) == []
    assert [
        entry.id
        for entry in not_permitted_for_confidential(
            nothing_permitted, TEST_CATALOG, settings, TOOLS, requires_known_price=False
        )
    ] == [CLAUDE, LOCAL]
    everything_permitted = make_rules(CLAUDE, LOCAL, confidential=[CLAUDE, LOCAL])
    assert (
        not_permitted_for_confidential(
            everything_permitted, TEST_CATALOG, settings, TOOLS, requires_known_price=False
        )
        == []
    )


def test_model_without_tools_usable_when_no_capability_required() -> None:
    """AC-69 (FR-42, FR-54), unit part: the local model declared without tool calls is usable, and
    chosen, for an agent that requires no capability (the RAG agent), in a confidential scope where
    it is permitted; it is not for an agent that requires tools (`assistant`). On the test entry
    and on the REAL catalog entry of the platform."""
    for catalog, local in ((TEST_CATALOG, NO_TOOLS), (PLATFORM_CATALOG, "ollama:qwen3:1.7b")):
        assert "tools" not in catalog.require(local).capabilities
        model_rules = make_rules(CLAUDE, local, confidential=[local])
        settings = settings_for_tests(ollama_base_url="http://127.0.0.1:11434")
        assistant = AGENTS["assistant"].required_capabilities

        for_rag = usable_models(model_rules, catalog, settings, NONE_REQUIRED, **CONFIDENTIAL)
        for_assistant = usable_models(model_rules, catalog, settings, assistant, **CONFIDENTIAL)

        assert [entry.id for entry in for_rag] == [local]
        assert for_assistant == []
        for requested in (local, None):
            chosen = decide(
                rules=make_rules(CLAUDE, local, default=local, confidential=[local]),
                catalog=catalog,
                settings=settings,
                required=NONE_REQUIRED,
                requested_model_id=requested,
                conversation_model_id=None,
                agent_default_model_id=None,
                **CONFIDENTIAL,
            )
            assert chosen == catalog.require(local)
        refused = decide(
            rules=model_rules,
            catalog=catalog,
            settings=settings,
            required=assistant,
            requested_model_id=local,
            conversation_model_id=None,
            agent_default_model_id=None,
            **CONFIDENTIAL,
        )
        assert refused == refusal("model_not_allowed", local)


# --- the default model of a configured agent (spec 009, T011: FR-13) ---

# Claude is the organization's default, usable in every row; the local model alone is permitted for
# confidential bases: (decide arguments, settings overrides, expected entry id or refusal).
AGENT_RULES = make_rules(CLAUDE, GEMINI, LOCAL, confidential=[LOCAL])
AGENT_DECISIONS: dict[str, tuple[dict[str, Any], dict[str, Any], str | ModelRefusal]] = {
    "agent_default": ({"agent_default": GEMINI}, {}, GEMINI),
    "explicit_choice_first": ({"agent_default": GEMINI, "requested": LOCAL}, {}, LOCAL),
    "conversation_model_first": ({"agent_default": GEMINI, "conversation": LOCAL}, {}, LOCAL),
    "no_agent_default": ({}, {}, CLAUDE),
    "unavailable": (
        {"agent_default": GEMINI},
        GEMINI_DECONFIGURED,
        refusal("agent_default_model_unavailable", GEMINI),
    ),
    "no_longer_allowed": (
        {"agent_default": OPENAI},
        {},
        refusal("agent_default_model_unavailable", OPENAI),
    ),
    "not_permitted": (
        {"agent_default": GEMINI, **CONFIDENTIAL},
        {},
        refusal("agent_default_model_unavailable", GEMINI),
    ),
    "permitted": ({"agent_default": LOCAL, **CONFIDENTIAL}, {}, LOCAL),
    "explicit_choice_saves_an_unusable_default": (
        {"agent_default": OPENAI, "requested": GEMINI},
        {},
        GEMINI,
    ),
}


@pytest.mark.parametrize("case", list(AGENT_DECISIONS))
def test_agent_default_model(case: str) -> None:
    """AC-11, AC-12: the person's choice, else the agent's default, else the organization's. An
    agent's default that is unusable or not permitted is refused: neither the organization's
    default nor any other model takes its place."""
    kwargs, overrides, expected = AGENT_DECISIONS[case]

    result = run_decide(AGENT_RULES, settings=settings_for_tests(**overrides), **kwargs)

    if isinstance(expected, ModelRefusal):
        assert result == expected
        assert expected.code in REFUSALS
    else:
        assert result == TEST_CATALOG.require(expected)


# --- a known price required by the agent (spec 012, T004: FR-18, AC-14) ---

PRICE_RULES = make_rules(CLAUDE, GEMINI, LOCAL, confidential=[GEMINI, LOCAL])
PRICED: dict[str, bool] = {"requires_known_price": True}


def test_model_without_known_price_is_refused_when_required() -> None:
    """FR-18, AC-14: when the agent requires a known price, a model that the platform hosts is
    unusable, whatever designates it, and no other takes its place. An agent that does not require
    it can still use it."""
    settings = settings_for_tests()
    for model_id in (CLAUDE, GEMINI):
        entry = TEST_CATALOG.require(model_id)
        assert run_decide(PRICE_RULES, requested=model_id, **PRICED) == entry
        assert run_decide(PRICE_RULES, conversation=model_id, **PRICED) == entry
    assert run_decide(PRICE_RULES, conversation=LOCAL) == TEST_CATALOG.require(LOCAL)
    refused_everywhere(PRICE_RULES, LOCAL, **PRICED)

    def usable(*, confidential: bool) -> list[str]:
        entries = usable_models(
            PRICE_RULES, TEST_CATALOG, settings, TOOLS, confidential=confidential, **PRICED
        )
        return [entry.id for entry in entries]

    assert usable(confidential=False) == [CLAUDE, GEMINI]
    assert usable(confidential=True) == [GEMINI]
    left_out = not_permitted_for_confidential(PRICE_RULES, TEST_CATALOG, settings, TOOLS, **PRICED)
    assert [entry.id for entry in left_out] == [CLAUDE]


def refused_everywhere(rules: ModelRules, model_id: str, **kwargs: bool) -> None:
    """`model_id` is refused whatever designates it, and no other model takes its place."""
    by_default = make_rules(model_id, CLAUDE)
    asked = run_decide(rules, requested=model_id, **kwargs)
    assert asked == refusal("model_not_allowed", model_id)
    going_on = run_decide(rules, conversation=model_id, **kwargs)
    assert going_on == refusal("conversation_model_unavailable", model_id)
    by_agent = run_decide(rules, agent_default=model_id, **kwargs)
    assert by_agent == refusal("agent_default_model_unavailable", model_id)
    assert run_decide(by_default, **kwargs) == refusal("default_model_unavailable", model_id)
    assert run_decide(make_rules(model_id), **kwargs) == refusal("no_usable_model", None)


@pytest.mark.parametrize("requires_known_price", [False, True], ids=["any-agent", "analyst"])
def test_unpriced_model_is_refused(requires_known_price: bool) -> None:
    """Spec 013, FR-8, AC-6: what a paid model without a price would cost cannot be bounded. It is
    refused for every agent: asked for, in a conversation that already uses it, as the default of
    the organization or of an agent; and it is never offered. A model that the platform hosts
    stays permitted without a price, except for the Analyst (spec 012)."""
    rules = make_rules(CLAUDE, UNPRICED, LOCAL, confidential=[UNPRICED])
    settings = settings_for_tests()
    assert model_status(TEST_CATALOG.require(UNPRICED), settings) == "available"

    refused_everywhere(rules, UNPRICED, requires_known_price=requires_known_price)

    offered = usable_models(
        rules,
        TEST_CATALOG,
        settings,
        TOOLS,
        confidential=False,
        requires_known_price=requires_known_price,
    )
    assert [entry.id for entry in offered] == (
        [CLAUDE] if requires_known_price else [CLAUDE, LOCAL]
    )
    left_out = not_permitted_for_confidential(
        rules, TEST_CATALOG, settings, TOOLS, requires_known_price=requires_known_price
    )
    assert UNPRICED not in [entry.id for entry in left_out]


def test_external_run_details_closed_and_bounded() -> None:
    from app.agents.assistant.external import ExternalUsage

    server_id = uuid.uuid4()
    outcomes = [ExternalUsage("search", "read", "succeeded") for _ in range(25)]
    usage = model_gateway.ExternalRunUsage(server_id, 25, outcomes)
    details = model_gateway.external_run_details(usage)
    assert details["tool_server_id"] == str(server_id) and details["tool_calls"] == 25
    assert details["tool_1_name"] == "search" and details["tool_20_outcome"] == "succeeded"
    assert "tool_21_name" not in details
    assert len(details) == 62
