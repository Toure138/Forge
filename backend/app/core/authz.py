"""Authorization model: permissions, roles and role-management rules (constitution XI).

This module is the ONLY place that gives role names a meaning. The rest of the code checks
permissions (`require("members:manage")`, `can_manage_role`), never role names. The only other
mentions of role names are mirrors checked by `test_schema_literals_match_authz` in
`tests/test_authz.py` (`app/schemas/common.py` for the API contract, `app/db/tables.py` for the
CHECK constraint) and the "at least one Owner" business invariant (`app/services/memberships.py`).

Route dependencies: `require_authenticated(perm)` (any valid session), `require(perm)` (a
permission in the active organization, `X-Organization-Id`) and, since spec 006,
`require_somewhere(perm)` (a permission in at least one of the user's organizations). Each one
carries `__forge_permission__`, which the route-protection test looks for (FR-25).

Spec 004 adds the knowledge base roles (`KnowledgeBaseRole`, `KB_ROLE_PERMISSIONS`: FR-5), whose
names have a meaning here only too (mirrors: `app/schemas/knowledge_bases.py`,
`app/db/tables.py`), the rules of member management of a base (`can_manage_kb_member`,
`assignable_kb_roles`: a Guest may only be a Reader, spec 009), and the
single gate of the routes of a base, `require_kb(perm, administer=...)` (declares `kb:*`; the
reading of the base and of the user's base role is in `app/services/knowledge_bases.py`).

Spec 009 adds the rights on a configured agent (ADR-0012): `agent_actions` is the only place that
derives them, from the permissions, the ownership and the shares. They never give a right on a base.
`require_agent(action)` is the single gate of the routes of an agent (declares `agent:*`; the
reading of the agent is in `app/services/configured_agents.py`).

Spec 020 does the same for a workflow (`workflow_actions`, `require_workflow(action)`,
`workflow:*`; the reading of the workflow is in `app/services/workflows.py`): only its owner reads
or changes it, whoever it is shared with may only launch it, with their own rights on its bases.
"""

from collections.abc import Callable, Set
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Any, Final, Literal, get_args
from uuid import UUID

from fastapi import Depends, HTTPException, Request
from sqlalchemy import select

from app.auth.dependencies import (
    CurrentLinkDep,
    CurrentSessionDep,
    LinkedBrowser,
    Principal,
    SessionPrincipal,
)
from app.core.clock import Clock
from app.core.config import Settings
from app.core.errors import ApiError
from app.core.security_log import SecurityEventName, security_event
from app.db import tables
from app.db.context import RequestDb, RequestDbDep
from app.schemas.calendar import CalendarAccessMode
from app.schemas.copilot import CopilotAccess
from app.schemas.emails import MailSendingMode
from app.schemas.mail import MailAccessMode


class Role(StrEnum):
    OWNER = "owner"
    ADMIN = "admin"
    MEMBER = "member"
    GUEST = "guest"


# Granted to any valid session, whatever the organization: none of them reads or writes the data
# of an organization (the cross-organization reads « mine » are limited to the current user).
UserPermission = Literal[
    "session:read",
    "session:logout",
    "organization:list",
    "organization:create",
    "invitation:respond",
    # Spec 006 (plan P15): see and disconnect one's own Drive connection, a datum of the person
    # (FR-7), still possible once one may no longer connect (FR-9).
    "drive:manage_own",
    # Spec 042 (FR-18): see and cut the browsers linked to one's copilot, still possible once one
    # may no longer use it.
    "copilot:manage_own",
    # Spec 056 (FR-3): bring back one's own agreement from the publisher of a tool server; whether
    # one may use the servers of the organization is asked again there.
    "tools:manage_own",
]

