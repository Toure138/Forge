"""API contract of the workflows (spec 018, plan « Contrat API »): `app/schemas/workflows.py`.

The schemas are the contract (`frontend/src/lib/api.ts` mirrors them). Their literals and bounds
mirror the CHECK constraints of migration 0013 (`app/db/tables.py`).
"""

from datetime import UTC, datetime
from typing import Any, get_args
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.db import tables
from app.schemas import workflows
from app.schemas.configured_agents import ConfiguredAgentOwnerUpdate, ConfiguredAgentShareAdd
from app.schemas.workflows import (
    ApprovalRequest,
    LaunchPreview,
    LaunchRequest,
    WorkflowAdminItem,
    WorkflowContent,
    WorkflowFinal,
    WorkflowInput,
    WorkflowProgress,
    WorkflowRun,
    WorkflowSharingUpdate,
    broken_rule,
)

LONGEST = 4_000


def ask(*kinds: str) -> dict[str, Any]:
    questions = [{"text": f"Question {n} ?", "kind": kind} for n, kind in enumerate(kinds or "s")]
    for question in questions:
        question["kind"] = "short" if question["kind"] == "s" else question["kind"]
    return {"block": "ask", "name": "Que voulez-vous comparer ?", "questions": questions}


def search(**settings: Any) -> dict[str, Any]:
    step = {"block": "search", "name": "Trouver les contrats", "mode": "topic", "text": "contrat"}
    return {**step, "max_documents": 12, **settings}


def read(**settings: Any) -> dict[str, Any]:
    return {"block": "read", "name": "Lire", "instructions": "Relever le préavis.", **settings}


def write(**settings: Any) -> dict[str, Any]:
    return {"block": "write", "name": "Tableau", "instructions": "Un tableau.", **settings}


def approve(**settings: Any) -> dict[str, Any]:
    return {"block": "approve", "name": "Vérifier la liste", **settings}


BLOCKS = {"ask": ask, "search": search, "read": read, "write": write, "approve": approve}

# The three examples of the spec (Q1).
CONTRACTS = [
    ask("short", "short"),
    search(question_indexes=[0]),
    approve(message="Retirez les contrats inutiles."),
    read(),
    write(),
]
NEWS = [search(mode="recent", text="", recent_days=30, max_documents=20), read(), write()]
LETTER = [
    ask("short", "long"),
    search(text="conditions", question_indexes=[0]),
    write(),
    approve(),
    write(),
]


def body(steps: list[dict[str, Any]], **fields: Any) -> dict[str, Any]:
    return {
        "name": "Comparer des contrats",
        "knowledge_base_ids": [str(uuid4())],
        "steps": steps,
        **fields,
    }


def refusal(blocks: str) -> tuple[str, int | None] | None:
    """What `broken_rule` says of the blocks named in `blocks`."""
    steps = [BLOCKS[block]() for block in blocks.split()]
    refused = broken_rule(WorkflowInput.model_validate(body(steps)).steps)
    return None if refused is None else (refused.rule, refused.step_index)


@pytest.mark.parametrize("steps", [CONTRACTS, NEWS, LETTER], ids=["A", "B", "C"])
def test_the_three_examples_are_accepted(steps: list[dict[str, Any]]) -> None:
    accepted = WorkflowInput.model_validate(body(steps))
    assert broken_rule(accepted.steps) is None
    # Kept as they are: what is stored can be read again.
    again = WorkflowInput.model_validate(accepted.model_dump(mode="json"))
    assert again == accepted


