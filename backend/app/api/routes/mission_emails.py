"""The emails that a Mission prepared (spec 041, plan « Contrat »; ADR-0034).

GET    /missions/{mission_id}/emails              -> `EmailBatchView`
PUT    /missions/{mission_id}/emails/messages/{n} -> one email as the person corrects it
DELETE /missions/{mission_id}/emails/messages/{n} -> one email less (`?version=`)
POST   /missions/{mission_id}/emails/send         -> the confirmation: nothing leaves yet
POST   /missions/{mission_id}/emails/next         -> the next email leaves, and only that one
POST   /missions/{mission_id}/emails/stop         -> no other one follows

A batch is the current person's: that of anyone else, administrators included, is 404
`conversation_not_found`, like a Mission without any. To see them and to stop need `agents:use`; the
rest, `mail:send`: whoever loses it sends nothing more, and the worker ends their batch. A change
names the version that is shown: another one is 409 `emails_changed`, and a batch that does not wait
any more 409 `emails_over`.

`?by_rule=true` (spec 045): the batch that leaves by a rule, if there is one, seen, followed and
stopped the same way. It has no other route: nothing of it is corrected nor confirmed.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Path, Query, Request

from app.api.dependencies import FileAccessDep
from app.api.routes.missions import MissionsUse
from app.core.authz import OrgContext, require
from app.db.context import RequestDbDep
from app.schemas.emails import MAX_BATCH, ConfirmEmails, CorrectEmail, EmailBatchView
from app.services import email_batches, email_sending

router = APIRouter(prefix="/missions/{mission_id}/emails", tags=["missions"])

MailSend = Annotated[OrgContext, require("mail:send")]
ByRule = Annotated[bool, Query()]
Place = Annotated[int, Path(ge=1, le=MAX_BATCH)]


@router.get("", name="get_mission_emails", response_model=EmailBatchView)
async def get_emails(
    mission_id: UUID,
    ctx: MissionsUse,
    db: RequestDbDep,
    files: FileAccessDep,
    request: Request,
    by_rule: ByRule = False,
) -> EmailBatchView:
    return await email_batches.shown(db, ctx, request.app.state, mission_id, files, by_rule=by_rule)


@router.put("/messages/{n}", name="correct_mission_email", response_model=EmailBatchView)
async def correct_email(
    mission_id: UUID,
    n: Place,
    body: CorrectEmail,
    ctx: MailSend,
    db: RequestDbDep,
    request: Request,
) -> EmailBatchView:
    return await email_batches.correct(db, ctx, request.app.state, mission_id, n, body)


@router.delete("/messages/{n}", name="remove_mission_email", response_model=EmailBatchView)
async def remove_email(
    mission_id: UUID,
    n: Place,
    version: Annotated[int, Query(ge=1)],
    ctx: MailSend,
    db: RequestDbDep,
    request: Request,
) -> EmailBatchView:
    return await email_batches.remove(db, ctx, request.app.state, mission_id, n, version)


@router.post("/send", name="confirm_mission_emails", response_model=EmailBatchView)
async def confirm_emails(
    mission_id: UUID,
    body: ConfirmEmails,
    ctx: MailSend,
    db: RequestDbDep,
    files: FileAccessDep,
    request: Request,
) -> EmailBatchView:
    return await email_batches.confirm(db, ctx, request.app.state, mission_id, body, files)


@router.post("/next", name="send_next_mission_email", response_model=EmailBatchView)
async def send_next_email(
    mission_id: UUID,
    ctx: MailSend,
    db: RequestDbDep,
    files: FileAccessDep,
    request: Request,
    by_rule: ByRule = False,
) -> EmailBatchView:
    return await email_sending.send_next(
        db, ctx, request.app.state, mission_id, files, by_rule=by_rule
    )


@router.post("/stop", name="stop_mission_emails", response_model=EmailBatchView)
async def stop_emails(
    mission_id: UUID,
    ctx: MissionsUse,
    db: RequestDbDep,
    request: Request,
    by_rule: ByRule = False,
) -> EmailBatchView:
    return await email_batches.stop(db, ctx, request.app.state, mission_id, by_rule=by_rule)