# Granted by a role, inside the active organization only (obtained through a membership).
OrganizationPermission = Literal[
    "organization:read",
    "organization:leave",
    "organization:rename",
    "organization:delete",  # spec 030 (FR-1): the Owner alone
    "agents:use",
    "members:read",
    "members:manage",
    "admins:manage",
    "owners:manage",
    "audit:read",
    "models:read",  # the full catalog and the organization's model rules (spec 003)
    "models:manage",  # allow, remove, set the default model of the organization (spec 003)
    # Spec 004 (FR-65): create a base and be a member of one; required by every base route.
    "knowledge_bases:use",
    # Spec 004 (FR-10 to FR-12, FR-55): see every base (metadata only), delete one, designate its
    # Owner, add oneself, change its level, without being a member. Never a read of its content.
    "knowledge_bases:administer",
    # Spec 006 (FR-1, FR-55): connect one's Drive. Required in at least one organization of the
    # user, whatever the active one (`require_somewhere`, precision 9 of the plan).
    "drive:connect",
    # Spec 009 (ADR-0012): use the agents shared with me by name, open the passages they cited, be a
    # Reader of a base. It opens no route of a base, and an agent shared with the whole organization
    # needs `agents:use`: a Guest has neither.
    "configured_agents:use",
    "configured_agents:create",  # create an agent, and be the owner of one
    # See every agent (metadata only), delete one, designate its owner: never read its
    # instructions nor question it (FR-16).
    "configured_agents:administer",
    # Spec 013: see one's own spending of the month (FR-17); see the organization's, by person, and
    # change its limits (FR-2, FR-18).
    "spending:read_own",
    "spending:manage",
    # Spec 018 (FR-1): create, change, launch and delete one's own workflows. A Guest has none.
    "workflows:use",
    # Spec 020 (FR-14 to FR-16): see every workflow (metadata only), delete one, designate its
    # owner: never read its steps nor launch it.
    "workflows:administer",
    # Spec 022 (FR-15): send the result of one's own run to Google Docs or Sheets. A Guest has
    # none. The rights on the bases and the documents of the run are read again at each sending.
    "results:export",
    # Spec 036 (FR-1, FR-15): download the result of one's own request as a file. A Guest has none.
    "results:download",
    # Spec 022 (FR-14), spec 036 (FR-15): allow or stop, for the whole organization, the sending to
    # Google and the files made from a result.
    "results:manage_export",
    # Spec 023: personal mail authorization and organization-level access setting.
    "mail:connect",
    "mail:manage",
    # Spec 029: the same for one's calendar, apart.
    "calendar:connect",
    "calendar:manage",
    # Spec 041 (FR-18, FR-19): send an email from one's own Gmail, after one's own click; set what
    # the organization allows of it.
    "mail:send",
    "mail:manage_sending",
    "tool_servers:manage",
    # Spec 052 (FR-1 to FR-7): connect a database of the organization, open its tables, say to whom.
    "data_sources:manage",
    "conversations:manage_own",
    "attachments:add",  # spec 017: upload to one's own RAG or configured-agent conversation
    # Spec 042 (FR-20 to FR-22): ask from the browser; set what the organization allows of it.
    "copilot:use",
    "copilot:manage",
    # Spec 043 (FR-19): let it act on a page, from a browser linked for that.
    "copilot:act",
    # Spec 037 (FR-14, FR-15): let a Mission search the web; set what the organization allows of it.
    "web:use",
    "web:manage",
    # Spec 031 (FR-5, FR-7, FR-8): see that a support access is open; the code, the requests and
    # every decision about them.
    "support:read",
    "support:manage",
]

# Given by a setting of the platform (`SUPPORT_OPERATORS`), never by a role nor a screen (spec
# 031, FR-1): ask an organization for a support access. Alone, it opens no organization.
OperatorPermission = Literal["support:operate"]

# Granted by a base role, inside one knowledge base only (obtained through a base membership).
KnowledgeBasePermission = Literal[
    "kb:read",  # the base, its members, documents and statuses; search; RAG; passages; originals
    "kb:write",  # upload and delete documents
    "kb:manage",  # manage the members, rename, change the level, delete the base
]

# What a person may do with one configured agent (spec 009, plan « Actions sur un agent »): derived
# by `agent_actions`, never granted by a role.
AgentAction = Literal[
    "agent:run",  # question it, with one's own rights on its bases
    "agent:manage",  # read its instructions, change it, share it
    "agent:delete",
    "agent:assign_owner",
]

# What a person may do with one workflow (spec 020, plan « Droits »): derived by
# `workflow_actions`, never granted by a role.
WorkflowAction = Literal[
    "workflow:launch",  # with one's own rights on its bases, and one's own budget
    "workflow:manage",  # read its steps and texts, change it, share it
    "workflow:delete",
    "workflow:assign_owner",
]

Permission = Literal[
    UserPermission,
    OrganizationPermission,
    OperatorPermission,
    KnowledgeBasePermission,
    AgentAction,
    WorkflowAction,
]

USER_PERMISSIONS: Final[frozenset[UserPermission]] = frozenset(get_args(UserPermission))
ORGANIZATION_PERMISSIONS: Final[frozenset[OrganizationPermission]] = frozenset(
    get_args(OrganizationPermission)
)
OPERATOR_PERMISSIONS: Final[frozenset[OperatorPermission]] = frozenset(get_args(OperatorPermission))
KNOWLEDGE_BASE_PERMISSIONS: Final[frozenset[KnowledgeBasePermission]] = frozenset(
    get_args(KnowledgeBasePermission)
)
AGENT_ACTIONS: Final[frozenset[AgentAction]] = frozenset(get_args(AgentAction))
WORKFLOW_ACTIONS: Final[frozenset[WorkflowAction]] = frozenset(get_args(WorkflowAction))
ALL_PERMISSIONS: Final[frozenset[Permission]] = (
    USER_PERMISSIONS
    | ORGANIZATION_PERMISSIONS
    | OPERATOR_PERMISSIONS
    | KNOWLEDGE_BASE_PERMISSIONS
    | AGENT_ACTIONS
    | WORKFLOW_ACTIONS
)

