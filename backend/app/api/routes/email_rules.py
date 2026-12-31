"""The rules by which the emails of a method leave without a click (spec 045; ADR-0035).

GET    /email-rules               -> `EmailRules`: those of the current person
GET    /email-rules/draft         -> what a rule would start from (`?mission_id=`)
POST   /email-rules/trial         -> what it would send today: nothing leaves, nothing is kept
POST   /email-rules               -> 201, active: the trial that is on the screen, a recent sign-in
DELETE /email-rules/{rule_id}     -> 204: it sends nothing more
POST   /email-rules/stop-all      -> `EmailRules`: none does
GET    /organization/mail-rules   -> `OrganizationRules`: numbers only
PUT    /organization/mail-rules   -> whether the rules of its people may send
POST   /organization/mail-rules/stop-all

A rule is its person's: that of anyone else, for an administrator too, is 404 `not_found`. An
administrator sees who, how many and until when, and ends them all.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Request, status

from app.api.dependencies import ClockDep, FileAccessDep
from app.api.routes.mission_emails import MailSend
from app.core.authz import OrgContext, require
from app.db.context import RequestDbDep
from app.schemas.email_rules import (
    ActivateRule,
    EmailRule,
    EmailRules,
    MailRulesSetting,
    OrganizationRules,
    RuleDraft,
    RuleTerms,
    RuleTrial,
)
from app.services import email_rules

router = APIRouter(tags=["email-rules"])

ManageSending = Annotated[OrgContext, require("mail:manage_sending")]


@router.get("/email-rules", name="list_email_rules", response_model=EmailRules)
async def list_rules(ctx: MailSend, db: RequestDbDep, request: Request) -> EmailRules:
    return await email_rules.mine(db, ctx, request.app.state)


@router.get("/email-rules/draft", name="get_email_rule_draft", response_model=RuleDraft)
async def get_draft(
    mission_id: UUID, ctx: MailSend, db: RequestDbDep, files: FileAccessDep, request: Request
) -> RuleDraft:
    return await email_rules.draft(db, ctx, request.app.state, mission_id, files)


@router.post("/email-rules/trial", name="try_email_rule", response_model=RuleTrial)
async def try_rule(
    body: RuleTerms, ctx: MailSend, db: RequestDbDep, files: FileAccessDep, request: Request
) -> RuleTrial:
    return await email_rules.trial(db, ctx, request.app.state, body, files)


@router.post(
    "/email-rules",
    name="activate_email_rule",
    response_model=EmailRule,
    status_code=status.HTTP_201_CREATED,
)
async def activate_rule(
    body: ActivateRule, ctx: MailSend, db: RequestDbDep, files: FileAccessDep, request: Request
) -> EmailRule:
    return await email_rules.activate(db, ctx, request.app.state, body, files)


@router.post("/email-rules/stop-all", name="stop_email_rules", response_model=EmailRules)
async def stop_rules(ctx: MailSend, db: RequestDbDep, request: Request) -> EmailRules:
    return await email_rules.stop_all(db, ctx, request.app.state)


@router.delete(
    "/email-rules/{rule_id}", name="stop_email_rule", status_code=status.HTTP_204_NO_CONTENT
)
async def stop_rule(rule_id: UUID, ctx: MailSend, db: RequestDbDep, request: Request) -> None:
    await email_rules.stop(db, ctx, request.app.state, rule_id)


@router.get(
    "/organization/mail-rules", name="list_organization_rules", response_model=OrganizationRules
)
async def list_organization_rules(
    ctx: ManageSending, db: RequestDbDep, clock: ClockDep
) -> OrganizationRules:
    return await email_rules.of_organization(db, ctx, clock.now())


@router.put("/organization/mail-rules", name="set_mail_rules", response_model=OrganizationRules)
async def set_mail_rules(
    body: MailRulesSetting, ctx: ManageSending, db: RequestDbDep, clock: ClockDep
) -> OrganizationRules:
    return await email_rules.allow(db, ctx, body.allowed, clock.now())


@router.post(
    "/organization/mail-rules/stop-all",
    name="stop_organization_rules",
    response_model=OrganizationRules,
)
async def stop_organization_rules(
    ctx: ManageSending, db: RequestDbDep, clock: ClockDep
) -> OrganizationRules:
    now = clock.now()
    await email_rules.end_all(db, now)
    return await email_rules.of_organization(db, ctx, now)
