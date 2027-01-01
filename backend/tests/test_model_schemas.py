"""API contract of the model gateway (spec 003, plan « Contrat API »): `app/schemas/models.py` and
the audit literals extended for the model actions.

The schemas are the contract (`frontend/src/lib/api.ts` mirrors them). Their literals mirror the
catalog (`app/core/llm/catalog.py`) and the CHECK constraints of migration 0003
(`app/db/tables.py`); the tests below keep them identical.
"""

from typing import Any, get_args

import pytest
from pydantic import TypeAdapter, ValidationError

from app.core.llm import catalog
from app.db import tables
from app.schemas import audit, models
from app.schemas.models import ModelId, OrganizationModelsUpdate, ProviderState

MODEL_ID: TypeAdapter[str] = TypeAdapter(ModelId)


@pytest.mark.parametrize(
    "model_id",
    [
        "anthropic:claude-opus-5-5",
        "google_genai:gemini-3.5-flash",
        "openai:gpt-5.5",
        "ollama:qwen3:1.7b",  # the model name may itself contain a colon and a dot
        "ollama:gpt-oss:20b",
        "a:B",
        "x" * 32 + ":" + "y" * 100,  # both bounds
    ],
)
def test_model_id_pattern_accepts_valid(model_id: str) -> None:
    assert MODEL_ID.validate_python(model_id) == model_id


@pytest.mark.parametrize(
    "model_id",
    [
        "",
        "claude-opus-5-5",  # no provider
        ":claude",  # empty provider
        "anthropic:",  # empty model name
        "Anthropic:claude",  # provider in upper case
        "anthropic-ai:claude",  # provider outside [a-z_]
        "anthropic:claude opus",  # space
        "anthropic:claude/../x",  # slash
        "anthropic:claude\n",  # trailing newline
        "anthropic:modèle",  # non-ASCII
        "x" * 33 + ":y",  # provider too long
        "x:" + "y" * 101,  # model name too long
    ],
    ids=lambda v: repr(v)[:40],
)
def test_model_id_pattern_rejects_invalid(model_id: str) -> None:
    with pytest.raises(ValidationError):
        MODEL_ID.validate_python(model_id)


CLAUDE = "anthropic:claude-opus-5-5"
GEMINI = "google_genai:gemini-test"


def rules_body(
    allowed: list[str], default: str | None, confidential: list[str] | None = None, **extra: Any
) -> dict[str, Any]:
    """A body of `PUT /organization/models`; `None` leaves a field out."""
    body: dict[str, Any] = {"allowed_model_ids": allowed}
    if default is not None:
        body["default_model_id"] = default
    body["confidential_model_ids"] = [] if confidential is None else confidential
    return body | extra


@pytest.mark.parametrize(
    ("body", "expected_error"),
    [
        pytest.param(
            rules_body([CLAUDE], CLAUDE, temperature=0.5),
            "extra_forbidden",
            id="unknown_field",
        ),
        pytest.param(
            rules_body([CLAUDE, GEMINI, CLAUDE], CLAUDE),
            "duplicate",
            id="duplicate",
        ),
        pytest.param(
            rules_body([CLAUDE], GEMINI),
            "default_model_id",
            id="default_outside_allowed",
        ),
        pytest.param(
            rules_body([CLAUDE], None),
            "missing",
            id="missing_default",
        ),
        pytest.param(
            rules_body(["not a model id"], "not a model id"),
            "string_pattern_mismatch",
            id="invalid_id",
        ),
        # Spec 004 (FR-53, RP8): the models permitted for confidential bases, always sent, a
        # subset of the allowed ones, without duplicates.
        pytest.param(
            {"allowed_model_ids": [CLAUDE], "default_model_id": CLAUDE},
            "confidential_model_ids",
            id="missing_confidential",
        ),
        pytest.param(
            rules_body([CLAUDE], CLAUDE, [GEMINI]),
            "confidential_model_ids",
            id="confidential_outside_allowed",
        ),
        pytest.param(
            rules_body([CLAUDE, GEMINI], CLAUDE, [GEMINI, CLAUDE, GEMINI]),
            "duplicate",
            id="confidential_duplicate",
        ),
        pytest.param(
            rules_body([CLAUDE], CLAUDE, ["not a model id"]),
            "string_pattern_mismatch",
            id="confidential_invalid_id",
        ),
        pytest.param(
            rules_body([CLAUDE], CLAUDE, None, confidential_model_ids=None),
            "confidential_model_ids",
            id="confidential_null",
        ),
    ],
)
def test_update_rejects_unknown_fields_duplicates_and_default_outside_allowed(
    body: dict[str, Any], expected_error: str
) -> None:
    """FR-10 (first of the three checks: the schema, then the service, then the CHECK of the
    database). A refusal here is a 422 at the API."""
    with pytest.raises(ValidationError) as caught:
        OrganizationModelsUpdate.model_validate(body)
    assert expected_error in str(caught.value)


