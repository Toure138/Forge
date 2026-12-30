"""The mail and an external tool that do not exist, for a Mission without the API (spec 044)."""

import base64
import json
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from app.agents.capabilities.registry import SERVICES
from app.agents.mission.context import Executing, Listed
from app.auth.dependencies import Principal
from app.core.clock import SystemClock
from app.core.mail_refs import MailRefs
from app.drive.gmail import GmailMetadata, GmailResult
from app.schemas.missions import MissionPlan, MissionTool
from app.services.document_access import DocumentAccess
from app.services.mail_access import MailAccess
from app.services.outside import (
    BASES,
    Level,
    Outside,
    OutsideAccess,
    Send,
    ServiceNotUsed,
)
from app.services.personal_access import PersonalAccess, PersonalSource, SourceUnavailable
from app.tool_servers.network import ToolServerError
from tests.agents.bench import Bench
from tests.agents.missions import executing, meter_of

CALLED_AT = datetime(2026, 12, 30, 9, tzinfo=UTC)
SCHEMA = json.dumps(
    {
        "type": "object",
        "properties": {"client": {"type": "string"}, "year": {"type": "integer"}},
        "required": ["client"],
    }
)
DESCRIPTION = "Lit les commandes d'un client"


class FakeGmailClient:
    """`emails`: subject and text of each one, by its Gmail ID. `read`: those that were read."""

    def __init__(self, emails: Mapping[str, tuple[str, str]]) -> None:
        self.emails = dict(emails)
        self.asked: list[tuple[str, int]] = []
        self.read: list[str] = []
        self.failures = 0

    def _metadata(self, gmail_id: str) -> GmailMetadata:
        return GmailMetadata(gmail_id, "a@example.test", self.emails[gmail_id][0], CALLED_AT)

    async def search(self, token: str, words: str, since: datetime, limit: int) -> GmailResult:
        self.asked.append((words, limit))
        if self.failures:
            self.failures -= 1
            return GmailResult("unreachable")
        return GmailResult("found", tuple(self._metadata(one) for one in self.emails)[:limit])

    async def metadata(self, token: str, gmail_id: str) -> GmailResult:
        if gmail_id not in self.emails:
            return GmailResult("gone")
        return GmailResult("found", self._metadata(gmail_id))

    async def message(self, token: str, gmail_id: str) -> GmailResult:
        self.read.append(gmail_id)
        if gmail_id not in self.emails:
            return GmailResult("gone")
        data = base64.urlsafe_b64encode(self.emails[gmail_id][1].encode()).decode()
        headers = [
            {"name": "From", "value": "a@example.test"},
            {"name": "Subject", "value": self.emails[gmail_id][0]},
        ]
        payload = {"mimeType": "text/plain", "headers": headers, "body": {"data": data}}
        at = str(int(CALLED_AT.timestamp() * 1000))
        return GmailResult("found", {"id": gmail_id, "internalDate": at, "payload": payload})


class Mailbox(MailAccess):
    """The real one, whose requests need no Google."""

    async def _request(self, request: Any) -> Any:
        return await request("token")


Answer = Callable[[Mapping[str, object]], Mapping[str, object]]


def found(text: str) -> dict[str, object]:
    return {"content": [{"type": "text", "text": text}]}


@dataclass
class FakeTools:
    """An external server. `sent`: the arguments of each call that left; `answer` may raise."""

    answer: Answer = lambda arguments: found(f"Commande de {arguments.get('client')}")
    level_now: Level = "standard"
    description: str = DESCRIPTION
    sent: list[Mapping[str, object]] = field(default_factory=list)
    closed: bool = False

    async def level(self, tool: MissionTool) -> Level:
        if self.closed:
            raise ServiceNotUsed
        return self.level_now

    async def schema(self, tool: MissionTool) -> tuple[str, str]:
        return self.description, SCHEMA

    @asynccontextmanager
    async def connect(self, tool: MissionTool, level: Level) -> AsyncIterator[Send]:
        if self.closed or level != self.level_now:
            raise ServiceNotUsed

        async def send(arguments: Mapping[str, object]) -> Mapping[str, object]:
            self.sent.append(arguments)
            return self.answer(arguments)

        yield send


