"""Pure authorization model (`app/core/authz.py`): permissions, roles, role-management rules.

The expected tables below are copied from the plan (« Autorisation »), not computed from
`authz.py`: a change of the model must show up here.
"""

from typing import TYPE_CHECKING, get_args

import pytest

from app.core import authz
from app.core.authz import Role
from app.db import tables
from app.schemas import common

if TYPE_CHECKING:
    from tests.factories import World

ORG_PERMISSIONS = {
    "organization:read",
    "organization:leave",
    "organization:rename",
    "agents:use",
    "members:read",
    "members:manage",
    "admins:manage",
    "owners:manage",
    "audit:read",
    # spec 003 (plan, « Autorisation »)
    "models:read",
    "models:manage",
    # spec 004 (plan, « Permissions d'organisation (FR-65) »)
    "knowledge_bases:use",
    "knowledge_bases:administer",
    # spec 006 (plan P15, FR-1, FR-55)
    "drive:connect",
    # spec 009 (plan, « Permissions d'organisation »)
    "configured_agents:use",
    "configured_agents:create",
    "configured_agents:administer",
    # spec 013 (plan, « Contrat API »)
    "spending:read_own",
    "spending:manage",
    # spec 018 (plan P7)
    "workflows:use",
    # spec 020 (plan, « Droits »)
    "workflows:administer",
    # spec 022 (plan, « Applicabilité vérifiée »)
    "results:export",
    "results:download",  # spec 036: Owner, Admin and Member, never Guest
    "results:manage_export",
    "mail:connect",
    "calendar:connect",
    "mail:send",
    "mail:manage",
    "calendar:manage",
    "mail:manage_sending",
    "data_sources:manage",  # spec 052: Owner and Admin
    "tool_servers:manage",
    "conversations:manage_own",
    "attachments:add",  # spec 017: Owner, Admin and Member, never Guest
    "copilot:use",  # spec 042: Owner, Admin and Member, never Guest
    "copilot:manage",  # spec 042: Owner and Admin
    "copilot:act",  # spec 043: Owner, Admin and Member, never Guest
    "web:use",  # spec 037: Owner, Admin and Member, never Guest
    "web:manage",  # spec 037: Owner and Admin
    "organization:delete",  # spec 030: the Owner alone
    "support:read",  # spec 031: Owner and Admin
    "support:manage",  # spec 031: the Owner alone
}
# Spec 031: given by a setting of the platform, by no role.
OPERATOR_PERMISSIONS = {"support:operate"}
USER_PERMISSIONS = {
    "session:read",
    "session:logout",
    "organization:list",
    "organization:create",
    "invitation:respond",
    # spec 006 (plan P15): see and disconnect one's own Drive connection, whatever one's roles
    "drive:manage_own",
    # spec 042: see and cut the browsers linked to oneself, whatever one's roles
    "copilot:manage_own",
    # spec 056: come back from the publisher of a tool server, whatever one's roles
    "tools:manage_own",
}

# Permissions inside a knowledge base (spec 004, plan « Permissions de base (FR-5) »).
KB_PERMISSIONS = {"kb:read", "kb:write", "kb:manage"}

# Actions on a configured agent (spec 009, plan « Actions sur un agent »).
AGENT_ACTIONS = {"agent:run", "agent:manage", "agent:delete", "agent:assign_owner"}

# Actions on a workflow (spec 020, plan « Droits »).
WORKFLOW_ACTIONS = {
    "workflow:launch",
    "workflow:manage",
    "workflow:delete",
    "workflow:assign_owner",
}

