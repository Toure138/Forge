"""What « Forge » may do for a person besides answering (spec 040, FR-8 to FR-12; plan P5).

Closed, like the capabilities, and checked with them when Forge starts. An action here has no
function to run: it only opens the screen where the person does it, which checks the rights and
asks for the agreement as it always did. So neither a model nor a text can launch, save, share nor
delete anything (FR-10, FR-18), and an action that is not in this mapping does not exist.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Final, get_args

from app.agents.capabilities.registry import CAPABILITIES, IncompleteDeclaration, Registry
from app.core.authz import ORGANIZATION_PERMISSIONS, OrganizationPermission
from app.schemas.forge import ActionKind, Screen

# The gestures that only a person makes, on their screen (FR-9): rights, people, limits, rules of
# the models, settings, sharing, deletion.
RESERVED: Final[frozenset[OrganizationPermission]] = frozenset(
    {
        "organization:leave",
        "organization:rename",
        "organization:delete",
        "members:manage",
        "admins:manage",
        "owners:manage",
        "models:manage",
        "knowledge_bases:administer",
        "configured_agents:administer",
        "workflows:administer",
        "spending:manage",
        "results:manage_export",
        "mail:manage",
        "mail:manage_sending",
        "calendar:manage",
        "tool_servers:manage",
        "data_sources:manage",
        "copilot:manage",
        "web:manage",
        "support:manage",
        "conversations:manage_own",
    }
)


@dataclass(frozen=True, kw_only=True)
class Action:
    """`permission`: of the screen that it opens. Each workflow or agent then has its own rights.
    `chosen`: the person picks among things found by their name."""

    kind: ActionKind
    permission: OrganizationPermission
    chosen: bool


ACTIONS: Final[Mapping[ActionKind, Action]] = MappingProxyType(
    {
        action.kind: action
        for action in (
            Action(kind="launch", permission="workflows:use", chosen=True),
            Action(kind="ask_agent", permission="configured_agents:use", chosen=True),
            Action(kind="make_workflow", permission="workflows:use", chosen=False),
            Action(kind="make_agent", permission="configured_agents:create", chosen=False),
            Action(kind="find", permission="agents:use", chosen=True),
            Action(kind="open_screen", permission="agents:use", chosen=False),
        )
    }
)

# What the menu asks for before it shows each screen; to open one is not to do what it allows.
SCREENS: Final[Mapping[Screen, OrganizationPermission]] = MappingProxyType(
    {
        "history": "conversations:manage_own",
        "agents": "configured_agents:create",
        "knowledge_bases": "knowledge_bases:use",
        "drive": "drive:connect",
        "browsers": "copilot:use",
        "spending": "spending:read_own",
        "members": "members:read",
        "tool_servers": "tool_servers:manage",
        "data_sources": "data_sources:manage",
        "audit": "audit:read",
        "models": "models:manage",
        "organization": "organization:read",
        "regular_tasks": "agents:use",  # spec 063
    }
)


def check_actions(
    actions: Mapping[ActionKind, Action],
    screens: Mapping[Screen, OrganizationPermission],
    capabilities: Registry = CAPABILITIES,
) -> None:
    """`IncompleteDeclaration` unless the lists are the closed ones, and none of what Forge does by
    itself rests on a reserved gesture."""
    if set(actions) != set(get_args(ActionKind)) or set(screens) != set(get_args(Screen)):
        raise IncompleteDeclaration("actions: not those of the contract")
    for permission in (*screens.values(), *(action.permission for action in actions.values())):
        if permission not in ORGANIZATION_PERMISSIONS:
            raise IncompleteDeclaration(f"actions: unknown permission {permission!r}")
    used = {name: action.permission for name, action in actions.items()} | {
        name: declared.permission for name, declared in capabilities.items()
    }
    for name, permission in used.items():
        if permission in RESERVED:
            raise IncompleteDeclaration(f"{name!r} is a reserved gesture")