def silent(arguments: Mapping[str, object]) -> Mapping[str, object]:
    raise ToolServerError("timeout")


class Around:
    """What a Mission finds outside Forge, and what its person answers to each list: the positions
    that they keep, None for a refusal, all of them by default. `shown`: those lists."""

    def __init__(
        self,
        emails: Mapping[str, tuple[str, str]] | None = None,
        tools: FakeTools | None = None,
        *,
        mail_level: Level = "standard",
        answers: Sequence[Sequence[int] | None] = (),
    ) -> None:
        self.gmail = FakeGmailClient(emails or {"m1": ("Relance", "Payez sous trente jours")})
        self.tools = tools or FakeTools()
        self.mail_level: Level | None = mail_level  # None: no longer allowed
        self.shown: list[Listed] = []
        self._answers = list(answers)
        self.outside = Outside(
            open_personal=self._open, permit=self._permit, tools=self.tools, now=lambda: CALLED_AT
        )

    def _open(self, source: PersonalSource) -> PersonalAccess:
        assert source == "mail"
        principal = Principal(UUID(int=7), "a@example.test", "a@example.test", "A", None)
        keys = MailRefs(b"a" * 32, b"b" * 32)
        given: Any = self.gmail
        return Mailbox(principal, UUID(int=8), (), None, given, keys, SystemClock())  # type: ignore[arg-type]

    async def _permit(self, source: PersonalSource) -> Level:
        if self.mail_level is None:
            raise SourceUnavailable("mail_not_authorized")
        return self.mail_level

    async def approve(self, listed: Listed) -> frozenset[int] | None:
        self.shown.append(listed)
        answer = self._answers.pop(0) if self._answers else range(listed.lines)
        return None if answer is None else frozenset(answer)


def with_services(
    bench: Bench,
    plan: MissionPlan,
    around: Around,
    context: Executing | None = None,
    **more: Any,
) -> Executing:
    """The context of a run that uses them, as the route builds it. `context`: that of a run which
    may also use the web."""
    if context is None:
        meter = more.pop("meter", None) or meter_of(bench, plan)
        context = executing(bench, plan, meter=meter, **more)
    documents, levels = context.open_access, context.levels

    def open_access(ids: Sequence[UUID] | None) -> DocumentAccess:
        return OutsideAccess(around.outside, documents(ids))

    async def with_theirs() -> dict[UUID, str]:
        tool = "server_confidential" if around.tools.level_now == "confidential" else "standard"
        mine = {BASES["tool"]: tool}
        if around.mail_level is not None:
            mine[BASES["mail"]] = around.mail_level
        return dict(await levels()) | mine

    return replace(
        context,
        open_access=open_access,
        levels=with_theirs,
        outside=around.outside,
        approve=around.approve,
    )


def tool_of(*calls: str, kind: Any = "read") -> MissionTool:
    return MissionTool(
        server_id=uuid4(),
        server="Gestion",
        host="mcp.example.com",
        name="read_orders",
        kind=kind,
        fingerprint="a" * 64,
        calls=calls,
    )


def settled(plan: MissionPlan, tool: MissionTool | None = None) -> MissionPlan:
    """`plan`, its services with the settings that an approved plan has."""
    assert any(task.capability in SERVICES for task in plan.tasks)
    settings: dict[str, dict[str, Any]] = {
        "mail": {"words": "facture", "recent_days": 30, "max_documents": 5},
        "tool": {"tool": tool or tool_of('{"client":"Durand"}'), "max_documents": 5},
    }
    return plan.model_copy(
        update={
            "tasks": tuple(
                task.model_copy(update=settings.get(task.capability, {})) for task in plan.tasks
            )
        }
    )
