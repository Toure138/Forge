"""A mail workflow searches metadata before approval and reads only kept messages."""

import base64
from dataclasses import replace
from datetime import timedelta
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from app.agents.blocks.limits import ApprovedRun
from app.agents.blocks.write import NothingRead
from app.agents.workflow.context import Finished, Waiting, WorkflowContext
from app.agents.workflow.cost import maximum_micros, writing_reserve
from app.agents.workflow.personal import FoundItems
from app.auth.dependencies import Principal
from app.core.clock import SystemClock
from app.core.mail_refs import MailRefs
from app.drive.gmail import GmailClient, GmailMetadata, GmailResult
from app.schemas.workflows import ApproveStep, ReadStep, SearchStep, WriteStep
from app.services.google_grants import GrantConnection
from app.services.mail_access import MailAccess
from app.services.mail_connections import MailConnections
from app.services.personal_access import SourceUnavailable
from app.services.workflow_runs import _kept
from tests.agents.bench import Bench, permitted
from tests.agents.test_workflow_graph import run, writer
from tests.agents.test_workflow_maximum import CHEAP, limits
from tests.fakes.models import FakeModels


def setup(bench: Bench, *, count=2, length=100, text_approval=False):
    principal = Principal(uuid4(), "mail@example.test", "mail@example.test", "M", None)
    run_id = uuid4()
    keys = MailRefs(b"a" * 32, b"b" * 32)
    now = bench.world.now
    grants = MagicMock(spec=MailConnections)
    grants.available = True
    grants.current = AsyncMock(
        return_value=GrantConnection(uuid4(), "mail@example.test", "connected", b"")
    )
    grants.refresh_token = AsyncMock(return_value="refresh")
    grants.tokens = MagicMock()
    grants.tokens.get = AsyncMock(return_value="access")
    gmail = MagicMock(spec=GmailClient)
    metadata = tuple(
        GmailMetadata(f"mail-{i}", "sender@example.test", f"Subject {i}", now) for i in range(count)
    )
    gmail.search.return_value = GmailResult("found", metadata)
    gmail.metadata.side_effect = lambda token, gmail_id: GmailResult(
        "found", next(m for m in metadata if m.gmail_id == gmail_id)
    )
    data = base64.urlsafe_b64encode(("a" * length).encode()).decode()

    def message(token, gmail_id):
        return GmailResult(
            "found",
            {
                "id": gmail_id,
                "internalDate": str(int(now.timestamp() * 1000)),
                "payload": {"mimeType": "text/plain", "body": {"data": data}},
            },
        )

    gmail.message.side_effect = message
    steps = [
        SearchStep(
            block="search",
            name="Search",
            mode="mail",
            text="contrat",
            recent_days=7,
            max_documents=20,
        ),
        ApproveStep(block="approve", name="Approve"),
        ReadStep(block="read", name="Read", instructions="Read the contract"),
        WriteStep(block="write", name="Write", instructions="Summarize"),
    ]
    if text_approval:
        steps += [
            ApproveStep(block="approve", name="Approve text"),
            WriteStep(block="write", name="Rewrite", instructions="Summarize again"),
        ]

    def source(emails=()):
        return MailAccess(principal, run_id, emails, grants, gmail, keys, SystemClock())

    maximum = maximum_micros(CHEAP, steps, limits())
    writings, _ = writing_reserve(CHEAP, steps, 2, limits(cost_micros=maximum))
    meter = bench.meter(
        ApprovedRun(now, permitted), entry=CHEAP, cost_micros=maximum, writings=writings
    )
    context = WorkflowContext(source(), source, meter, steps, (), now)
    return context, gmail, source, maximum


def resume(context, waiting, source, keep=None):
    held = waiting.held
    if isinstance(held.material, FoundItems):
        selected = keep if keep is not None else [email.email_id for email in held.emails]
        held = _kept(held, selected)
    return replace(
        context,
        start=waiting.step_index + 1,
        held=held,
        access=source(held.emails),
        renew_access=lambda: source(held.emails),
    )


async def test_list_before_any_model(bench):
    context, gmail, source, _ = setup(bench)
    models = FakeModels(default=writer)
    waiting, _ = await run(models, context)
    assert isinstance(waiting, Waiting)
    assert isinstance(waiting.held.material, FoundItems)
    assert len(waiting.held.emails) == 2
    assert not models.received
    gmail.search.assert_awaited_once_with("access", "contrat", context.now - timedelta(days=7), 20)
    gmail.message.assert_not_awaited()
    kept = waiting.held.emails[1].email_id
    outcome, _ = await run(models, resume(context, waiting, source, [kept]))
    assert isinstance(outcome, Finished)
    assert outcome.readings[0].document_id == kept
    gmail.message.assert_awaited_once_with("access", "mail-1")


async def test_nothing_found(bench):
    context, gmail, _, _ = setup(bench, count=0)
    models = FakeModels(default=writer)
    outcome, _ = await run(models, context)
    assert isinstance(outcome, Finished) and outcome.answer is None
    assert not models.received
    gmail.message.assert_not_awaited()


@pytest.mark.parametrize("all_deleted", [False, True])
async def test_deleted_email_unread(bench, all_deleted):
    context, gmail, source, _ = setup(bench)
    models = FakeModels(default=writer)
    waiting, _ = await run(models, context)
    original = gmail.message.side_effect
    gmail.message.side_effect = lambda token, gmail_id: (
        GmailResult("gone") if all_deleted or gmail_id == "mail-0" else original(token, gmail_id)
    )
    resumed = resume(context, waiting, source)
    if all_deleted:
        with pytest.raises(NothingRead):
            await run(models, resumed)
        assert not models.received
    else:
        outcome, _ = await run(models, resumed)
        assert isinstance(outcome, Finished)
        assert outcome.readings[0].reading == "unread"
        assert outcome.readings[1].reading != "unread"


async def test_search_outage_two_attempts(bench):
    context, gmail, _, _ = setup(bench)
    models = FakeModels(default=writer)
    gmail.search.return_value = GmailResult("unreachable")
    with pytest.raises(SourceUnavailable, match="mail_unreachable"):
        await run(models, context)
    assert gmail.search.await_count == 2
    assert not models.received


async def test_text_approval_rereads_sources(bench):
    context, gmail, source, _ = setup(bench, text_approval=True)
    models = FakeModels(default=writer)
    first, _ = await run(models, context)
    second, _ = await run(models, resume(context, first, source))
    assert isinstance(second, Waiting)
    assert second.held.emails == first.held.emails
    assert gmail.message.await_count == 2
    outcome, _ = await run(models, resume(context, second, source))
    assert isinstance(outcome, Finished)
    assert gmail.message.await_count == 4


async def test_cost_within_maximum(bench):
    context, gmail, source, maximum = setup(bench, count=20, length=60_000)
    models = FakeModels(default=writer)
    first, _ = await run(models, context)
    assert isinstance(first, Waiting)
    assert len(first.held.emails) == 20
    outcome, _ = await run(models, resume(context, first, source))
    assert isinstance(outcome, Finished)
    assert context.meter.spent_micros <= maximum
    assert gmail.message.await_count <= 20
