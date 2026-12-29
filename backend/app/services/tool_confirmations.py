"""Personal, one-use MCP confirmation records (spec 024 P10)."""

import hashlib
import json
from datetime import datetime, timedelta
from typing import Any, Literal
from uuid import UUID, uuid4

from sqlalchemy import insert, select, update
from sqlalchemy.engine import RowMapping

from app.agents.assistant.external import ExternalTools
from app.core.errors import ApiError
from app.db import tables
from app.db.context import RequestDb
from app.schemas.tool_servers import ConfirmationEvent, ExternalArgument, ToolServerIdentity
from app.services import conversations
from app.tool_servers.catalog import canonical_json

CONFIRMATIONS = tables.tool_confirmations


async def supersede(db: RequestDb, conversation_id: UUID, now: datetime) -> None:
    await db.connection.execute(
        update(CONFIRMATIONS)
        .where(
            CONFIRMATIONS.c.organization_id == db.organization_id,
            CONFIRMATIONS.c.user_id == db.user_id,
            CONFIRMATIONS.c.conversation_id == conversation_id,
            CONFIRMATIONS.c.status == "pending",
        )
        .values(status="superseded", decided_at=now)
    )


async def create(
    db: RequestDb, conversation_id: UUID, external: ExternalTools, pause: Any, now: datetime
) -> ConfirmationEvent:
    assert db.organization_id is not None and db.user_id is not None
    if not isinstance(pause, dict):
        raise RuntimeError("Invalid external interruption")
    name, call_id, arguments = pause.get("tool"), pause.get("tool_call_id"), pause.get("arguments")
    tool = external.tools.get(f"ext_{name}")
    if (
        tool is None
        or tool.kind != "action"
        or not isinstance(call_id, str)
        or not isinstance(arguments, dict)
    ):
        raise RuntimeError("Invalid external interruption")
    digest = hashlib.sha256(canonical_json(arguments).encode("utf-8")).hexdigest()
    if digest != pause.get("arguments_digest") or tool.fingerprint != pause.get("fingerprint"):
        raise RuntimeError("Invalid external interruption")
    # The server may have been removed during the run; in that case keep a pending record with
    # no server, so the subsequent click has a closed withdrawn outcome.
    s = tables.tool_servers
    server_id = (
        await db.connection.execute(
            select(s.c.id)
            .where(s.c.organization_id == db.organization_id, s.c.id == external.server_id)
            .with_for_update(read=True)
        )
    ).scalar_one_or_none()
    await conversations.require_alive(db, conversation_id)
    await supersede(db, conversation_id, now)
    confirmation_id = uuid4()
    expires_at = now + timedelta(seconds=external.limits.confirmation_seconds)
    await db.connection.execute(
        insert(CONFIRMATIONS).values(
            id=confirmation_id,
            organization_id=db.organization_id,
            user_id=db.user_id,
            conversation_id=conversation_id,
            server_id=server_id,
            tool_name=tool.name,
            tool_call_id=call_id,
            fingerprint=tool.fingerprint,
            arguments_digest=digest,
            status="pending",
            created_at=now,
            expires_at=expires_at,
        )
    )
    description = next(item.description for item in external.catalog if item.name == tool.name)
    shown = [
        ExternalArgument(
            name=key,
            value=value
            if isinstance(value, str)
            else json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False),
        )
        for key, value in sorted(arguments.items())
    ]
    return ConfirmationEvent(
        confirmation_id=confirmation_id,
        server=ToolServerIdentity(name=external.server_name, host=external.host),
        tool=tool.name,
        description=description,
        arguments=shown,
        expires_at=expires_at,
    )


async def locked(db: RequestDb, confirmation_id: UUID) -> RowMapping:
    row = (
        (
            await db.connection.execute(
                select(CONFIRMATIONS)
                .where(
                    CONFIRMATIONS.c.organization_id == db.organization_id,
                    CONFIRMATIONS.c.user_id == db.user_id,
                    CONFIRMATIONS.c.id == confirmation_id,
                )
                .with_for_update()
            )
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise ApiError(404, "confirmation_not_found", "Confirmation not found.")
    return row


DecisionStatus = Literal["approved", "refused", "expired", "withdrawn", "superseded"]


async def consume(
    db: RequestDb, confirmation_id: UUID, status: DecisionStatus, now: datetime
) -> bool:
    result = await db.connection.execute(
        update(CONFIRMATIONS)
        .where(
            CONFIRMATIONS.c.organization_id == db.organization_id,
            CONFIRMATIONS.c.user_id == db.user_id,
            CONFIRMATIONS.c.id == confirmation_id,
            CONFIRMATIONS.c.status == "pending",
        )
        .values(status=status, decided_at=now)
    )
    return result.rowcount == 1


def matches_pause(row: RowMapping, pause: Any) -> bool:
    if not isinstance(pause, dict) or not isinstance(pause.get("arguments"), dict):
        return False
    try:
        digest = hashlib.sha256(canonical_json(pause["arguments"]).encode("utf-8")).hexdigest()
    except (ValueError, TypeError, RecursionError):
        return False
    return (
        pause.get("tool_call_id") == row["tool_call_id"]
        and pause.get("tool") == row["tool_name"]
        and pause.get("fingerprint") == row["fingerprint"]
        and pause.get("arguments_digest") == row["arguments_digest"] == digest
    )
