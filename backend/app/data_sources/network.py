"""Where a database may be, and how to reach it (spec 052, FR-4).

The operator lists the addresses, as `host:port`. The name is resolved once, the address found is
the one that is called, and the certificate is checked against the name. A private address is only
for a host of the second list. Without TLS: on this very computer, nowhere else.
"""

import asyncio
import ipaddress
import socket
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass

from app.core.config import Settings
from app.core.errors import ApiError
from app.data_sources.errors import DataSourceError
from app.tool_servers.network import is_public

Resolver = Callable[[str, int], Awaitable[Sequence[str]]]


@dataclass(frozen=True)
class Place:
    """`address`: the checked one. `encrypted`: false for this very computer only."""

    host: str
    port: int
    address: str
    encrypted: bool


def allowed(host: str, port: int, settings: Settings) -> bool:
    written = f"{host}:{port}"
    return written in settings.data_source_hosts or written in settings.data_source_private_hosts


async def resolve(host: str, port: int) -> Sequence[str]:
    records = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return [str(record[4][0]) for record in records]


async def place_of(host: str, port: int, settings: Settings, resolver: Resolver) -> Place:
    if not allowed(host, port, settings):
        raise ApiError(422, "data_host_not_allowed", "This database address is not allowed.")
    try:
        found = [ipaddress.ip_address(one) for one in await resolver(host, port)]
    except (OSError, ValueError):
        raise DataSourceError("unreachable") from None
    if not found:
        raise DataSourceError("unreachable")
    if f"{host}:{port}" not in settings.data_source_private_hosts and not all(
        is_public(one) for one in found
    ):
        raise ApiError(422, "data_host_not_allowed", "This database address is not allowed.")
    # IPv4 first: « localhost » is often both, and a container listens on one of them only.
    first = min(found, key=lambda one: one.version)
    return Place(host, port, str(first), encrypted=not first.is_loopback)