# Plan, « Rôles → permissions » (spec 001), extended by the plan of spec 003 (« Autorisation »):
# `models:read` and `models:manage` for Owner and Admin only; `agents:use` unchanged. Spec 004
# (FR-65): `knowledge_bases:use` for Owner, Admin and Member; `knowledge_bases:administer` for
# Owner and Admin. Spec 006 (P15, FR-55): `drive:connect` for Owner, Admin and Member. Spec 009:
# `configured_agents:use` for everyone, the only thing a Guest may use; `:create` for Owner, Admin
# and Member; `:administer` for Owner and Admin. Spec 013 (FR-2, FR-17): everyone sees their own
# spending; Owner and Admin see the organization's and change its limits. Spec 018 (FR-1):
# `workflows:use` for Owner, Admin and Member, never for a Guest. Spec 020 (FR-14):
# `workflows:administer` for Owner and Admin. Spec 022 (FR-14, FR-15): `results:export` for Owner,
# Admin and Member, never for a Guest; `results:manage_export` for Owner and Admin.
EXPECTED_ROLE_PERMISSIONS = {
    "guest": {
        "organization:read",
        "organization:leave",
        "conversations:manage_own",
        "configured_agents:use",
        "spending:read_own",
    },
    "member": {
        "organization:read",
        "organization:leave",
        "conversations:manage_own",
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
        "attachments:add",
        "copilot:use",
        "copilot:act",
        "web:use",
    },
    "admin": {
        "organization:read",
        "organization:leave",
        "conversations:manage_own",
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
        "results:manage_export",
        "mail:connect",
        "calendar:connect",
        "mail:send",
        "mail:manage",
        "calendar:manage",
        "mail:manage_sending",
        "tool_servers:manage",
        "data_sources:manage",
        "attachments:add",
        "copilot:use",
        "copilot:act",
        "web:use",
        "copilot:manage",
        "web:manage",
        "support:read",
    },
    "owner": ORG_PERMISSIONS,
}

# Spec 004, FR-5 (plan « Permissions de base »), copied, not computed from `authz.py`.
EXPECTED_KB_ROLE_PERMISSIONS = {
    "owner": {"kb:read", "kb:write", "kb:manage"},
    "editor": {"kb:read", "kb:write"},
    "reader": {"kb:read"},
}


@pytest.mark.parametrize(
    ("actor", "from_role", "to_role", "allowed"),
    [
        ("admin", "member", "guest", True),
        ("admin", "guest", "member", True),
        ("admin", "member", "admin", False),
        ("admin", "admin", "member", False),
        ("admin", "owner", "member", False),
        ("owner", "member", "admin", True),
        ("owner", "admin", "owner", True),
        ("owner", "owner", "member", True),
        ("member", "guest", "member", False),
        ("member", "member", "owner", False),
        ("guest", "guest", "member", False),
    ],
    ids=lambda v: str(v),
)
def test_can_change_role(actor: str, from_role: str, to_role: str, allowed: bool) -> None:
    perms = authz.permissions_for(Role(actor))
    assert authz.can_change_role(perms, Role(from_role), Role(to_role)) is allowed


# Can the actor (row) invite, remove or revoke someone holding the target role (column)?
MANAGE_MATRIX = {
    "owner": {"owner": True, "admin": True, "member": True, "guest": True},
    "admin": {"owner": False, "admin": False, "member": True, "guest": True},
    "member": {"owner": False, "admin": False, "member": False, "guest": False},
    "guest": {"owner": False, "admin": False, "member": False, "guest": False},
}


@pytest.mark.parametrize(
    ("actor", "target", "allowed"),
    [(a, t, ok) for a, row in MANAGE_MATRIX.items() for t, ok in row.items()],
)
def test_can_manage_role(actor: str, target: str, allowed: bool) -> None:
    assert authz.can_manage_role(authz.permissions_for(Role(actor)), Role(target)) is allowed


def test_role_permissions_follow_plan_table() -> None:
    assert {r.value: set(authz.permissions_for(r)) for r in Role} == EXPECTED_ROLE_PERMISSIONS


def test_kb_role_permissions_follow_plan_table() -> None:
    """FR-5 (P15): the permissions of each knowledge base role."""
    assert {r.value: set(authz.kb_permissions_for(r)) for r in authz.KnowledgeBaseRole} == (
        EXPECTED_KB_ROLE_PERMISSIONS
    )
    assert set(authz.KNOWLEDGE_BASE_PERMISSIONS) == KB_PERMISSIONS