# Role -> permissions (plan, « Rôles → permissions »). Read at each call by `permissions_for`:
# changing a role here changes every action that depends on it (AC-28).
ROLE_PERMISSIONS: dict[Role, frozenset[OrganizationPermission]] = {
    Role.OWNER: frozenset(
        {
            "organization:read",
            "organization:leave",
            "conversations:manage_own",
            "attachments:add",
            "organization:rename",
            "organization:delete",
            "agents:use",
            "members:read",
            "members:manage",
            "admins:manage",
            "owners:manage",
            "audit:read",
            "models:read",
            "models:manage",
            "knowledge_bases:use",
            "knowledge_bases:administer",
            "drive:connect",
            "configured_agents:use",
            "configured_agents:create",
            "configured_agents:administer",
            "spending:read_own",
            "spending:manage",
            "workflows:use",
            "workflows:administer",
            "results:download",
            "results:export",
            "mail:connect",
            "calendar:connect",
            "mail:send",
            "results:manage_export",
            "mail:manage",
            "calendar:manage",
            "mail:manage_sending",
            "tool_servers:manage",
            "data_sources:manage",
            "copilot:use",
            "copilot:act",
            "copilot:manage",
            "web:use",
            "web:manage",
            "support:read",
            "support:manage",
        }
    ),
    Role.ADMIN: frozenset(
        {
            "organization:read",
            "organization:leave",
            "conversations:manage_own",
            "attachments:add",
            "agents:use",
            "members:read",
            "members:manage",
            "audit:read",
            "models:read",
            "models:manage",
            "knowledge_bases:use",
            "knowledge_bases:administer",
            "drive:connect",
            "configured_agents:use",
            "configured_agents:create",
            "configured_agents:administer",
            "spending:read_own",
            "spending:manage",
            "workflows:use",
            "workflows:administer",
            "results:download",
            "results:export",
            "mail:connect",
            "calendar:connect",
            "mail:send",
            "results:manage_export",
            "mail:manage",
            "calendar:manage",
            "mail:manage_sending",
            "tool_servers:manage",
            "data_sources:manage",
            "copilot:use",
            "copilot:act",
            "copilot:manage",
            "web:use",
            "web:manage",
            "support:read",
        }
    ),
    Role.MEMBER: frozenset(
        {
            "organization:read",
            "organization:leave",
            "conversations:manage_own",
            "attachments:add",
            "agents:use",
            "knowledge_bases:use",
            "drive:connect",
            "configured_agents:use",
            "configured_agents:create",
            "spending:read_own",
            "workflows:use",
            "results:download",
            "results:export",
            "mail:connect",
            "calendar:connect",
            "mail:send",
            "copilot:use",
            "copilot:act",
            "web:use",
        }
    ),
    Role.GUEST: frozenset(
        {
            "organization:read",
            "organization:leave",
            "configured_agents:use",
            "spending:read_own",
            "conversations:manage_own",
        }
    ),
}

# "To invite, remove, revoke or change the role of a holder of role X, you need..."
ROLE_MANAGEMENT_PERMISSION: dict[Role, OrganizationPermission] = {
    Role.GUEST: "members:manage",
    Role.MEMBER: "members:manage",
    Role.ADMIN: "admins:manage",
    Role.OWNER: "owners:manage",
}


# Which monthly spending limit of the organization follows a role (spec 013, FR-1), without a
# particular limit of the person.
RoleSpendingLimit = Literal["member", "guest"]
ROLE_SPENDING_LIMIT: Final[dict[Role, RoleSpendingLimit]] = {
    Role.OWNER: "member",
    Role.ADMIN: "member",
    Role.MEMBER: "member",
    Role.GUEST: "guest",
}


class KnowledgeBaseRole(StrEnum):
    """Role of a member of a knowledge base (spec 004, FR-5)."""

    OWNER = "owner"
    EDITOR = "editor"
    READER = "reader"


# Base role -> permissions in that base (plan « Permissions de base (FR-5) »), read at each call
# by `kb_permissions_for`.
KB_ROLE_PERMISSIONS: dict[KnowledgeBaseRole, frozenset[KnowledgeBasePermission]] = {
    KnowledgeBaseRole.OWNER: frozenset({"kb:read", "kb:write", "kb:manage"}),
    KnowledgeBaseRole.EDITOR: frozenset({"kb:read", "kb:write"}),
    KnowledgeBaseRole.READER: frozenset({"kb:read"}),
}

# The base role that `knowledge_bases:administer` alone may give (FR-11: designate an Owner).
KB_DESIGNATED_ROLE: Final = KnowledgeBaseRole.OWNER

# FR-2: whoever creates a base becomes its sole base Owner.
KB_CREATOR_ROLE: Final = KnowledgeBaseRole.OWNER

KbMemberAction = Literal["add", "change_role", "remove"]

# Route names (FastAPI operation names) exempted from authentication: the ONLY exemption list.
PUBLIC_ROUTES: Final[frozenset[str]] = frozenset(
    {"health", "auth_login", "auth_callback", "copilot_claim"}
)

PERMISSION_ATTRIBUTE: Final = "__forge_permission__"


def permissions_for(role: Role) -> frozenset[OrganizationPermission]:
    """Permissions of `role`, looked up in `ROLE_PERMISSIONS` at each call."""
    return ROLE_PERMISSIONS[Role(role)]


def spending_limit_for(role: Role) -> RoleSpendingLimit:
    """The spending limit of the organization that a holder of `role` follows."""
    return ROLE_SPENDING_LIMIT[Role(role)]


def kb_permissions_for(role: KnowledgeBaseRole) -> frozenset[KnowledgeBasePermission]:
    """Permissions of a base `role`, looked up in `KB_ROLE_PERMISSIONS` at each call."""
    return KB_ROLE_PERMISSIONS[KnowledgeBaseRole(role)]