@pytest.mark.parametrize(
    ("blocks", "expected"),
    [
        # From 2 to 6 steps: no step is wrong by itself.
        ("write", ("step_count", None)),
        ("ask search read write approve write write", ("step_count", None)),
        ("ask search read write approve write", None),
        # Ask: once at most, first.
        ("search ask write", ("ask_first", 1)),
        ("ask ask search write", ("ask_first", 1)),
        # Search: exactly once, first or right after Ask. Missing, the step that needs it is named.
        ("write search write", ("search_once", 0)),
        ("ask read write", ("search_once", 1)),
        ("search write search write", ("search_once", 2)),
        # Read: once at most, after Search, with nothing but an approval between them.
        ("search write read write", ("read_after_search", 2)),
        ("search read read write", ("read_after_search", 2)),
        ("search approve read write", None),
        # Approve: after Search or Write, never twice in a row, never last.
        ("search read approve write", ("approve_before_step", 2)),
        ("search approve approve read write", ("approve_before_step", 2)),
        ("search write approve", ("approve_before_step", 2)),
        # Write is last.
        ("search write read", ("read_after_search", 2)),
        ("search read", ("write_last", 1)),
    ],
)
def test_each_rule_names_its_step(blocks: str, expected: tuple[str, int | None] | None) -> None:
    """AC-2 (FR-5): the first rule broken, in the order of the table, and the step to change."""
    assert refusal(blocks) == expected


MAIL_RULES: dict[str, tuple[list[dict[str, Any]], bool, int]] = {
    "mail_alone": ([search(mode="mail", recent_days=7), approve(), read(), write()], True, 0),
    "mail_approval": ([search(mode="mail", recent_days=7), read(), write()], False, 1),
}
CALENDAR_RULES = {  # spec 029
    "calendar_alone": (
        [search(mode="calendar", period="next_7"), approve(), read(), write()],
        True,
        0,
    ),
    "calendar_approval": ([search(mode="calendar", period="next_7"), read(), write()], False, 1),
}


def test_mail_search_rules() -> None:
    mail = search(mode="mail", text="", recent_days=7)
    valid = WorkflowInput.model_validate(
        body([mail, approve(), read(), write()], knowledge_base_ids=[])
    )
    assert broken_rule(valid.steps, valid.knowledge_base_ids) is None
    assert WorkflowInput.model_validate(valid.model_dump(mode="json")) == valid
    for rule, (steps, has_bases, index) in (MAIL_RULES | CALENDAR_RULES).items():
        sent = body(steps) if has_bases else body(steps, knowledge_base_ids=[])
        workflow = WorkflowInput.model_validate(sent)
        refusal = broken_rule(workflow.steps, workflow.knowledge_base_ids)
        assert refusal is not None
        assert (refusal.rule, refusal.step_index) == (rule, index)
    missing_read = WorkflowInput.model_validate(
        body([mail, approve(), write()], knowledge_base_ids=[])
    )
    refusal = broken_rule(missing_read.steps, [])
    assert refusal is not None and (refusal.rule, refusal.step_index) == ("mail_approval", 2)
    for wrong in (search(mode="mail"), search(mode="mail", recent_days=7, max_documents=21)):
        with pytest.raises(ValidationError):
            WorkflowInput.model_validate(
                body([wrong, approve(), read(), write()], knowledge_base_ids=[])
            )


def test_every_rule_can_be_broken() -> None:
    """The closed list has no rule that nothing breaks (nor any message never shown)."""
    marker = next(m for m in test_each_rule_names_its_step.pytestmark if m.name == "parametrize")
    broken = {expected[0] for _, expected in marker.args[1] if expected is not None}
    assert broken | set(MAIL_RULES) | set(CALENDAR_RULES) == set(get_args(workflows.WorkflowRule))