def test_no_permission_spans_organizations() -> None:
    """AC-46: the permission set is frozen; nothing grants access to every organization."""
    assert set(authz.ORGANIZATION_PERMISSIONS) == ORG_PERMISSIONS
    assert set(authz.USER_PERMISSIONS) == USER_PERMISSIONS
    assert set(authz.KNOWLEDGE_BASE_PERMISSIONS) == KB_PERMISSIONS
    assert set(authz.AGENT_ACTIONS) == AGENT_ACTIONS
    assert set(authz.WORKFLOW_ACTIONS) == WORKFLOW_ACTIONS
    assert set(authz.OPERATOR_PERMISSIONS) == OPERATOR_PERMISSIONS
    assert set(authz.ALL_PERMISSIONS) == (
        ORG_PERMISSIONS
        | USER_PERMISSIONS
        | OPERATOR_PERMISSIONS
        | KB_PERMISSIONS
        | AGENT_ACTIONS
        | WORKFLOW_ACTIONS
    )
    assert not OPERATOR_PERMISSIONS & (ORG_PERMISSIONS | USER_PERMISSIONS)
    # Organization permissions are only ever obtained through a membership (a role)...
    granted_by_roles = set().union(*authz.ROLE_PERMISSIONS.values())
    assert granted_by_roles == ORG_PERMISSIONS
    # ...base permissions only through a membership of the base (a base role)...
    granted_by_kb_roles = set().union(*authz.KB_ROLE_PERMISSIONS.values())
    assert granted_by_kb_roles == KB_PERMISSIONS
    # ...and what any signed-in user gets reads or writes no organization's data.
    assert not set(authz.USER_PERMISSIONS) & ORG_PERMISSIONS
    assert not KB_PERMISSIONS & (ORG_PERMISSIONS | USER_PERMISSIONS)
    # ...and the actions on an agent or a workflow only through `agent_actions` and
    # `workflow_actions`, never through a role.
    given_otherwise = ORG_PERMISSIONS | USER_PERMISSIONS | KB_PERMISSIONS
    assert not (AGENT_ACTIONS | WORKFLOW_ACTIONS) & given_otherwise
    assert not AGENT_ACTIONS & WORKFLOW_ACTIONS
    for perm in authz.ALL_PERMISSIONS:
        assert not {"*", "all", "any", "platform", "superadmin"} & set(perm.split(":"))


def test_role_management_permissions() -> None:
    assert {r.value: p for r, p in authz.ROLE_MANAGEMENT_PERMISSION.items()} == {
        "guest": "members:manage",
        "member": "members:manage",
        "admin": "admins:manage",
        "owner": "owners:manage",
    }


def test_permissions_for_reads_the_definition_at_each_call(monkeypatch: pytest.MonkeyPatch) -> None:
    """Unit-level AC-28: changing the single definition changes the outcome, nothing else."""
    perms = frozenset({*authz.ROLE_PERMISSIONS[Role.MEMBER], "organization:rename"})
    monkeypatch.setitem(authz.ROLE_PERMISSIONS, Role.MEMBER, perms)
    assert "organization:rename" in authz.permissions_for(Role.MEMBER)


def test_schema_literals_match_authz() -> None:
    """The API contract and the DB CHECK constraint mirror `authz.py` exactly."""
    roles = {r.value for r in Role}
    assert set(get_args(common.Role)) == roles
    assert set(get_args(common.Permission)) == set(authz.ORGANIZATION_PERMISSIONS)
    assert set(tables.ROLE_VALUES) == roles
    assert len(tables.ROLE_VALUES) == len(roles)
    # Spec 004: the base roles, in the CHECK constraint of `knowledge_base_members`.
    kb_roles = {r.value for r in authz.KnowledgeBaseRole}
    assert set(tables.KNOWLEDGE_BASE_ROLE_VALUES) == kb_roles
    assert len(tables.KNOWLEDGE_BASE_ROLE_VALUES) == len(kb_roles)


def test_public_routes_are_health_login_and_claim_only() -> None:
    # Spec 042: the exchange of a code, proven by the code and its secret.
    assert {"health", "auth_login", "auth_callback", "copilot_claim"} == authz.PUBLIC_ROUTES


def test_declare_permission_marks_dependency() -> None:
    async def dependency() -> None:
        return None

    assert authz.declared_permission(dependency) is None
    assert authz.declare_permission(dependency, "members:read") is dependency
    assert authz.declared_permission(dependency) == "members:read"
    assert getattr(dependency, "__forge_permission__") == "members:read"  # noqa: B009


@pytest.mark.parametrize("permission", ["kb:read", "kb:write", "kb:manage"])
def test_declare_permission_accepts_kb_permissions(permission: str) -> None:
    """Spec 004: a route of a base declares its base permission (`require_kb`, T021)."""

    async def dependency() -> None:
        return None

    assert authz.declare_permission(dependency, permission) is dependency  # type: ignore[arg-type]
    assert authz.declared_permission(dependency) == permission


