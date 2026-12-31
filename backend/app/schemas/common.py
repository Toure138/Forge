"""Types shared by several schemas of the API contract.

They mirror `app/core/authz.py`, which alone gives roles their meaning; the test
`tests/test_authz.py::test_schema_literals_match_authz` keeps both identical. `Permission` lists the
permissions of an active organization (what `ActiveOrganization.permissions` can contain), not the
ones every signed-in user has.
"""

from typing import Literal

Role = Literal["owner", "admin", "member", "guest"]

Permission = Literal[
    "organization:read",
    "organization:leave",
    "organization:rename",
    "organization:delete",  # spec 030 (FR-1)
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
    "drive:connect",  # spec 006 (FR-1, FR-55)
    # spec 009 (plan, « Permissions d'organisation »)
    "configured_agents:use",
    "configured_agents:create",
    "configured_agents:administer",
    # spec 013 (plan, « Contrat API »)
    "spending:read_own",
    "spending:manage",
    "workflows:use",  # spec 018 (plan P7)
    "workflows:administer",  # spec 020 (plan, « Droits »)
    "results:export",  # spec 022 (FR-15)
    "results:download",  # spec 036 (FR-1)
    "results:manage_export",  # spec 022 (FR-14)
    "mail:connect",  # spec 023 (FR-20)
    "mail:manage",  # spec 023 (FR-22)
    "calendar:connect",  # spec 029 (FR-15)
    "calendar:manage",  # spec 029 (FR-14)
    "mail:send",  # spec 041 (FR-19)
    "mail:manage_sending",  # spec 041 (FR-18)
    "tool_servers:manage",  # spec 024 (FR-1)
    "data_sources:manage",  # spec 052 (FR-1)
    "conversations:manage_own",  # spec 014
    "attachments:add",  # spec 017
    "copilot:use",  # spec 042 (FR-22)
    "copilot:manage",  # spec 042 (FR-20, FR-21)
    "copilot:act",  # spec 043 (FR-19)
    "web:use",  # spec 037 (FR-15)
    "web:manage",  # spec 037 (FR-14)
    "support:read",  # spec 031 (FR-8)
    "support:manage",  # spec 031 (FR-5, FR-7)
]

# What a task of a Mission does (spec 033; `agents/capabilities/registry.py`).
MissionCapability = Literal[
    "search",
    "read",
    "table",
    "calculate",
    "write",
    "web_search",
    "web_read",
    "mail",  # these three: spec 044
    "calendar",
    "tool",
]
