"""The official MCP registry, as an administrator sees its local copy (spec 054, P4)."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from app.schemas.tool_servers import ToolServerState

# `discovered`: its host is not allowed here. `verified`: its address was checked and its host is
# allowed by the operator. The others: the server that this organization has added.
RegistryServerState = Literal["discovered", "verified"] | ToolServerState


class RegistryUpdate(BaseModel):
    """`updated_at`: the last update that worked."""

    updated_at: datetime | None
    running: bool
    problem: Literal["unreachable", "unreadable", "too_large"] | None
    servers: int
    # Programs to install, that Forge never runs, and addresses that it cannot join.
    left_out: int


class RegistryServer(BaseModel):
    """Its texts come from whoever published it."""

    name: str
    title: str
    description: str
    version: str
    url: str
    host: str
    needs_secret: bool
    deprecated: bool
    published_at: datetime
    state: RegistryServerState
    # Mine, once added.
    server_id: UUID | None
    # Other entries that give the same address.
    same_address: list[str]


class RegistryServers(BaseModel):
    available: bool
    update: RegistryUpdate
    servers: list[RegistryServer]
    total: int
    page: int
    has_more: bool