# Plan « Permissions de base », member management (FR-6, FR-8, FR-11, FR-12, AC-18): `kb:manage`
# allows everything; `knowledge_bases:administer` alone allows adding with the role `owner`
# (designate) or adding oneself (any role), and changing a role to `owner` only; removing needs
# `kb:manage`. Actors: (organization role, base role or None).
ACTORS = {
    "kb_owner": ("member", "owner"),
    "kb_editor": ("member", "editor"),
    "kb_reader": ("member", "reader"),
    "org_member_non_member": ("member", None),
    "org_admin_non_member": ("admin", None),
    "org_owner_non_member": ("owner", None),
    "org_admin_reader": ("admin", "reader"),
}
# (action, base role given or None, target is the actor) -> allowed, per actor kind.
FULL = {"kb_owner"}
ADMINISTER = {"org_admin_non_member", "org_owner_non_member", "org_admin_reader"}
KB_MEMBER_CASES = [
    ("add", "reader", False, FULL),
    ("add", "editor", False, FULL),
    ("add", "owner", False, FULL | ADMINISTER),  # designate a base Owner (FR-11)
    ("add", "reader", True, FULL | ADMINISTER),  # add oneself, any role (FR-12)
    ("add", "editor", True, FULL | ADMINISTER),
    ("add", "owner", True, FULL | ADMINISTER),
    ("change_role", "reader", False, FULL),
    ("change_role", "editor", False, FULL),
    ("change_role", "owner", False, FULL | ADMINISTER),  # designate a base Owner (FR-11)
    ("change_role", "editor", True, FULL),  # no self-elevation but to owner (FR-8, FR-12)
    ("change_role", "owner", True, FULL | ADMINISTER),
    ("remove", None, False, FULL),  # AC-18: an admin never removes the others
    ("remove", None, True, FULL),
]


@pytest.mark.parametrize(
    ("actor", "action", "role", "is_self", "allowed"),
    [
        (actor, action, role, is_self, actor in allowed_actors)
        for action, role, is_self, allowed_actors in KB_MEMBER_CASES
        for actor in ACTORS
    ],
    ids=lambda v: str(v),
)
def test_can_manage_kb_member(
    actor: str, action: str, role: str | None, is_self: bool, allowed: bool
) -> None:
    org_role, kb_role = ACTORS[actor]
    org_perms = authz.permissions_for(Role(org_role))
    kb_perms = (
        authz.kb_permissions_for(authz.KnowledgeBaseRole(kb_role)) if kb_role else frozenset()
    )
    target_role = authz.KnowledgeBaseRole(role) if role else None
    assert (
        authz.can_manage_kb_member(
            org_perms,
            kb_perms,
            action,  # type: ignore[arg-type]
            role=target_role,
            is_self=is_self,
        )
        is allowed
    )


# Plan of spec 009, « Actions sur un agent » (FR-5, FR-6, FR-16, AC-4): what each person may do,
# by the way the agent reaches them. Copied, not computed from `authz.py`.
AGENT_PERMISSIONS = {
    "member": {"agents:use", "configured_agents:use", "configured_agents:create"},
    "admin": {
        "agents:use",
        "configured_agents:use",
        "configured_agents:create",
        "configured_agents:administer",
    },
    "guest": {"configured_agents:use"},
    # Permissions taken one by one: none stands for another.
    "without_any": set[str](),
    "without_agents_use": {"configured_agents:use", "configured_agents:create"},
    "without_configured_use": {"agents:use", "configured_agents:create"},
    "without_create": {"agents:use", "configured_agents:use"},
}
NOTHING = set[str]()
RUN = {"agent:run"}
OWNS = {"agent:run", "agent:manage", "agent:delete"}
MANAGES = {"agent:delete", "agent:assign_owner"}
# Actions of someone who does not own the agent: (private, by name, organization, both).
NON_OWNER_ACTIONS = {
    "member": (NOTHING, RUN, RUN, RUN),
    "admin": (MANAGES, MANAGES | RUN, MANAGES | RUN, MANAGES | RUN),
    "guest": (NOTHING, RUN, NOTHING, RUN),
    "without_any": (NOTHING, NOTHING, NOTHING, NOTHING),
    "without_agents_use": (NOTHING, RUN, NOTHING, RUN),
    "without_configured_use": (NOTHING, NOTHING, RUN, RUN),
    "without_create": (NOTHING, RUN, RUN, RUN),
}
# Actions of its owner, the same whatever the shares. Without `configured_agents:create`, no
# reading of the instructions nor any change (a state that `release_person` prevents).
OWNER_ACTIONS = {
    "member": OWNS,
    "admin": OWNS | MANAGES,
    "guest": {"agent:run", "agent:delete"},
    "without_any": {"agent:run", "agent:delete"},
    "without_agents_use": OWNS,
    "without_configured_use": OWNS,
    "without_create": {"agent:run", "agent:delete"},
}
SHARES = ((False, False), (True, False), (False, True), (True, True))  # (by name, organization)


