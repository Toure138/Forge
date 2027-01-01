"""The services of a Mission for one person: their mail, their calendar, the external servers of the
organization (spec 044, plan P4 to P6; FR-1, FR-2, FR-6; ADR-0033).

`offered` says what a plan may use now, and why it may not use the rest: the usual reasons, never
what an administrator set. `now` reads it again for the plan that waits, or that runs: a condition
that was lost closes the offer, and the tools of a plan are those that it was made with, or none.
`outside` opens them for a run: each use asks for the rights again (`services/outside.py`).
"""

from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass
from typing import Final, get_args
from uuid import UUID

from starlette.datastructures import State

from app.agents.blocks.write import AccessLost
from app.agents.capabilities.registry import CAPABILITIES, PERSONAL, TOOL
from app.agents.mission.offered import Offered, OfferedTool
from app.agents.mission.prompts import TOOLS_BYTES, tool_shown
from app.core.authz import OrganizationPermission, OrgContext, permissions_now
from app.core.errors import ApiError
from app.core.mail_refs import CalendarRefs, MailRefs
from app.db.context import RequestDb
from app.schemas.calendar import EventPassage
from app.schemas.mail import EmailPassage
from app.schemas.missions import MissionPlan, MissionTool
from app.schemas.outside import Closable, KeptItem, OutsideSourceView, Service, ServiceReason
from app.schemas.tool_servers import ToolServerAdmin, ToolView
from app.services import mail_sending, organizations
from app.services.calendar_access import CalendarAccess
from app.services.google_grants import GoogleGrants
from app.services.mail_access import MailAccess
from app.services.mail_sending_connections import MailSendingConnections
from app.services.outside import BASES, Level, Outside, Send, ServiceNotUsed
from app.services.personal_access import (
    FoundItem,
    PersonalAccess,
    PersonalSource,
    SourceUnavailable,
    source_level_now,
)
from app.services.tool_servers import ToolServers
from app.tool_servers.portable import portable_text

# Transactions of the person of a run.
Transaction = Callable[[], AbstractAsyncContextManager[RequestDb]]

_DISABLED: Final[Mapping[PersonalSource, ServiceReason]] = {
    "mail": "mail_disabled",
    "calendar": "calendar_disabled",
}
_NOT_AUTHORIZED: Final[Mapping[PersonalSource, ServiceReason]] = {
    "mail": "mail_not_authorized",
    "calendar": "calendar_not_authorized",
}


def _permission(source: PersonalSource) -> OrganizationPermission:
    return CAPABILITIES[source].permission


def _grants(state: State, source: PersonalSource) -> GoogleGrants | None:
    grants: GoogleGrants | None = state.mail if source == "mail" else state.calendar
    return grants


async def _personal(
    db: RequestDb, ctx: OrgContext, state: State, source: PersonalSource
) -> Level | ServiceReason:
    """The level of the mail, or of the calendar, of this person now, or why it is closed."""
    grants = _grants(state, source)
    if grants is None or not grants.available:
        return _DISABLED[source]
    try:
        return await source_level_now(db, ctx, source, permission=_permission(source))
    except AccessLost:
        return _DISABLED[source]
    except SourceUnavailable as error:
        return (
            _NOT_AUTHORIZED[source]
            if error.reason == _NOT_AUTHORIZED[source]
            else _DISABLED[source]
        )


# --- the plan ---


async def offered(db: RequestDb, ctx: OrgContext, state: State, *, confidential: bool) -> Offered:
    """What a plan of this person may use now. `confidential`: something of the discussion is, whose
    requests may tell of it: nothing is offered (Q8)."""
    closed: dict[Closable, ServiceReason] = {}
    for source in get_args(PersonalSource):
        found = await _personal(db, ctx, state, source)
        if found != "standard" and found != "confidential":
            closed[source] = found
    tools = await _tools(db, ctx, state)
    if not tools:
        closed["tool"] = "tools_unavailable"
    if await most_emails(db, ctx, state) is None:
        closed["emails"] = "mail_sending_disabled"
    if confidential:
        held: dict[Closable, ServiceReason] = dict.fromkeys(
            get_args(Closable), "services_confidential"
        )
        return Offered(closed=held | closed)
    return Offered(
        mail="mail" not in closed,
        calendar="calendar" not in closed,
        tools=tools,
        emails="emails" not in closed,
        closed=closed,
    )


async def most_emails(db: RequestDb, ctx: OrgContext, state: State) -> int | None:
    """How many emails may be prepared at once for this person now (spec 041); None: none may.
    Whether they gave their authorization to send counts only once they send."""
    connections: MailSendingConnections = state.mail_sending
    if not connections.available:
        return None
    permissions = await permissions_now(db, ctx.organization_id, ctx.principal.user_id)
    if "mail:send" not in permissions:
        return None
    setting = await mail_sending.read(db)
    return None if setting.mode == "off" else setting.batch_limit