def test_sizes_and_unknown_fields_are_refused() -> None:
    """AC-1 (FR-3): the settings of the table and the sizes of the spec, nothing else."""
    long, bases = "x" * LONGEST, [str(uuid4()) for _ in range(11)]
    question = {"text": "Type ?", "kind": "short"}

    def steps(*changed: dict[str, Any]) -> dict[str, Any]:
        return body([*changed, write()])

    accepted = [
        body(CONTRACTS, name="n" * 80, description="d" * 300, knowledge_base_ids=bases[:10]),
        steps(search(text="t" * 300, name="n" * 80)),
        steps({**ask(), "questions": [{**question, "text": "q" * 200}] * 5}, search()),
        steps(search(), read(instructions=long)),
        steps(search(), approve(message="m" * 300)),
    ]
    for sent in accepted:
        WorkflowInput.model_validate(sent)

    refused: list[tuple[dict[str, Any], str]] = [
        # Neither a block, a setting, a tool nor code of one's own.
        (steps({"block": "code", "name": "x", "source": "print(1)"}), "union_tag_invalid"),
        (steps({"name": "x"}), "union_tag_not_found"),
        (body(CONTRACTS, tools=["web"]), "extra_forbidden"),
        *((steps({**build(), "tools": ["web"]}), "extra_forbidden") for build in BLOCKS.values()),
        (steps({**ask(), "questions": [{**question, "tool": "x"}]}), "extra_forbidden"),
        # Sizes.
        (body(CONTRACTS, name="n" * 81), "too_long"),
        (body(CONTRACTS, name="  "), "too_short"),
        (body(CONTRACTS, description="d" * 301), "too_long"),
        (body(CONTRACTS, knowledge_base_ids=[]), "at least one knowledge base"),
        (body(CONTRACTS, knowledge_base_ids=bases), "too_long"),
        (body(CONTRACTS, knowledge_base_ids=bases[:1] * 2), "distinct"),
        (body(CONTRACTS, default_model_id="gemini"), "string_pattern_mismatch"),
        (body([write()] * 51), "too_long"),
        (steps({**ask(), "questions": []}), "too_short"),
        (steps({**ask(), "questions": [question] * 6}), "too_long"),
        (steps({**ask(), "questions": [{**question, "text": "q" * 201}]}), "too_long"),
        (steps({**ask(), "questions": [{**question, "kind": "file"}]}), "literal_error"),
        (steps(search(name="n" * 81)), "too_long"),
        (steps(search(text="t" * 301)), "too_long"),
        (steps(search(text=" ")), "text to search"),
        (steps(search(max_documents=0)), "greater_than_equal"),
        (steps(search(max_documents=21)), "less_than_equal"),
        (steps(search(mode="recent", recent_days=60)), "literal_error"),
        (steps(search(mode="all")), "literal_error"),
        (steps(search(), read(instructions=f"{long}x")), "too_long"),
        (steps(search(), read(instructions="")), "too_short"),
        (steps(search(), write(instructions=f"{long}x")), "too_long"),
        (steps(search(), approve(message="m" * 301)), "too_long"),
        (steps(search(), read(instructions="a\x00b")), "NUL"),
        # Only short answers go into a search (FR-3), and only to questions that exist.
        (steps(ask("short", "long"), search(question_indexes=[1])), "short answers"),
        (steps(ask("short"), search(question_indexes=[1])), "short answers"),
        (steps(search(question_indexes=[0])), "short answers"),
        (steps(ask("short"), search(question_indexes=[0, 0])), "distinct"),
    ]
    for sent, error in refused:
        with pytest.raises(ValidationError, match=error):
            WorkflowInput.model_validate(sent)


def test_content_has_the_rules_of_a_workflow() -> None:
    """AC-6 (spec 021, FR-13): one source for the rules, whoever writes the workflow. A content has
    neither base nor model."""

    def content(steps: list[dict[str, Any]], **fields: Any) -> dict[str, Any]:
        return {"name": "Comparer des contrats", "steps": steps, **fields}

    def refused(schema: Any, sent: dict[str, Any]) -> list[Any]:
        with pytest.raises(ValidationError) as caught:
            schema.model_validate(sent)
        return caught.value.errors(include_url=False, include_context=False, include_input=False)

    for steps in (CONTRACTS, NEWS, LETTER):
        accepted = WorkflowContent.model_validate(content(steps))
        assert accepted.steps == WorkflowInput.model_validate(body(steps)).steps

    wrong: list[tuple[list[dict[str, Any]], dict[str, Any]]] = [
        ([{"block": "mail", "name": "x"}], {}),
        ([search(tools=["web"]), write()], {}),
        ([search(max_documents=21), write()], {}),
        ([search(mode="recent", recent_days=60), write()], {}),
        ([search(), write(instructions="x" * (LONGEST + 1))], {}),
        ([ask("long"), search(question_indexes=[0]), write()], {}),
        (CONTRACTS, {"name": " "}),
        (CONTRACTS, {"description": "d" * 301}),
        (CONTRACTS, {"shared_with_organization": True}),
    ]
    for steps, fields in wrong:
        errors = refused(WorkflowContent, content(steps, **fields))
        assert errors == refused(WorkflowInput, body(steps, **fields))

    # Both are left to the person: nothing else sets a workflow apart from its content.
    chosen = {"knowledge_base_ids": [str(uuid4())], "default_model_id": MODEL["id"]}
    assert set(WorkflowInput.model_fields) - set(WorkflowContent.model_fields) == set(chosen)
    for field, value in chosen.items():
        (error,) = refused(WorkflowContent, content(CONTRACTS, **{field: value}))
        assert (error["type"], error["loc"]) == ("extra_forbidden", (field,))