@pytest.mark.parametrize("person", sorted(AGENT_PERMISSIONS))
def test_agent_actions(person: str) -> None:
    """AC-4 (spec 009): every combination of ownership, sharing and permissions. An agent shared
    with the organization needs `agents:use`: a Guest must be named (FR-6). Administering gives
    neither the reading nor the use of an agent (FR-16)."""
    for (by_name, organization), expected in zip(SHARES, NON_OWNER_ACTIONS[person], strict=True):
        for is_owner, actions in ((False, expected), (True, OWNER_ACTIONS[person])):
            assert (
                authz.agent_actions(
                    AGENT_PERMISSIONS[person],
                    is_owner=is_owner,
                    shared_by_name=by_name,
                    shared_with_organization=organization,
                )
                == actions
            ), (is_owner, by_name, organization)
    if person in ("member", "admin", "guest"):  # the permissions above are the role's own
        held = {
            p
            for p in authz.permissions_for(Role(person))
            if p == "agents:use" or p.startswith("configured_agents:")
        }
        assert held == AGENT_PERMISSIONS[person]


# Plan of spec 020, « Droits » (FR-1, FR-4, FR-14, AC-1), copied, not computed from `authz.py`.
LAUNCH = {"workflow:launch"}
OWNS_WORKFLOW = {"workflow:launch", "workflow:manage", "workflow:delete"}
MANAGES_WORKFLOW = {"workflow:delete", "workflow:assign_owner"}
# Someone who does not own the workflow: (private, by name, organization, both); then its owner,
# the same whatever the shares.
WORKFLOW_RIGHTS = {
    "member": ((NOTHING, LAUNCH, LAUNCH, LAUNCH), OWNS_WORKFLOW),
    "admin": (
        (
            MANAGES_WORKFLOW,
            MANAGES_WORKFLOW | LAUNCH,
            MANAGES_WORKFLOW | LAUNCH,
            MANAGES_WORKFLOW | LAUNCH,
        ),
        OWNS_WORKFLOW | MANAGES_WORKFLOW,
    ),
    "guest": ((NOTHING, NOTHING, NOTHING, NOTHING), NOTHING),
}
WORKFLOW_RIGHTS["owner"] = WORKFLOW_RIGHTS["admin"]


@pytest.mark.parametrize("role", sorted(WORKFLOW_RIGHTS))
def test_workflow_actions(role: str) -> None:
    """AC-1 (spec 020): every combination of role, ownership and sharing. A Guest has nothing, even
    named, even still written as the owner. Administering a workflow that is not shared with them
    gives an administrator neither its launch nor its content: only its deletion and its owner."""
    others, owner = WORKFLOW_RIGHTS[role]
    for (by_name, organization), expected in zip(SHARES, others, strict=True):
        for is_owner, actions in ((False, expected), (True, owner)):
            assert (
                authz.workflow_actions(
                    authz.permissions_for(Role(role)),
                    is_owner=is_owner,
                    shared_by_name=by_name,
                    shared_with_organization=organization,
                )
                == actions
            ), (is_owner, by_name, organization)


@pytest.mark.parametrize(
    ("permissions", "expected"),
    [
        ({"knowledge_bases:use", "configured_agents:use"}, {"owner", "editor", "reader"}),
        ({"knowledge_bases:use"}, {"owner", "editor", "reader"}),
        ({"configured_agents:use"}, {"reader"}),
        ({"agents:use", "organization:read"}, set()),
    ],
    ids=["member", "bases_only", "guest", "neither"],
)
def test_assignable_kb_roles(permissions: set[str], expected: set[str]) -> None:
    """Spec 009 (plan « Devenir Lecteur »): a Guest may only be a Reader of a base."""
    assert {role.value for role in authz.assignable_kb_roles(permissions)} == expected


def test_can_manage_kb_member_needs_a_role_to_add_or_change() -> None:
    perms = authz.kb_permissions_for(authz.KnowledgeBaseRole.OWNER)
    for action in ("add", "change_role"):
        with pytest.raises(ValueError, match="role"):
            authz.can_manage_kb_member(frozenset(), perms, action, role=None)  # type: ignore[arg-type]


