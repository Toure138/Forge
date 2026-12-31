"""Organizations.

GET  /organizations  -> the user's organizations, role in each (`organization:list`)
POST /organizations  -> create one; the user becomes its sole Owner (`organization:create`)
GET  /organization   -> the active organization, role and permissions (`organization:read`)
PATCH /organization  -> rename it (`organization:rename`)
POST /organization/leave -> the user leaves it, unless last Owner (`organization:leave`)
PUT  /organization/result-export -> allow or stop the sending of results to Google (spec 022,
                                    `results:manage_export`)
PUT  /organization/result-files -> allow or stop the files made from a result (spec 036, same)
GET, PUT /organization/mail-sending -> whether its people may send emails, to whom and how many
                                       (spec 041, `mail:manage_sending`)
GET, PUT /organization/web -> whether its Missions may search the web, and which sites (spec 037,
                              `web:manage`)

GET, POST, DELETE /organization/deletion -> what would be erased, ask for it, take it back (spec
                                            030, `organization:delete`)

Routes under `/organization` act in the organization named by `X-Organization-Id`, once
`authz.require(...)` has proven the user's membership.
"""

from typing import Annotated

from fastapi import APIRouter, Request, Response

from app.api.dependencies import CatalogDep, ClockDep, SettingsDep
from app.auth.dependencies import Principal
from app.core.authz import OrgContext, permissions_for, require, require_authenticated
from app.core.config import Settings
from app.db.context import RequestDbDep
from app.schemas.calendar import CalendarAccessSetting
from app.schemas.copilot import CopilotActionsSetting, CopilotSetting, CopilotSites
from app.schemas.emails import MailSendingSetting
from app.schemas.mail import MailAccessSetting
from app.schemas.organizations import (
    ActiveOrganization,
    DeletionPreview,
    DeletionRequest,
    OrganizationCreate,
    OrganizationDeletion,
    OrganizationRename,
    OrganizationSummary,
)
from app.schemas.result_exports import ResultExportSetting
from app.schemas.result_files import ResultFilesSetting
from app.schemas.web import WebSetting, WebSettings
from app.services import (
    copilot_sites,
    mail_sending,
    memberships,
    organization_deletion,
    organizations,
    web_settings,
)

router = APIRouter(tags=["organizations"])


def _summary(organization: organizations.Organization) -> OrganizationSummary:
    due_at = organization.deletion_due_at
    return OrganizationSummary(
        id=organization.id,
        name=organization.name,
        role=organization.role.value,
        deletion=None
        if due_at is None
        else OrganizationDeletion(
            due_at=due_at, can_cancel="organization:delete" in permissions_for(organization.role)
        ),
    )


def active_organization(
    ctx: OrgContext, settings: Settings, name: str | None = None
) -> ActiveOrganization:
    return ActiveOrganization(
        id=ctx.organization_id,
        name=ctx.organization_name if name is None else name,
        role=ctx.role.value,
        permissions=sorted(ctx.permissions),
        result_export_enabled=ctx.result_export_enabled,
        mail_access=ctx.mail_access,
        calendar_access=ctx.calendar_access,
        mail_sending=ctx.mail_sending,
        copilot_access=ctx.copilot_access,
        result_files_enabled=ctx.result_files_enabled,
        public_data=ctx.public_data and settings.public_data_enabled,
        support_available=ctx.support_available,
        forge_home=settings.forge_home,
    )


@router.get(
    "/organizations", name="list_my_organizations", response_model=list[OrganizationSummary]
)
async def list_my_organizations(
    _: Annotated[Principal, require_authenticated("organization:list")],
    db: RequestDbDep,
    clock: ClockDep,
) -> list[OrganizationSummary]:
    """Those whose deletion is asked stay in the list, with the date; from that date on they do
    not exist any more (spec 030, FR-6, FR-10)."""
    now = clock.now()
    return [
        _summary(organization)
        for organization in await organizations.list_mine(db)
        if organization.deletion_due_at is None or organization.deletion_due_at > now
    ]


@router.post(
    "/organizations",
    name="create_organization",
    response_model=OrganizationSummary,
    status_code=201,
)
async def create_organization(
    body: OrganizationCreate,
    _: Annotated[Principal, require_authenticated("organization:create")],
    db: RequestDbDep,
    clock: ClockDep,
    settings: SettingsDep,
    catalog: CatalogDep,
) -> OrganizationSummary:
    # The platform default at creation time (FR-9): validated against the catalog at startup.
    # Its entry, because its data destination decides the confidential rule (spec 004, FR-53).
    organization = await organizations.create(
        db, name=body.name, default_model=catalog.require(settings.llm_model), now=clock.now()
    )
    return _summary(organization)