def test_update_accepts_valid_rules() -> None:
    rules = OrganizationModelsUpdate.model_validate(rules_body([CLAUDE, GEMINI], GEMINI, [GEMINI]))
    assert rules.allowed_model_ids == [CLAUDE, GEMINI]
    assert rules.default_model_id == GEMINI
    assert rules.confidential_model_ids == [GEMINI]
    none_permitted = OrganizationModelsUpdate.model_validate(rules_body([CLAUDE], CLAUDE, []))
    assert none_permitted.confidential_model_ids == []


def _ids(count: int) -> list[str]:
    return [f"openai:model-{n}" for n in range(count)]


@pytest.mark.parametrize(
    ("count", "valid"), [(0, False), (1, True), (50, True), (51, False)], ids=lambda v: str(v)
)
def test_update_bounds_1_to_50(count: int, valid: bool) -> None:
    """FR-10: at least one allowed model, at most 50 (bound of `ck_organizations_model_rules`)."""
    ids = _ids(count)
    body = rules_body(ids, ids[0] if ids else CLAUDE, ids)
    if valid:
        update = OrganizationModelsUpdate.model_validate(body)
        assert len(update.allowed_model_ids) == len(update.confidential_model_ids) == count
    else:
        with pytest.raises(ValidationError, match="allowed_model_ids"):
            OrganizationModelsUpdate.model_validate(body)


def test_update_bound_matches_database_constraint() -> None:
    assert models.MAX_ALLOWED_MODELS == tables.MAX_ALLOWED_MODELS


@pytest.mark.parametrize(
    ("schema_literal", "catalog_literal"),
    [
        (models.Provider, catalog.Provider),
        (models.Capability, catalog.Capability),
        (models.ModelStatus, catalog.ModelStatus),
        (models.DataDestination, catalog.DataDestination),
        (models.ModelPricing, catalog.ModelPricing),
    ],
    ids=["Provider", "Capability", "ModelStatus", "DataDestination", "ModelPricing"],
)
def test_schema_literals_match_catalog(schema_literal: Any, catalog_literal: Any) -> None:
    assert get_args(schema_literal) == get_args(catalog_literal)


def _catalog_model(pricing: str, cost: dict[str, float] | None) -> dict[str, Any]:
    return {
        "id": "openai:gpt-5.5",
        "provider": "openai",
        "display_name": "GPT-5.5",
        "description": "Modèle de test.",
        "capabilities": ["tools"],
        "context_window": 1000,
        "pricing": pricing,
        "cost": cost,
        "data_destination": "openai",
        "status": "available",
    }


PRICE = {"input_usd_per_mtok": 4.0, "output_usd_per_mtok": 20.0}


@pytest.mark.parametrize(
    ("pricing", "cost"),
    [("per_token", PRICE), ("unconfirmed", None), ("platform", None)],
)
def test_cost_is_given_only_for_a_published_price(
    pricing: str, cost: dict[str, float] | None
) -> None:
    """FR-1 (amended 2026-11-29, review M1): three cases. A published price comes with its cost; an
    unconfirmed price and a model hosted by the platform have none."""
    model = models.CatalogModel.model_validate(_catalog_model(pricing, cost))
    assert (model.pricing, model.model_dump()["cost"]) == (pricing, cost)