@pytest.mark.parametrize("permission", ["knowledge_bases:use", "members:read", "kb:delete"])
def test_require_kb_refuses_permission_outside_a_base(permission: str) -> None:
    """Spec 004: `require_kb` takes a base permission only (an organization permission goes
    through `require`)."""
    with pytest.raises(ValueError, match="knowledge base permission"):
        authz.require_kb(permission)  # type: ignore[arg-type]


def test_require_kb_declares_its_base_permission() -> None:
    marker = authz.require_kb("kb:write")
    assert authz.declared_permission(marker.dependency) == "kb:write"
    assert not authz.declared_kb_administer(marker.dependency)
    assert authz.declared_kb_administer(authz.require_kb("kb:manage", administer=True).dependency)


def test_declare_permission_rejects_unknown_permission() -> None:
    async def dependency() -> None:
        return None

    with pytest.raises(ValueError, match="unknown permission"):
        authz.declare_permission(dependency, "everything:all")  # type: ignore[arg-type]


def test_require_authenticated_declares_its_permission() -> None:
    marker = authz.require_authenticated("session:read")
    assert authz.declared_permission(marker.dependency) == "session:read"


def test_require_authenticated_refuses_organization_permission() -> None:
    """An organization permission needs a membership: `require(...)`, never a bare session."""
    with pytest.raises(ValueError, match="every signed-in user"):
        authz.require_authenticated("members:manage")  # type: ignore[arg-type]


# --- spec 006 (T002): Drive permissions and `require_somewhere` ---


@pytest.mark.parametrize(
    ("role", "allowed"),
    [("owner", True), ("admin", True), ("member", True), ("guest", False)],
)
def test_drive_connect_permission_by_role(role: str, allowed: bool) -> None:
    """FR-1, FR-55 (plan P15): « Connecter son Drive » : Owner, Admin, Member ✅ ; Guest ❌. An
    organization permission, obtained through a role only."""
    assert "drive:connect" in authz.ORGANIZATION_PERMISSIONS
    assert ("drive:connect" in authz.permissions_for(Role(role))) is allowed


def test_manage_own_is_a_user_permission() -> None:
    """P15: seeing and disconnecting one's own Drive connection is a permission of every
    signed-in user (still possible once one may no longer connect), never an organization's."""
    assert "drive:manage_own" in authz.USER_PERMISSIONS
    assert "drive:manage_own" not in authz.ORGANIZATION_PERMISSIONS
    assert authz.declared_permission(
        authz.require_authenticated("drive:manage_own").dependency
    ) == ("drive:manage_own")


def test_require_somewhere_declares_its_permission() -> None:
    """Precision 9 of the plan: `require_somewhere` declares the organization permission it
    requires in at least one of the user's organizations (route-protection test, AC-57), and
    takes only a permission whose refusal has a platform security event."""
    marker = authz.require_somewhere("drive:connect")
    assert authz.declared_permission(marker.dependency) == "drive:connect"
    mail_marker = authz.require_somewhere("mail:connect")
    assert authz.declared_permission(mail_marker.dependency) == "mail:connect"
    for permission in ("members:read", "session:read", "kb:read", "drive:manage_own"):
        with pytest.raises(ValueError):
            authz.require_somewhere(permission)  # type: ignore[arg-type]


def test_changing_role_definition_changes_behavior(
    world: "World", monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC-28 (FR-24): give `organization:rename` to Member in `ROLE_PERMISSIONS` (the single
    definition) and nothing else: a Member can now rename the organization through the API."""
    carole = world.client_as(world.carole, world.acme)
    assert carole.patch("/api/organization", json={"name": "Acme SA"}).status_code == 403

    perms = frozenset({*authz.ROLE_PERMISSIONS[Role.MEMBER], "organization:rename"})
    monkeypatch.setitem(authz.ROLE_PERMISSIONS, Role.MEMBER, perms)

    response = carole.patch("/api/organization", json={"name": "Acme SA"})
    assert response.status_code == 200
    assert response.json()["name"] == "Acme SA"
    assert "organization:rename" in response.json()["permissions"]


@pytest.mark.parametrize("role", list(Role))
def test_personal_conversation_permission(role: Role) -> None:
    assert "conversations:manage_own" in authz.permissions_for(role)