@router.get("/organization", name="get_active_organization", response_model=ActiveOrganization)
async def get_active_organization(
    ctx: Annotated[OrgContext, require("organization:read")], settings: SettingsDep
) -> ActiveOrganization:
    return active_organization(ctx, settings)


@router.patch("/organization", name="rename_organization", response_model=ActiveOrganization)
async def rename_organization(
    body: OrganizationRename,
    ctx: Annotated[OrgContext, require("organization:rename")],
    db: RequestDbDep,
    clock: ClockDep,
    settings: SettingsDep,
) -> ActiveOrganization:
    await organizations.rename(db, name=body.name, now=clock.now())
    return active_organization(ctx, settings, name=body.name)


@router.put(
    "/organization/result-export",
    name="set_result_export",
    response_model=ActiveOrganization,
)
async def set_result_export(
    body: ResultExportSetting,
    ctx: Annotated[OrgContext, require("results:manage_export")],
    db: RequestDbDep,
    clock: ClockDep,
    settings: SettingsDep,
) -> ActiveOrganization:
    await organizations.set_result_export(db, enabled=body.enabled, now=clock.now())
    return active_organization(ctx, settings).model_copy(
        update={"result_export_enabled": body.enabled}
    )


@router.put(
    "/organization/result-files", name="set_result_files", response_model=ActiveOrganization
)
async def set_result_files(
    body: ResultFilesSetting,
    ctx: Annotated[OrgContext, require("results:manage_export")],
    db: RequestDbDep,
    clock: ClockDep,
    settings: SettingsDep,
) -> ActiveOrganization:
    await organizations.set_result_files(db, enabled=body.enabled, now=clock.now())
    return active_organization(ctx, settings).model_copy(
        update={"result_files_enabled": body.enabled}
    )


@router.put("/organization/mail-access", name="set_mail_access", response_model=ActiveOrganization)
async def set_mail_access(
    body: MailAccessSetting,
    ctx: Annotated[OrgContext, require("mail:manage")],
    db: RequestDbDep,
    clock: ClockDep,
    settings: SettingsDep,
) -> ActiveOrganization:
    await organizations.set_mail_access(db, mode=body.mode, now=clock.now())
    return active_organization(ctx, settings).model_copy(update={"mail_access": body.mode})


@router.put(
    "/organization/calendar-access", name="set_calendar_access", response_model=ActiveOrganization
)
async def set_calendar_access(
    body: CalendarAccessSetting,
    ctx: Annotated[OrgContext, require("calendar:manage")],
    db: RequestDbDep,
    clock: ClockDep,
    settings: SettingsDep,
) -> ActiveOrganization:
    await organizations.set_calendar_access(db, mode=body.mode, now=clock.now())
    return active_organization(ctx, settings).model_copy(update={"calendar_access": body.mode})


@router.get(
    "/organization/mail-sending", name="get_mail_sending", response_model=MailSendingSetting
)
async def get_mail_sending(
    _: Annotated[OrgContext, require("mail:manage_sending")], db: RequestDbDep
) -> MailSendingSetting:
    return await mail_sending.read(db)


@router.put(
    "/organization/mail-sending", name="set_mail_sending", response_model=MailSendingSetting
)
async def set_mail_sending(
    body: MailSendingSetting,
    _: Annotated[OrgContext, require("mail:manage_sending")],
    db: RequestDbDep,
    clock: ClockDep,
) -> MailSendingSetting:
    """Spec 041 (FR-15, FR-18)."""
    return await mail_sending.change(db, body, now=clock.now())


@router.put("/organization/copilot", name="set_copilot_access", response_model=ActiveOrganization)
async def set_copilot_access(
    body: CopilotSetting,
    ctx: Annotated[OrgContext, require("copilot:manage")],
    db: RequestDbDep,
    clock: ClockDep,
    settings: SettingsDep,
) -> ActiveOrganization:
    """Spec 042 (FR-20)."""
    await organizations.set_copilot_access(db, access=body.access, now=clock.now())
    return active_organization(ctx, settings).model_copy(update={"copilot_access": body.access})