def assignable_kb_roles(org_perms: Set[str]) -> frozenset[KnowledgeBaseRole]:
    """The base roles that a member of the organization holding `org_perms` may be given (spec 009,
    FR-15; spec 004, FR-6): any with `knowledge_bases:use`, `reader` alone with only
    `configured_agents:use` (a Guest, who reads a base through an agent and its citations), none
    otherwise."""
    if "knowledge_bases:use" in org_perms:
        return frozenset(KnowledgeBaseRole)
    if "configured_agents:use" in org_perms:
        return frozenset({KnowledgeBaseRole.READER})
    return frozenset()


def can_manage_kb_member(
    org_perms: Set[str],
    kb_perms: Set[str],
    action: KbMemberAction,
    *,
    role: KnowledgeBaseRole | None = None,
    is_self: bool = False,
) -> bool:
    """Whether an actor may manage a member of a base (plan « Permissions de base »).

    `org_perms`: the actor's permissions in the organization; `kb_perms`: in the base (empty when
    not a member); `role`: the base role given (`add`, `change_role`); `is_self`: the target is the
    actor. `kb:manage` allows every action. `knowledge_bases:administer` alone allows adding with
    the role `owner` (designate, FR-11) or adding oneself with any role (FR-12), and changing a
    role to `owner` only; removing someone needs `kb:manage` (AC-18). Permissions only, never a
    role of the actor."""
    if action != "remove" and role is None:
        raise ValueError(f"the action {action!r} needs the base role it gives")
    if "kb:manage" in kb_perms:
        return True
    if "knowledge_bases:administer" not in org_perms:
        return False
    designates = role is not None and KnowledgeBaseRole(role) == KB_DESIGNATED_ROLE
    if action == "add":
        return designates or is_self
    if action == "change_role":
        return designates
    return False


def agent_actions(
    org_perms: Set[str],
    *,
    is_owner: bool,
    shared_by_name: bool,
    shared_with_organization: bool,
) -> frozenset[AgentAction]:
    """What a person may do with a configured agent of the active organization (spec 009, FR-5,
    FR-6, FR-16; ADR-0012, decision 2): empty when it must look missing.

    `org_perms`: the person's permissions in the organization; `is_owner`: they own the agent;
    `shared_by_name`: it is shared with them by name. An agent shared with the whole organization
    needs `agents:use`, so a Guest never gets one without being named.
    `configured_agents:administer` manages without reading: neither `agent:run` nor
    `agent:manage`. Permissions only."""
    administers = "configured_agents:administer" in org_perms
    actions: set[AgentAction] = set()
    if (
        is_owner
        or (shared_by_name and "configured_agents:use" in org_perms)
        or (shared_with_organization and "agents:use" in org_perms)
    ):
        actions.add("agent:run")
    if is_owner and "configured_agents:create" in org_perms:
        actions.add("agent:manage")
    if is_owner or administers:
        actions.add("agent:delete")
    if administers:
        actions.add("agent:assign_owner")
    return frozenset(actions)


def workflow_actions(
    org_perms: Set[str],
    *,
    is_owner: bool,
    shared_by_name: bool,
    shared_with_organization: bool,
) -> frozenset[WorkflowAction]:
    """What a person may do with a workflow of the active organization (spec 020, FR-1, FR-4,
    FR-14): empty when it must look missing.

    Same parameters as `agent_actions`. Without `workflows:use`, being its owner, named, or in an
    organization it is shared with gives nothing: a Guest never has a workflow (FR-2).
    `workflows:administer` manages without reading: neither `workflow:launch` nor
    `workflow:manage`. Permissions only."""
    actions: set[WorkflowAction] = set()
    if "workflows:use" in org_perms:
        if is_owner or shared_by_name or shared_with_organization:
            actions.add("workflow:launch")
        if is_owner:
            actions |= {"workflow:manage", "workflow:delete"}
    if "workflows:administer" in org_perms:
        actions |= {"workflow:delete", "workflow:assign_owner"}
    return frozenset(actions)


def can_manage_role(perms: Set[str], role: Role) -> bool:
    """Whether `perms` allow inviting, removing or revoking a holder of `role`."""
    return ROLE_MANAGEMENT_PERMISSION[Role(role)] in perms


def can_change_role(perms: Set[str], from_role: Role, to_role: Role) -> bool:
    """FR-27, FR-30: manage the current role of the target AND the role it is given.

    Self-elevation falls out of it: an Admin lacks `owners:manage`, a Member lacks
    `members:manage`.
    """
    return can_manage_role(perms, from_role) and can_manage_role(perms, to_role)


def declare_permission[D: Callable[..., Any]](dependency: D, permission: Permission) -> D:
    """Mark a FastAPI dependency as checking `permission` (read by the route-protection test)."""
    if permission not in ALL_PERMISSIONS:
        raise ValueError(f"unknown permission {permission!r}")
    setattr(dependency, PERMISSION_ATTRIBUTE, permission)
    return dependency


def declared_permission(dependency: object) -> Permission | None:
    """The permission declared on `dependency` by `declare_permission`, if any."""
    permission: Permission | None = getattr(dependency, PERMISSION_ATTRIBUTE, None)
    return permission