async def _tools(db: RequestDb, ctx: OrgContext, state: State) -> tuple[OfferedTool, ...]:
    """The open tools, in the order of their servers, as many as the prompt has room for."""
    servers: ToolServers = state.tool_servers
    if TOOL.permission not in await permissions_now(db, ctx.organization_id, ctx.principal.user_id):
        return ()
    found: list[OfferedTool] = []
    room = TOOLS_BYTES
    for choice in (await servers.list_choices(db)).servers:
        if choice.connection not in (None, "connected"):
            continue
        server = await servers.for_run(db, choice.id, lock=False)
        for tool in server.tools:
            if not _usable(tool):
                continue
            one = OfferedTool(
                server_id=server.id,
                server=server.name,
                host=server.host,
                name=tool.name,
                kind=tool.kind,
                fingerprint=tool.fingerprint,
                description=tool.description,
                schema=portable_text(tool.input_schema_text),
            )
            size = len(tool_shown(one, 100).encode("utf-8", "surrogatepass")) + 1
            if size <= room:
                room -= size
                found.append(one)
    return tuple(found)


def _usable(tool: ToolView) -> bool:
    return tool.open and tool.present and not tool.changed and tool.unusable_reason is None


# --- the offer, and what may go on ---


@dataclass(frozen=True)
class Now:
    """The services that a plan uses, as they are now. `levels`: of those that are still open;
    `closed`: why the others are not."""

    levels: Mapping[Service, Level]
    closed: tuple[ServiceReason, ...] = ()

    @property
    def confidential(self) -> bool:
        return "confidential" in self.levels.values()

    @property
    def by_base(self) -> dict[UUID, str]:
        """The level of what each one gives, by its reserved base (`capabilities.labels.label_of`):
        that of a confidential server is its own (ADR-0033, point 3)."""
        return {
            BASES[name]: "server_confidential"
            if name == "tool" and level == "confidential"
            else level
            for name, level in self.levels.items()
        }


async def now(db: RequestDb, ctx: OrgContext, state: State, plan: MissionPlan) -> Now:
    used = {task.capability for task in plan.tasks}
    levels: dict[Service, Level] = {}
    closed: list[ServiceReason] = []
    for source in get_args(PersonalSource):
        if source not in used & PERSONAL:
            continue
        found = await _personal(db, ctx, state, source)
        if found == "standard" or found == "confidential":
            levels[source] = found
        else:
            closed.append(found)
    for task in plan.tasks:
        if task.tool is None:
            continue
        try:
            levels["tool"] = (await _server_of(db, ctx, state.tool_servers, task.tool)).level
        except (ServiceNotUsed, AccessLost):
            closed.append("tools_unavailable")
    if plan.emails and await most_emails(db, ctx, state) is None:
        closed.append("mail_sending_disabled")
    if "tools_unavailable" in closed:
        levels.pop("tool", None)
    return Now(levels, tuple(dict.fromkeys(closed)))


async def _server_of(
    db: RequestDb, ctx: OrgContext, servers: ToolServers, tool: MissionTool
) -> ToolServerAdmin:
    """The server of `tool`, which is still the one that the plan was made with."""
    await organizations.require_open(db)
    permissions = await permissions_now(db, ctx.organization_id, ctx.principal.user_id)
    if TOOL.permission not in permissions:
        raise AccessLost
    if not servers.available:
        raise ServiceNotUsed
    try:
        server = await servers.for_run(db, tool.server_id, lock=False)
    except ApiError as error:
        raise ServiceNotUsed from error
    if not server.is_ready or server.host != tool.host or _tool_of(server, tool) is None:
        raise ServiceNotUsed
    return server


def _tool_of(server: ToolServerAdmin, tool: MissionTool) -> ToolView | None:
    return next(
        (
            one
            for one in server.tools
            if _usable(one)
            and (one.name, one.kind, one.fingerprint) == (tool.name, tool.kind, tool.fingerprint)
        ),
        None,
    )


# --- the run ---