@router.get("/organization/copilot/sites", name="get_copilot_sites", response_model=CopilotSites)
async def get_copilot_sites(
    _: Annotated[OrgContext, require("copilot:manage")], db: RequestDbDep
) -> CopilotSites:
    """The sites forbidden by the organization (FR-21), never those that someone visits."""
    return CopilotSites(sites=await copilot_sites.of_organization(db))


@router.put("/organization/copilot/sites", name="set_copilot_sites", response_model=CopilotSites)
async def set_copilot_sites(
    body: CopilotSites,
    _: Annotated[OrgContext, require("copilot:manage")],
    db: RequestDbDep,
    clock: ClockDep,
) -> CopilotSites:
    return CopilotSites(sites=await copilot_sites.replace(db, body.sites, now=clock.now()))


@router.get(
    "/organization/copilot/actions",
    name="get_copilot_actions",
    response_model=CopilotActionsSetting,
)
async def get_copilot_actions(
    _: Annotated[OrgContext, require("copilot:manage")], db: RequestDbDep
) -> CopilotActionsSetting:
    """Whether the copilot may act on a page, and on which sites only (spec 043, FR-1)."""
    return await copilot_sites.actions_setting(db)


@router.put(
    "/organization/copilot/actions",
    name="set_copilot_actions",
    response_model=CopilotActionsSetting,
)
async def set_copilot_actions(
    body: CopilotActionsSetting,
    _: Annotated[OrgContext, require("copilot:manage")],
    db: RequestDbDep,
    clock: ClockDep,
) -> CopilotActionsSetting:
    return await copilot_sites.change_actions(db, body, now=clock.now())


def _web_settings(setting: WebSetting, request: Request) -> WebSettings:
    available = request.app.state.web_engine is not None
    return WebSettings(**setting.model_dump(), available=available)


@router.get("/organization/web", name="get_web_settings", response_model=WebSettings)
async def get_web_settings(
    _: Annotated[OrgContext, require("web:manage")], db: RequestDbDep, request: Request
) -> WebSettings:
    return _web_settings(await web_settings.read(db), request)


@router.put("/organization/web", name="set_web_settings", response_model=WebSettings)
async def set_web_settings(
    body: WebSetting,
    _: Annotated[OrgContext, require("web:manage")],
    db: RequestDbDep,
    clock: ClockDep,
    request: Request,
) -> WebSettings:
    """Spec 037 (FR-14)."""
    return _web_settings(await web_settings.change(db, body, now=clock.now()), request)


@router.post(
    "/organization/leave", name="leave_organization", status_code=204, response_class=Response
)
async def leave_organization(
    _: Annotated[OrgContext, require("organization:leave", while_suspended=True)],
    db: RequestDbDep,
    settings: SettingsDep,
    catalog: CatalogDep,
    clock: ClockDep,
) -> Response:
    await memberships.leave(db, settings=settings, catalog=catalog, now=clock.now())
    return Response(status_code=204)


@router.get(
    "/organization/deletion", name="preview_organization_deletion", response_model=DeletionPreview
)
async def preview_organization_deletion(
    _: Annotated[OrgContext, require("organization:delete")], db: RequestDbDep, clock: ClockDep
) -> DeletionPreview:
    """Spec 030 (FR-2): numbers only, never a name, even of a base the Owner does not read."""
    return await organization_deletion.preview(db, now=clock.now())


@router.post(
    "/organization/deletion",
    name="schedule_organization_deletion",
    response_model=OrganizationDeletion,
)
async def schedule_organization_deletion(
    body: DeletionRequest,
    _: Annotated[OrgContext, require("organization:delete")],
    db: RequestDbDep,
    clock: ClockDep,
) -> OrganizationDeletion:
    """Suspended for everyone at once; erased at the date answered (FR-1, FR-4)."""
    due_at = await organization_deletion.schedule(db, name=body.name, now=clock.now())
    return OrganizationDeletion(due_at=due_at, can_cancel=True)


@router.delete(
    "/organization/deletion",
    name="cancel_organization_deletion",
    status_code=204,
    response_class=Response,
)
async def cancel_organization_deletion(
    _: Annotated[OrgContext, require("organization:delete", while_suspended=True)],
    db: RequestDbDep,
    clock: ClockDep,
) -> Response:
    await organization_deletion.cancel(db, now=clock.now())
    return Response(status_code=204)