@pytest.mark.parametrize(
    ("pricing", "cost"),
    [("per_token", None), ("unconfirmed", PRICE), ("platform", PRICE), ("free", None)],
    ids=["per_token-without-cost", "unconfirmed-with-cost", "platform-with-cost", "unknown"],
)
def test_cost_and_pricing_must_agree(pricing: str, cost: dict[str, float] | None) -> None:
    """No figure is ever shown for a price that is not confirmed."""
    with pytest.raises(ValidationError):
        models.CatalogModel.model_validate(_catalog_model(pricing, cost))


def test_provider_state_has_only_provider_and_configured() -> None:
    """FR-27, AC-31: the state of a provider is « configured or not », never any part of a key."""
    assert set(ProviderState.model_fields) == {"provider", "configured"}
    assert ProviderState.model_fields["configured"].annotation is bool
    with pytest.raises(ValidationError, match="extra_forbidden"):
        ProviderState.model_validate(
            {"provider": "anthropic", "configured": True, "api_key": "canary-anthropic-7f3c9e1a"}
        )


def test_audit_literals_include_model_actions() -> None:
    """The audit contract mirrors the CHECK constraints of migration 0003 (outcome `error`,
    target type `agent`) and has the two actions of spec 003."""
    assert {"models.rules_updated", "agent.run"} <= set(get_args(audit.AuditAction))
    assert set(get_args(audit.AuditOutcome)) == set(tables.AUDIT_OUTCOME_VALUES)
    assert set(get_args(audit.AuditTargetType)) == set(tables.AUDIT_TARGET_TYPE_VALUES)
    assert "error" in get_args(audit.AuditOutcome)
    assert "agent" in get_args(audit.AuditTargetType)


# Spec 004, plan « Journaux » (FR-66), copied as is.
KNOWLEDGE_BASE_AUDIT_ACTIONS = {
    "knowledge_base.created",
    "knowledge_base.renamed",
    "knowledge_base.level_changed",
    "knowledge_base.deleted",
    "knowledge_base.admin_access",
    "knowledge_base.owner_designated",
    "knowledge_base.ownerless",
    "knowledge_base.access_denied",
    "knowledge_base.search",
    "kb_member.added",
    "kb_member.removed",
    "kb_member.role_changed",
    "kb_member.lost",
    "document.uploaded",
    "document.upload_rejected",
    "document.rejected_dangerous",
    "document.deleted",
}
SPEC_001_003_AUDIT_ACTIONS = {
    "organization.created",
    "organization.renamed",
    "invitation.created",
    "invitation.accepted",
    "invitation.declined",
    "invitation.revoked",
    "invitation.expired_on_use",
    "member.role_changed",
    "member.removed",
    "member.left",
    "permission.denied",
    "models.rules_updated",
    "agent.run",
}
# Spec 006, plan « Journaux » (FR-56): the actions the API writes (phase 7), then
# those of the worker (phase 8).
DRIVE_AUDIT_ACTIONS = {
    "drive_mount.created",
    "drive_mount.deleted",
    "drive_mount.suspended",
    "drive_mount.taken_over",
    "drive_mount.sync_requested",
    "drive_mount.resumed",
    "drive_mount.sync_completed",
    "drive_mount.sync_delayed",
    "drive_mount.purged",
    "drive_document.deleted",
}
# Spec 009, plan « Audit et usage » (FR-22): an agent by its id, never by its name.
CONFIGURED_AGENT_AUDIT_ACTIONS = {
    "agent.created",
    "agent.updated",
    "agent.published",  # spec 015
    "agent.duplicated",
    "agent.shared",
    "agent.unshared",
    "agent.owner_changed",
    "agent.admin_access",
    "agent.ownerless",
    "agent.deleted",
}
# Spec 012, plan « Journal d'usage » (FR-24): a plan approved, refused or abandoned.
ANALYST_AUDIT_ACTIONS = {"agent.plan_decided"}
# Spec 063 (FR-15): a regular task by its id, never by its request.
REGULAR_AUDIT_ACTIONS = {"agent.regular_created", "agent.regular_paused", "agent.regular_ended"}
# Spec 013, plan « Journal » (FR-22): the limits of an organization, or of one of its members.
SPENDING_AUDIT_ACTIONS = {"spending.limits_updated", "spending.member_limit_updated"}
# Spec 018, plan « Journal » (FR-35): a workflow by its id, never by its name.
WORKFLOW_AUDIT_ACTIONS = {
    "workflow.created",
    "workflow.updated",
    "workflow.deleted",
    "workflow.run",
    # Spec 020.
    "workflow.shared",
    "workflow.unshared",
    "workflow.owner_changed",
    "workflow.admin_access",
    "workflow.ownerless",
    # Spec 021.
    "workflow.proposed",
}
# Spec 022 (plan P6, P7): one entry per sending or refusal, and the change of the setting.
RESULT_EXPORT_AUDIT_ACTIONS = {"workflow_run.result_exported", "organization.result_export_changed"}