def require_authenticated(permission: UserPermission) -> Any:
    """Route dependency: a valid session (401 otherwise) holding `permission`, a permission of
    every signed-in user (`USER_PERMISSIONS`, read at each call). Returns the `SessionPrincipal`.

    Usage: `principal: Annotated[Principal, require_authenticated("session:read")]`."""
    if permission not in USER_PERMISSIONS:
        raise ValueError(f"{permission!r} is not a permission of every signed-in user")

    async def check(principal: CurrentSessionDep) -> SessionPrincipal:
        if permission not in USER_PERMISSIONS:
            raise ApiError(403, "permission_denied", "Permission denied.")
        return principal

    check.__name__ = f"require_authenticated_{permission.replace(':', '_')}"
    return Depends(declare_permission(check, permission))


# --- the operators of the platform (spec 031) ---


def is_operator(request: Request, principal: Principal) -> bool:
    """Whether the account is designated, read from the setting at each request (FR-8)."""
    settings: Settings = request.app.state.settings
    return principal.email_normalized in settings.support_operators


def require_operator() -> Any:
    """Route dependency: a valid session (401) of a designated operator. Anybody else gets the
    very answer of a route that does not exist (FR-2). It opens no organization: what an operator
    reads was accepted by an Owner, which Postgres checks (ADR-0028)."""

    async def check(request: Request, principal: CurrentSessionDep) -> SessionPrincipal:
        if not is_operator(request, principal):
            raise HTTPException(404)
        return principal

    check.__name__ = "require_operator"
    return Depends(declare_permission(check, "support:operate"))


# --- a permission in at least one organization (spec 006) ---

# The permissions `require_somewhere` accepts, and the platform security event of a refusal.
SOMEWHERE_DENIAL_EVENTS: Final[dict[OrganizationPermission, SecurityEventName]] = {
    "drive:connect": "drive_connect_denied",
    "mail:connect": "mail_connect_denied",
    "calendar:connect": "calendar_connect_denied",
    "mail:send": "mail_send_connect_denied",
    "copilot:use": "copilot_link_denied",
}


async def holds_somewhere(db: RequestDb, permission: OrganizationPermission) -> bool:
    """Whether the current user holds `permission` in at least one of their organizations: their
    memberships are read through `app_my_memberships()` (their own, nothing else), the
    permissions of each role through `permissions_for` (read at each call)."""
    # `app.services.organizations` imports this module: imported here, once this one is loaded.
    from app.services import organizations

    memberships = await organizations.list_mine(db)
    # An organization about to be deleted gives no right any more (spec 030, FR-4).
    return any(
        permission in permissions_for(m.role) for m in memberships if m.deletion_due_at is None
    )


def require_somewhere(permission: OrganizationPermission) -> Any:
    """Route dependency for a personal action that an organization permission allows (spec 006,
    plan P15, precision 9): a valid session (401) and, on an unsafe method, the CSRF token (403),
    then `permission` among the permissions of the user's role in AT LEAST ONE of their
    organizations, whatever the active one (`X-Organization-Id` is not read), checked at each
    request (`holds_somewhere`).

    Refused: 403 `permission_denied`, logged on the platform log (`SOMEWHERE_DENIAL_EVENTS`): the
    action belongs to no organization. Returns the `Principal`.

    Usage: `principal: Annotated[Principal, require_somewhere("drive:connect")]`."""
    if permission not in SOMEWHERE_DENIAL_EVENTS:
        raise ValueError(f"{permission!r} is not a permission that require_somewhere checks")
    denial_event = SOMEWHERE_DENIAL_EVENTS[permission]

    async def check(principal: CurrentSessionDep, db: RequestDbDep) -> SessionPrincipal:
        if not await holds_somewhere(db, permission):
            security_event(denial_event, user_id=principal.user_id)
            raise permission_denied()
        return principal

    check.__name__ = f"require_somewhere_{permission.replace(':', '_')}"
    return Depends(declare_permission(check, permission))


# --- organization context ---

ORGANIZATION_HEADER: Final = "X-Organization-Id"

# FR-13: whoever creates an organization becomes its Owner.
CREATOR_ROLE: Final = Role.OWNER


def organization_required() -> ApiError:
    return ApiError(400, "organization_required", "A valid X-Organization-Id header is required.")


def organization_not_found() -> ApiError:
    """Same answer for an organization that does not exist and for one the user is not a member
    of (FR-15, FR-37)."""
    return ApiError(404, "organization_not_found", "Organization not found.")


class OrganizationSuspended(ApiError):
    """Spec 030 (FR-4, FR-5): its deletion is asked. Told to its members only, with the date. Work
    that has begun raises it too, where it asks whether it is still at work
    (`organizations.require_open`)."""

    def __init__(self, due_at: datetime) -> None:
        super().__init__(
            409,
            "organization_suspended",
            "This organization is about to be deleted.",
            deletion_due_at=due_at,
        )


def permission_denied() -> ApiError:
    return ApiError(403, "permission_denied", "Permission denied.")