class _Servers:
    """`services.outside.Tools`, for one person."""

    def __init__(self, servers: ToolServers, ctx: OrgContext, transaction: Transaction) -> None:
        self._servers, self._ctx, self._transaction = servers, ctx, transaction

    async def _now(self, tool: MissionTool) -> ToolServerAdmin:
        async with self._transaction() as db:
            return await _server_of(db, self._ctx, self._servers, tool)

    async def level(self, tool: MissionTool) -> Level:
        return (await self._now(tool)).level

    async def schema(self, tool: MissionTool) -> tuple[str, str]:
        found = _tool_of(await self._now(tool), tool)
        assert found is not None
        return found.description, portable_text(found.input_schema_text)

    @asynccontextmanager
    async def connect(self, tool: MissionTool, level: Level) -> AsyncIterator[Send]:
        """`external_run` reads the catalog of the server now, and refuses what changed."""
        server = await self._now(tool)
        if server.level != level:
            raise ServiceNotUsed
        try:
            async with self._servers.external_run(self._ctx, server) as external:
                found = None if external is None else external.tools.get(f"ext_{tool.name}")
                if (
                    external is None
                    or found is None
                    or (external.host, found.kind, found.fingerprint)
                    != (tool.host, tool.kind, tool.fingerprint)
                ):
                    raise ServiceNotUsed
                session = external.session

                async def send(arguments: Mapping[str, object]) -> Mapping[str, object]:
                    return await session.call_tool(tool.name, arguments)

                yield send
        except ApiError as error:
            raise (
                AccessLost() if error.code == "permission_denied" else ServiceNotUsed()
            ) from error


def personal_access(
    state: State, ctx: OrgContext, run_id: UUID, source: PersonalSource
) -> PersonalAccess:
    """The mail, or the calendar, of the current person: nothing of it can be read before it is
    given (`PersonalAccess.add`). `run_id`: what its references are sealed for."""
    if source == "calendar":
        return CalendarAccess(
            ctx.principal,
            run_id,
            (),
            state.calendar,
            state.calendar_client,
            CalendarRefs.from_settings(state.settings),
            state.clock,
        )
    return MailAccess(
        ctx.principal,
        run_id,
        (),
        state.mail,
        state.gmail,
        MailRefs.from_settings(state.settings),
        state.clock,
    )


def outside(state: State, ctx: OrgContext, mission_id: UUID, transaction: Transaction) -> Outside:
    """What a run of this person takes outside Forge."""

    async def permit(source: PersonalSource) -> Level:
        async with transaction() as db:
            return await source_level_now(db, ctx, source, permission=_permission(source))

    return Outside(
        open_personal=lambda source: personal_access(state, ctx, mission_id, source),
        permit=permit,
        tools=_Servers(state.tool_servers, ctx, transaction),
        now=state.clock.now,
    )


# --- once the Mission is over: what its result cites, read at Google again ---


def _reopened(
    state: State, ctx: OrgContext, mission_id: UUID, items: Sequence[KeptItem]
) -> PersonalAccess:
    """The access to these items, all of the same source, and to nothing else."""
    access = personal_access(state, ctx, mission_id, items[0].source)
    access.add([FoundItem(one.item_id, one.ref) for one in items])
    return access


async def open_source(
    db: RequestDb, ctx: OrgContext, state: State, mission_id: UUID, item: KeptItem
) -> OutsideSourceView:
    """The email or the event that a result cites, with the rights of the moment. Out of reach,
    deleted, or changed where it was cited: « unavailable », and nothing else (specs 023, 029)."""
    try:
        await source_level_now(db, ctx, item.source, permission=_permission(item.source))
        await db.release()
        access = _reopened(state, ctx, mission_id, [item])
        for passage in await access.passages([item.chunk_id]):
            if isinstance(access, MailAccess):
                for email in await access.approval_emails([item.item_id]):
                    told = email.model_dump(exclude={"email_id"})
                    shown = EmailPassage(**told, text=passage.text)
                    return OutsideSourceView(status="available", email=shown)
            elif isinstance(access, CalendarAccess):
                for event in await access.approval_events([item.item_id]):
                    told = event.model_dump(exclude={"event_id", "private"})
                    return OutsideSourceView(
                        status="available", event=EventPassage(**told, text=passage.text)
                    )
    except (SourceUnavailable, AccessLost):
        pass
    return OutsideSourceView(status="unavailable")


async def titles_of(
    state: State, ctx: OrgContext, mission_id: UUID, items: Sequence[KeptItem]
) -> dict[int, str]:
    """What says which ones they are, read now, for a file that the person makes; without those
    that Google does not give any more."""
    found: dict[int, str] = {}
    for source in get_args(PersonalSource):
        mine = [one for one in items if one.source == source]
        if not mine:
            continue
        access, wanted = _reopened(state, ctx, mission_id, mine), [one.item_id for one in mine]
        told: dict[UUID, str] = {}
        if isinstance(access, MailAccess):
            told = {
                email.email_id: f"{email.subject} — {email.sender}, {email.date.isoformat()}"
                for email in await access.approval_emails(wanted)
            }
        elif isinstance(access, CalendarAccess):
            told = {
                event.event_id: f"{event.title}, {event.start_date.isoformat()}"
                for event in await access.approval_events(wanted)
            }
        found |= {one.n: told[one.item_id] for one in mine if one.item_id in told}
    return found
