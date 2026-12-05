"""Conversations (FR-32): each one belongs to one user, in one organization, with one agent.

A conversation is only ever found by its owner, with its organization active, for its agent. Every
query filters explicitly on the active organization AND the current user, with RLS underneath
(`organization_id = app_current_org() AND user_id = app_current_user()`). Anything else — unknown
id, another user's, another organization's, another agent's — gets the same 404 (FR-37).
"""

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import insert, select

from app.core.errors import ApiError
from app.db import tables
from app.db.context import RequestDb


def conversation_not_found() -> ApiError:
    return ApiError(404, "conversation_not_found", "Conversation not found.")


def _owner(db: RequestDb) -> tuple[UUID, UUID]:
    if db.organization_id is None or db.user_id is None:
        raise RuntimeError("conversations need the active organization and the current user")
    return db.organization_id, db.user_id


async def find(db: RequestDb, conversation_id: UUID, agent_name: str) -> tuple[UUID, str]:
    """(id, model id) of `conversation_id` if it is one of the current user's conversations with
    `agent_name` in the active organization; 404 `conversation_not_found` otherwise. Its model is
    the one fixed at its creation (FR-18): read here, never changed (`forge_app` has no UPDATE on
    this table)."""
    organization_id, user_id = _owner(db)
    c = tables.conversations
    statement = (
        select(c.c.id, c.c.model_id)
        .where(c.c.id == conversation_id)
        .where(c.c.organization_id == organization_id)
        .where(c.c.user_id == user_id)
        .where(c.c.agent_name == agent_name)
    )
    row = (await db.connection.execute(statement)).one_or_none()
    if row is None:
        raise conversation_not_found()
    return row.id, row.model_id


async def create(
    db: RequestDb,
    agent_name: str,
    model_id: str,
    now: datetime,
    *,
    knowledge_base_ids: Sequence[UUID] = (),
) -> UUID:
    """A new conversation of the current user with `agent_name` in the active organization, made
    by the server, with `model_id` as its model for its whole life (FR-18). Called only once the
    model is decided (`model_gateway.decide`): a refused run creates nothing (FR-17).

    Spec 004 (FR-46): a RAG conversation records its bases, checked readable by the route, in the
    same transaction; they are fixed for its whole life (`forge_app` has neither UPDATE nor DELETE
    on `conversation_knowledge_bases`)."""
    organization_id, user_id = _owner(db)
    conversation_id = uuid4()
    await db.connection.execute(
        insert(tables.conversations).values(
            id=conversation_id,
            organization_id=organization_id,
            user_id=user_id,
            agent_name=agent_name,
            created_at=now,
            model_id=model_id,
        )
    )
    if knowledge_base_ids:
        await db.connection.execute(
            insert(tables.conversation_knowledge_bases),
            [
                {
                    "organization_id": organization_id,
                    "conversation_id": conversation_id,
                    "user_id": user_id,
                    "knowledge_base_id": knowledge_base_id,
                }
                for knowledge_base_id in knowledge_base_ids
            ],
        )
    return conversation_id


def checkpoint_key(organization_id: UUID, user_id: UUID, conversation_id: UUID) -> str:
    """The LangGraph `thread_id` of a conversation: defence in depth, a faulty ownership check
    still could not land on the checkpoint of another user or organization."""
    return f"{organization_id}/{user_id}/{conversation_id}"