@dataclass(frozen=True)
class OrgContext:
    """The active organization of a request, as proven by the user's membership."""

    principal: Principal
    organization_id: UUID
    organization_name: str
    role: Role
    permissions: frozenset[OrganizationPermission]
    # Spec 022 (FR-14): may the results of this organization be sent to Google, as read with the
    # membership. Shown to the interface only: the sending reads it again, in its transaction.
    result_export_enabled: bool = True
    mail_access: MailAccessMode = "off"
    calendar_access: CalendarAccessMode = "off"  # spec 029 (FR-14)
    mail_sending: MailSendingMode = "off"  # spec 041 (FR-18)
    copilot_access: CopilotAccess = "off"  # spec 042 (FR-20)
    result_files_enabled: bool = True  # spec 036 (FR-15)
    public_data: bool = True  # spec 051 (FR-10)
    # Spec 031: whether the person may learn of the support accesses, on a platform that has
    # operators.
    support_available: bool = False


def _organization_id(request: Request) -> UUID:
    raw = request.headers.get(ORGANIZATION_HEADER)
    try:
        return UUID(raw or "")
    except ValueError:
        raise organization_required() from None


async def _membership(db: RequestDb, organization_id: UUID, user_id: UUID) -> Any:
    """Organization name, role and settings of the user in the organization, or
    None. Filtered explicitly on the organization and the user, with RLS underneath (constitution
    X)."""
    m, o = tables.memberships, tables.organizations
    statement = (
        select(
            o.c.name,
            m.c.role,
            o.c.result_export_enabled,
            o.c.mail_access,
            o.c.calendar_access,
            o.c.mail_sending,
            o.c.copilot_access,
            o.c.result_files_enabled,
            o.c.public_data,
            o.c.deletion_due_at,
        )
        .join(o, o.c.id == m.c.organization_id)
        .where(m.c.organization_id == organization_id)
        .where(m.c.user_id == user_id)
    )
    return (await db.connection.execute(statement)).one_or_none()


async def permissions_now(
    db: RequestDb, organization_id: UUID, user_id: UUID
) -> frozenset[OrganizationPermission]:
    """The permissions of the user in the organization, read again after a long wait (spec 012):
    none once they left it, nor once its deletion is asked (spec 030)."""
    membership = await _membership(db, organization_id, user_id)
    if membership is None or membership.deletion_due_at is not None:
        return frozenset()
    return permissions_for(Role(membership.role))


async def _organization_context(
    request: Request,
    principal: Principal,
    db: RequestDb,
    permission: OrganizationPermission,
    *,
    while_suspended: bool = False,
) -> OrgContext:
    """What `require` and `require_copilot` both check once the person is known. An organization
    whose deletion is asked refuses everything here, before the permission (spec 030, FR-4); once
    its date is reached it does not exist, even if the erasure has not begun (FR-10)."""
    clock: Clock = request.app.state.clock
    organization_id = _organization_id(request)
    await db.set_organization(organization_id)
    membership = await _membership(db, organization_id, principal.user_id)
    due_at = None if membership is None else membership.deletion_due_at
    if membership is None or (due_at is not None and due_at <= clock.now()):
        security_event(
            "organization_access_denied",
            user_id=principal.user_id,
            organization_id=organization_id,
        )
        raise organization_not_found()
    if due_at is not None and not while_suspended:
        raise OrganizationSuspended(due_at)
    operators = bool(request.app.state.settings.support_operators)
    context = _context_of(principal, organization_id, membership, operators)
    if permission not in context.permissions:
        await db.record_denial(
            permission_denied(),
            action="permission.denied",
            now=clock.now(),
            target_type="organization",
            target_id=str(organization_id),
            details={"permission": permission},
        )
    return context


def _context_of(
    principal: Principal, organization_id: UUID, membership: Any, operators: bool
) -> OrgContext:
    role = Role(membership.role)
    permissions = permissions_for(role)
    return OrgContext(
        principal,
        organization_id,
        membership.name,
        role,
        permissions,
        membership.result_export_enabled,
        membership.mail_access,
        membership.calendar_access,
        membership.mail_sending,
        membership.copilot_access,
        membership.result_files_enabled,
        membership.public_data,
        "support:read" in permissions and operators,
    )


async def context_without_request(
    db: RequestDb, principal: Principal, organization_id: UUID
) -> OrgContext | None:
    """The context of a person for what starts without them (spec 063): their role and the settings
    of now, read under their own RLS. None once they left the organization, or once its deletion is
    asked. Never for an answer to somebody: nothing proves here that they are there."""
    membership = await _membership(db, organization_id, principal.user_id)
    if membership is None or membership.deletion_due_at is not None:
        return None
    return _context_of(principal, organization_id, membership, operators=False)


def _known(permission: OrganizationPermission) -> None:
    if permission not in ORGANIZATION_PERMISSIONS:
        raise ValueError(f"{permission!r} is not an organization permission")


def require(permission: OrganizationPermission, *, while_suspended: bool = False) -> Any:
    """Route dependency for an action in the active organization.

    Valid session (401) -> CSRF on unsafe methods (403) -> `X-Organization-Id` (400) -> membership
    of the current user in that organization, read at each request (otherwise 404
    `organization_not_found`, logged on the platform log only, R2) -> `permission` among the
    role's permissions (`permissions_for`, read at each call), otherwise `permission.denied` in the
    organization's audit log and 403. Returns the `OrgContext`; the database context stays on the
    organization for the rest of the request.

    `while_suspended`: the route also answers in an organization whose deletion is asked (spec
    030): leaving it and cancelling the deletion only, `tests/api/test_suspended_routes.py`.

    Usage: `ctx: Annotated[OrgContext, require("members:read")]`."""
    _known(permission)

    async def check(request: Request, principal: CurrentSessionDep, db: RequestDbDep) -> OrgContext:
        return await _organization_context(
            request, principal, db, permission, while_suspended=while_suspended
        )

    check.__name__ = f"require_{permission.replace(':', '_')}"
    return Depends(declare_permission(check, permission))