def test_literals_mirror_the_database() -> None:
    assert get_args(workflows.WorkflowBlock) == tables.WORKFLOW_BLOCK_VALUES
    assert get_args(workflows.WorkflowRunStatus) == tables.WORKFLOW_RUN_STATUS_VALUES
    assert get_args(workflows.WorkflowEndedReason) == tables.WORKFLOW_ENDED_REASON_VALUES
    assert get_args(workflows.WorkflowLimit) == tables.WORKFLOW_LIMIT_VALUES
    assert set(BLOCKS) == set(tables.WORKFLOW_BLOCK_VALUES)


def test_launch_and_approval_bodies() -> None:
    """FR-12, FR-17: what was shown, the answers, the documents kept; neither a limit nor a step
    can be asked for."""
    launch = {"model_id": "google_genai:gemini-test", "fingerprint": "a" * 64, "answers": ["x"]}
    LaunchRequest.model_validate(launch)
    LaunchRequest.model_validate({**launch, "answers": ["x" * LONGEST] * 5})
    approval = {"step_index": 2, "document_ids": [str(uuid4())]}
    ApprovalRequest.model_validate(approval)
    assert ApprovalRequest.model_validate({"step_index": 3}).document_ids is None

    twice = [str(uuid4())] * 2
    refused: list[tuple[Any, dict[str, Any], str]] = [
        (LaunchRequest, {**launch, "max_cost_usd": 50}, "extra_forbidden"),
        (LaunchRequest, {**launch, "answers": ["x"] * 6}, "too_long"),
        (LaunchRequest, {**launch, "answers": ["x" * (LONGEST + 1)]}, "too_long"),
        (LaunchRequest, {**launch, "answers": ["a\x00"]}, "NUL"),
        (LaunchRequest, {**launch, "fingerprint": "a"}, "string_pattern_mismatch"),
        (LaunchRequest, {"answers": []}, "missing"),
        (ApprovalRequest, {**approval, "steps": []}, "extra_forbidden"),
        (ApprovalRequest, {**approval, "document_ids": []}, "too_short"),
        (ApprovalRequest, {**approval, "document_ids": twice}, "distinct"),
        (ApprovalRequest, {**approval, "step_index": 6}, "less_than_equal"),
        (ApprovalRequest, {"document_ids": twice[:1]}, "missing"),
    ]
    for schema, sent, error in refused:
        with pytest.raises(ValidationError, match=error):
            schema.model_validate(sent)


MODEL = {"id": "google_genai:gemini-test", "display_name": "Gemini", "provider": "google_genai"}


