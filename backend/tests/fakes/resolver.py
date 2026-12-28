"""Deterministic DNS replies for external MCP tests."""

from collections.abc import Sequence
from dataclasses import dataclass, field


@dataclass
class FakeResolver:
    addresses: dict[str, Sequence[str]] = field(
        default_factory=lambda: {"tools.example.com": ["8.8.8.8"]}
    )
    calls: list[str] = field(default_factory=list)

    async def __call__(self, host: str) -> Sequence[str]:
        self.calls.append(host)
        if host not in self.addresses:
            raise OSError("fake DNS failure")
        return self.addresses[host]