# --- the browser copilot (spec 042, ADR-0027) ---

COPILOT_ATTRIBUTE: Final = "__forge_copilot__"


def opened_by_a_link(dependency: object) -> bool:
    """Whether `dependency` accepts the link of a browser (read by the test of the routes)."""
    return bool(getattr(dependency, COPILOT_ATTRIBUTE, False))


def require_copilot(permission: OrganizationPermission) -> Any:
    """`require`, for the routes of the browser copilot: the person comes from the link of their
    browser, never from a session. The ONLY dependency, with `require_linked`, that reads it: a
    link opens nothing else. The rights are the same, read at each request (FR-19)."""
    _known(permission)

    async def check(request: Request, link: CurrentLinkDep, db: RequestDbDep) -> OrgContext:
        ctx = await _organization_context(request, link.principal, db, permission)
        if permission == "copilot:act" and not link.may_act:
            raise ApiError(403, "copilot_link_cannot_act", "This browser was not linked to act.")
        return ctx

    check.__name__ = f"require_copilot_{permission.replace(':', '_')}"
    setattr(check, COPILOT_ATTRIBUTE, True)
    return Depends(declare_permission(check, permission))


def require_linked() -> Any:
    """A linked browser, whatever the organization: see where it may be used, cut itself."""

    async def check(link: CurrentLinkDep) -> LinkedBrowser:
        return link

    check.__name__ = "require_linked"
    setattr(check, COPILOT_ATTRIBUTE, True)
    return Depends(declare_permission(check, "copilot:manage_own"))


# --- knowledge bases (spec 004) ---

KB_ADMINISTER_ATTRIBUTE: Final = "__forge_kb_administer__"

# How a request got into a base: through its base role, or through `knowledge_bases:administer`
# on a route that allows it (manage without reading, FR-11).
KbAccess = Literal["member", "administer"]
KbDecision = Literal[KbAccess, "permission_denied", "not_a_member", "not_found"]


@dataclass(frozen=True)
class KbContext:
    """The knowledge base of a request (path `{kb_id}`), as `require_kb` let the user in."""

    org: OrgContext
    knowledge_base_id: UUID
    name: str
    level: str
    role: KnowledgeBaseRole | None  # None: not a member (`access == "administer"`)
    permissions: frozenset[KnowledgeBasePermission]  # given by `role` in this base
    access: KbAccess


def knowledge_base_not_found() -> ApiError:
    """Same answer for a base that does not exist, of another organization, or that a Member of
    the organization is not a member of (FR-4, AC-4, AC-19)."""
    return ApiError(404, "knowledge_base_not_found", "Knowledge base not found.")


def not_a_knowledge_base_member() -> ApiError:
    """An organization Owner or Admin knows the base (FR-10): an explicit refusal (FR-13)."""
    return ApiError(
        403, "not_a_knowledge_base_member", "You are not a member of this knowledge base."
    )


def kb_access(
    org_perms: Set[str],
    role: KnowledgeBaseRole | None,
    permission: KnowledgeBasePermission,
    *,
    administer: bool,
) -> KbDecision:
    """Steps 3 to 5 of the gate (plan « Autorisation »), for a base that exists in the active
    organization. `role`: the user's base role, None if not a member; `administer`: the route
    lets `knowledge_bases:administer` in (FR-11, FR-55: even for a member whose base role lacks
    `permission`). Permissions only."""
    administers = administer and "knowledge_bases:administer" in org_perms
    if role is not None:
        if permission in kb_permissions_for(role):
            return "member"
        return "administer" if administers else "permission_denied"
    if administers:
        return "administer"
    if "knowledge_bases:administer" in org_perms:
        return "not_a_member"
    return "not_found"


def declared_kb_administer(dependency: object) -> bool:
    """Whether `dependency` is a `require_kb(..., administer=True)` gate."""
    return bool(getattr(dependency, KB_ADMINISTER_ATTRIBUTE, False))


def require_kb(permission: KnowledgeBasePermission, *, administer: bool = False) -> Any:
    """Route dependency for an action on the base of the path (`{kb_id}`), the single gate of the
    routes of a base (plan « Autorisation »):

    1. session, CSRF, active organization and `knowledge_bases:use` (`require`: 403
       `permission_denied`, audited);
    2. the base, filtered on the organization AND by RLS: absent -> 404 `knowledge_base_not_found`
       (platform log `knowledge_base_access_denied`, as for step 4: indistinguishable);
    3. the user's base role, read at each request (FR-8): it gives `permission` -> access;
    4. `administer=True` and `knowledge_bases:administer` -> access « administer » (manage without
       reading); not a member with `knowledge_bases:administer` -> 403
       `not_a_knowledge_base_member`, audited `knowledge_base.access_denied` (FR-13); not a member
       otherwise -> the 404 of step 2, on the platform log only (R19);
    5. a member without `permission` -> 403 `permission_denied`, audited with the base (AC-7).

    Returns the `KbContext`. Usage: `ctx: Annotated[KbContext, require_kb("kb:read")]`."""
    if permission not in KNOWLEDGE_BASE_PERMISSIONS:
        raise ValueError(f"{permission!r} is not a knowledge base permission")
    # `app.services.knowledge_bases` imports this module: imported here, once this one is loaded.
    from app.services import knowledge_bases

    organization_gate = require("knowledge_bases:use")

    async def check(
        request: Request,
        kb_id: UUID,
        ctx: Annotated[OrgContext, organization_gate],
        db: RequestDbDep,
    ) -> KbContext:
        clock: Clock = request.app.state.clock
        return await knowledge_bases.authorize(
            db, ctx, kb_id, permission, administer=administer, now=clock.now()
        )

    check.__name__ = f"require_kb_{permission.replace(':', '_')}" + (
        "_or_administer" if administer else ""
    )
    setattr(check, KB_ADMINISTER_ATTRIBUTE, administer)
    return Depends(declare_permission(check, permission))