def test_audit_literals_include_knowledge_base_actions() -> None:
    """Spec 004 (FR-66): the actions of the plan, exactly, and the target types `knowledge_base`
    and `document`, in mirror of `ck_audit_events_target_type` (migration 0004)."""
    known = (
        SPEC_001_003_AUDIT_ACTIONS
        | KNOWLEDGE_BASE_AUDIT_ACTIONS
        | DRIVE_AUDIT_ACTIONS
        | CONFIGURED_AGENT_AUDIT_ACTIONS
        | ANALYST_AUDIT_ACTIONS
        | REGULAR_AUDIT_ACTIONS
        | SPENDING_AUDIT_ACTIONS
        | WORKFLOW_AUDIT_ACTIONS
        | RESULT_EXPORT_AUDIT_ACTIONS
        | {"organization.mail_access_changed", "organization.calendar_access_changed"}
        | {"organization.mail_sending_changed", "mail.batch_ended"}  # spec 041
        | {"mail.rule_activated", "mail.rule_suspended", "mail.rule_ended"}  # spec 045
        | {"organization.mail_rules_changed"}
        | {
            "tool_server.created",
            "tool_server.updated",
            "tool_server.deleted",
            "tool_server.secret_replaced",
            "tool_server.secret_cleared",
            "tool_server.tool_opened",
            "tool_server.tool_closed",
            "tool_server.tool_kind_changed",
            "tool_server.tool_changed",
        }
        | {
            "organization.copilot_access_changed",  # spec 042
            "organization.copilot_sites_changed",
            "organization.copilot_actions_changed",  # spec 043
            "copilot.acted",
            "organization.deletion_scheduled",  # spec 030
            "organization.deletion_cancelled",
            "result.file_made",  # spec 036
            "organization.result_files_changed",
            "organization.public_data_changed",  # spec 051
            "data_source.created",  # spec 052
            "data_source.updated",
            "data_source.reconnected",
            "data_source.deleted",
            "data_source.tables_changed",
            "data_source.taken",
            "organization.web_changed",  # spec 037
            "agent.mode_chosen",  # spec 038
            "agent.action_opened",  # spec 040
        }
        | {
            "support.requested",  # spec 031
            "support.accepted",
            "support.refused",
            "support.stopped",
            "support.ended",
            "support.viewed",
            "support.code_replaced",
        }
    )
    assert set(get_args(audit.AuditAction)) == known
    assert len(get_args(audit.AuditAction)) == len(known)
    assert {"knowledge_base", "document"} <= set(get_args(audit.AuditTargetType))
    assert get_args(audit.AuditTargetType) == tables.AUDIT_TARGET_TYPE_VALUES
