"""The services that a plan may use now, for one person (spec 044, plan P4; FR-2).

Read when the plan is prepared (`services/mission_services.py`). One that is not offered is not
described to the model, and a plan that names it is refused. The names and the descriptions of the
tools come from their servers: untrusted.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from uuid import UUID

from app.agents.capabilities.registry import CALENDAR, MAIL, TOOL
from app.schemas.missions import MissionTool
from app.schemas.outside import Closable, ServiceReason
from app.schemas.tool_servers import ToolKind


@dataclass(frozen=True)
class OfferedTool:
    """`schema`: that of its arguments, as JSON."""

    server_id: UUID
    server: str
    host: str
    name: str
    kind: ToolKind
    fingerprint: str
    description: str = field(default="", repr=False)
    schema: str = field(default="{}", repr=False)

    def planned(self, calls: tuple[str, ...]) -> MissionTool:
        return MissionTool(
            server_id=self.server_id,
            server=self.server,
            host=self.host,
            name=self.name,
            kind=self.kind,
            fingerprint=self.fingerprint,
            calls=calls,
        )

    @classmethod
    def of(cls, tool: MissionTool) -> "OfferedTool":
        """That of a plan which was already checked."""
        return cls(tool.server_id, tool.server, tool.host, tool.name, tool.kind, tool.fingerprint)


@dataclass(frozen=True)
class Offered:
    """`emails`: the plan may have emails prepared from its result, that the person sends (spec
    041); it is no capability: nothing is sent by a task. `closed`: why each of the others is
    not."""

    mail: bool = False
    calendar: bool = False
    tools: tuple[OfferedTool, ...] = ()
    emails: bool = False
    closed: Mapping[Closable, ServiceReason] = field(default_factory=dict)

    @property
    def capabilities(self) -> tuple[str, ...]:
        given = {MAIL.name: self.mail, CALENDAR.name: self.calendar, TOOL.name: bool(self.tools)}
        return tuple(name for name, there in given.items() if there)

    @property
    def is_told(self) -> bool:
        """Whether the preparation speaks of the services: one of them can be used, or could be if
        the person gave their authorization, or if nothing here were confidential. Where none was
        ever opened, the plan simply says what it cannot do."""
        waiting = {"mail_not_authorized", "calendar_not_authorized", "services_confidential"}
        return bool(self.capabilities) or self.emails or bool(waiting & set(self.closed.values()))


NOTHING: Offered = Offered()