# --- configured agents (spec 009) ---


@dataclass(frozen=True)
class AgentContext:
    """The configured agent of a request (path `{agent_id}`), as `require_agent` let the user in."""

    org: OrgContext
    agent_id: UUID
    is_owner: bool
    actions: frozenset[AgentAction]


def agent_not_found() -> ApiError:
    """Same answer for an agent that does not exist, of another organization, or not shared with
    the user (FR-9, AC-6)."""
    return ApiError(404, "agent_not_found", "Agent not found.")


def require_agent(action: AgentAction) -> Any:
    """Route dependency for an action on the agent of the path (`{agent_id}`), the single gate of
    the routes of a configured agent (plan « Permissions »):

    1. session, CSRF, active organization and `configured_agents:use` (`require`: 403
       `permission_denied`, audited). An owner or a person named in a share who lost that
       permission stops here, whatever `agent_actions` would say;
    2. the agent, filtered on the organization AND by RLS, with the user's share;
    3. `action` among the user's actions on it (`agent_actions`) -> access;
    4. otherwise, a user who may run it -> 403 `permission_denied`, audited with the agent;
    5. otherwise, or without such an agent -> 404 `agent_not_found`, on the platform log only
       (`configured_agent_access_denied`): an administrator the agent is not shared with included.

    Returns the `AgentContext`. Usage:
    `ctx: Annotated[AgentContext, require_agent("agent:manage")]`."""
    if action not in AGENT_ACTIONS:
        raise ValueError(f"{action!r} is not an action on a configured agent")
    # `app.services.configured_agents` imports this module: imported here, once this one is loaded.
    from app.services import configured_agents

    organization_gate = require("configured_agents:use")

    async def check(
        request: Request,
        agent_id: UUID,
        ctx: Annotated[OrgContext, organization_gate],
        db: RequestDbDep,
    ) -> AgentContext:
        clock: Clock = request.app.state.clock
        return await configured_agents.authorize(db, ctx, agent_id, action, now=clock.now())

    check.__name__ = f"require_{action.replace(':', '_')}"
    return Depends(declare_permission(check, action))


# --- workflows (spec 020) ---


@dataclass(frozen=True)
class WorkflowContext:
    """The workflow of a request (path `{workflow_id}`), as `require_workflow` let the user in."""

    org: OrgContext
    workflow_id: UUID
    is_owner: bool
    actions: frozenset[WorkflowAction]


def require_workflow(action: WorkflowAction) -> Any:
    """Route dependency for an action on the workflow of the path (`{workflow_id}`), the single gate
    of the routes of a workflow (plan of spec 020, « Droits »), as `require_agent`:

    1. session, CSRF, active organization and `workflows:use` (`require`: 403 `permission_denied`,
       audited). A Guest stops here, before anything is read;
    2. the workflow, filtered on the organization AND by RLS, with the user's share;
    3. `action` among the user's actions on it (`workflow_actions`) -> access;
    4. otherwise, a user who may launch it -> 403 `permission_denied`, audited with the workflow;
    5. otherwise, or without such a workflow -> 404 `not_found`, on the platform log only
       (`workflow_access_denied`): an administrator it is not shared with included.

    Returns the `WorkflowContext`. Usage:
    `ctx: Annotated[WorkflowContext, require_workflow("workflow:manage")]`."""
    if action not in WORKFLOW_ACTIONS:
        raise ValueError(f"{action!r} is not an action on a workflow")
    # `app.services.workflows` imports this module: imported here, once this one is loaded.
    from app.services import workflows

    organization_gate = require("workflows:use")

    async def check(
        request: Request,
        workflow_id: UUID,
        ctx: Annotated[OrgContext, organization_gate],
        db: RequestDbDep,
    ) -> WorkflowContext:
        clock: Clock = request.app.state.clock
        return await workflows.authorize(db, ctx, workflow_id, action, now=clock.now())

    check.__name__ = f"require_{action.replace(':', '_')}"
    return Depends(declare_permission(check, action))


def missing_role_permission(perms: Set[str], *roles: Role) -> OrganizationPermission | None:
    """The first permission `perms` lack to manage holders of `roles` (None: all manageable)."""
    for role in roles:
        needed = ROLE_MANAGEMENT_PERMISSION[Role(role)]
        if needed not in perms:
            return needed
    return None