def test_sharing_bodies_and_the_view_of_administrators() -> None:
    """AC-2, AC-14 (spec 020, FR-2, FR-14): a share names one person by address, an owner by id, the
    organization by yes or no. Administrators get five facts, and nothing of what a workflow says or
    does."""
    WorkflowSharingUpdate.model_validate({"shared_with_organization": True})
    ConfiguredAgentShareAdd.model_validate({"email": "eve@acme.test"})
    ConfiguredAgentOwnerUpdate.model_validate({"user_id": str(uuid4())})
    refused: list[tuple[Any, dict[str, Any], str]] = [
        (WorkflowSharingUpdate, {}, "missing"),
        (WorkflowSharingUpdate, {"shared_with_organization": None}, "bool_type"),
        (WorkflowSharingUpdate, {"shared_with_organization": "yes"}, "bool_type"),
        (WorkflowSharingUpdate, {"shared_with_organization": True, "role": "x"}, "extra_forbidden"),
        (ConfiguredAgentShareAdd, {"email": "eve@acme.test", "role": "x"}, "extra_forbidden"),
        (ConfiguredAgentOwnerUpdate, {"user_id": str(uuid4()), "x": 1}, "extra_forbidden"),
    ]
    for schema, sent, error in refused:
        with pytest.raises(ValidationError, match=error):
            schema.model_validate(sent)

    facts = {"id", "name", "owner", "scope", "created_at", "is_method"}
    assert set(WorkflowAdminItem.model_fields) == facts
    item: dict[str, Any] = {
        "id": str(uuid4()),
        "name": "Comparer des contrats",
        "owner": None,  # ownerless
        "scope": "private",
        "created_at": datetime(2026, 12, 25, 9, tzinfo=UTC).isoformat(),
        "is_method": False,
    }
    told = WorkflowAdminItem.model_validate(item | {"description": "x", "steps": []})
    assert set(told.model_dump()) == facts


def waiting_run(**approval: Any) -> dict[str, Any]:
    return {
        "run_id": str(uuid4()),
        "workflow_id": str(uuid4()),
        "status": "waiting",
        "ended_reason": None,
        "steps": [{"block": "search", "name": "Trouver"}, {"block": "approve", "name": "Vérifier"}],
        "step_index": 1,
        "model": MODEL,
        "approval": {
            "kind": "documents",
            "message": "",
            "deadline": datetime(2026, 12, 25, 9, tzinfo=UTC).isoformat(),
            "documents": [{"document_id": str(uuid4()), "name": "Contrat.pdf", "pages": 12}],
            "text": None,
            "citations": [],
            "spent_usd": 1.0,
            "reserved_usd": 3.0,
            "may_stop_early": False,
            **approval,
        },
    }


def test_what_the_server_may_say() -> None:
    """The invariants that the interface relies on, checked where the answers are built."""
    WorkflowRun.model_validate(waiting_run())
    # A text whose sources are no longer readable is not shown, and the run still waits (FR-28).
    WorkflowRun.model_validate(waiting_run(kind="text", documents=[], text=None))
    final = {
        "text": "Trois mois.",
        "outcome": "answered",
        "citations": [],
        "readings": [],
        "limits": [],
        "incomplete": False,
        "truncated": False,
        "failed_step": None,
        "cost_usd": 0.4,
    }
    WorkflowFinal.model_validate(final)
    WorkflowProgress(step_index=1, block="read", documents_read=4, documents_total=12)

    refused: list[tuple[Any, dict[str, Any]]] = [
        (WorkflowRun, {**waiting_run(), "approval": None}),
        (WorkflowRun, {**waiting_run(), "status": "expired"}),
        (WorkflowRun, waiting_run(text="x")),
        (WorkflowRun, waiting_run(kind="text", text="x")),
        # A partial result never looks whole (FR-23, FR-24).
        (WorkflowFinal, {**final, "failed_step": 4}),
        (WorkflowFinal, {**final, "limits": ["cost"]}),
        (WorkflowFinal, {**final, "limits": ["searches"], "incomplete": True}),
        (WorkflowProgress, {"step_index": 1, "block": "read"}),
        (WorkflowProgress, {"step_index": 0, "block": "search", "documents_read": 1}),
        (WorkflowProgress, {"step_index": 1, "block": "approve"}),
        (LaunchPreview, {"fingerprint": "x"}),
    ]
    for schema, sent in refused:
        with pytest.raises(ValidationError):
            schema.model_validate(sent)
