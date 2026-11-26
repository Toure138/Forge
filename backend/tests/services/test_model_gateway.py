"""Model gateway service (`app/services/model_gateway.py`, spec 003): the model rules of the active
organization (read, update, audit before / after).

Run on `forge_test` through `RequestDb`, like the API, on the SQL-level world of
`tests/db/conftest.py` (Acme and Globex; initial rules: Claude Opus 5.5 only, by default). The
catalog is `TEST_CATALOG`; with `settings_for_tests()`, every provider is configured.
"""

import uuid
from collections.abc import Sequence
from typing import Any

import psycopg
import pytest

from app.core.config import Settings
from app.core.errors import ApiError
from app.services import model_gateway
from app.services.model_gateway import ModelRules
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
