"""Conversations (FR-32): each one belongs to one user, in one organization, with one agent.

A conversation is only ever found by its owner, with its organization active, for its agent. Every
query filters explicitly on the active organization AND the current user, with RLS underneath
(`organization_id = app_current_org() AND user_id = app_current_user()`). Anything else — unknown
id, another user's, another organization's, another agent's — gets the same 404 (FR-37).

Spec 004, the memory of a RAG conversation (FR-61, FR-62; plan « Conversations et mémoire »):
`conversation_messages`, appended by `append_exchange` once the run is over, in a short
transaction of its own: the question and the displayed (verified) answer, its outcome, its
citations as REFERENCES only (`citation_reference`: number, passage, document, base, address) and
its partial access. Never a passage text nor a document name (a CHECK of migration 0005 refuses
any other key in a citation).
"""

from collections.abc import Sequence
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import func, insert, null, select, text

from app.agents.rag.citations import strip_citation_markers
from app.core.errors import ApiError
from app.db import tables
from app.db.context import RequestDb
from app.schemas.agents import PartialAccess, RagOutcome
from app.schemas.search import Citation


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


async def knowledge_bases_of(db: RequestDb, conversation_id: UUID) -> list[UUID]:
    """The bases a RAG conversation of the current user was started on (FR-46), fixed for its
    whole life; a base deleted since still counts (« N of M bases », AC-43)."""
    organization_id, user_id = _owner(db)
    b = tables.conversation_knowledge_bases
    statement = (
        select(b.c.knowledge_base_id)
        .where(b.c.conversation_id == conversation_id)
        .where(b.c.organization_id == organization_id)
        .where(b.c.user_id == user_id)
        .order_by(b.c.knowledge_base_id)
    )
    return list((await db.connection.execute(statement)).scalars().all())


async def history(db: RequestDb, conversation_id: UUID, turns: int) -> list[tuple[str, str]]:
    """The last `turns` exchanges of a RAG conversation of the current user, oldest first, as
    (question, displayed answer without its citation markers): what the model gets back (FR-62,
    plan « Conversations et mémoire »). An empty answer stays empty here (the prompt sends a fixed
    text instead). No passage, and no passage text exists in the memory anyway."""
    organization_id, user_id = _owner(db)
    m = tables.conversation_messages
    statement = (
        select(m.c.seq, m.c.role, m.c.content)
        .where(m.c.conversation_id == conversation_id)
        .where(m.c.organization_id == organization_id)
        .where(m.c.user_id == user_id)
        .order_by(m.c.seq.desc())
        .limit(2 * turns)
    )
    rows = list(reversed((await db.connection.execute(statement)).all()))
    pairs: list[tuple[str, str]] = []
    for question, answer in zip(rows[::2], rows[1::2], strict=False):
        # Messages are appended by pairs (`append_exchange`): question at an even `seq`.
        if (question.role, answer.role) == ("user", "assistant"):
            pairs.append((question.content, strip_citation_markers(answer.content)))
    return pairs


def citation_reference(citation: Citation) -> dict[str, Any]:
    """What the memory keeps of a citation (FR-62): its number, its passage, document and base,
    and its address; never its text nor its document's name, read again when it is opened."""
    return {
        "n": citation.n,
        "chunk_id": str(citation.chunk_id),
        "document_id": str(citation.document_id),
        "knowledge_base_id": str(citation.knowledge_base_id),
        "address": citation.address.model_dump(mode="json"),
    }


# Serializes the writers of one conversation (two messages sent at once would take the same `seq`):
# a lock of the transaction, keyed by the conversation id (forge_app may not UPDATE, hence may not
# lock `conversations` FOR UPDATE).
_LOCK_CONVERSATION = text("SELECT pg_advisory_xact_lock(:key)")


def _lock_key(conversation_id: UUID) -> int:
    return int.from_bytes(conversation_id.bytes[:8], "big", signed=True)


async def append_exchange(
    db: RequestDb,
    conversation_id: UUID,
    *,
    question: str,
    answer: str,
    outcome: RagOutcome,
    citations: Sequence[Citation],
    partial_access: PartialAccess | None,
    now: datetime,
) -> UUID:
    """Append one exchange of a RAG conversation of the current user (FR-61, FR-62): the question
    (`user`), then the displayed answer (`assistant`: verified, "" for `no_source` and
    `no_documents`) with its outcome, the references of its citations and its partial access.
    Returns the id of the answer's message (`RagResult.message_id`). The conversation was found or
    created for this user: RLS and the composite foreign key refuse any other."""
    organization_id, user_id = _owner(db)
    m = tables.conversation_messages
    await db.connection.execute(_LOCK_CONVERSATION, {"key": _lock_key(conversation_id)})
    last = (
        await db.connection.execute(
            select(func.max(m.c.seq))
            .where(m.c.conversation_id == conversation_id)
            .where(m.c.organization_id == organization_id)
            .where(m.c.user_id == user_id)
        )
    ).scalar_one()
    seq = 0 if last is None else last + 1
    answer_id = uuid4()
    common = {
        "organization_id": organization_id,
        "conversation_id": conversation_id,
        "user_id": user_id,
        "created_at": now,
    }
    await db.connection.execute(
        insert(m),
        [
            {
                **common,
                "id": uuid4(),
                "seq": seq,
                "role": "user",
                "content": question,
                "outcome": None,
                "citations": [],
                "partial_access": null(),  # SQL NULL; None would be the JSON `null`
            },
            {
                **common,
                "id": answer_id,
                "seq": seq + 1,
                "role": "assistant",
                "content": answer,
                "outcome": outcome,
                "citations": [citation_reference(c) for c in citations],
                "partial_access": (
                    null() if partial_access is None else partial_access.model_dump()
                ),
            },
        ],
    )
    return answer_id


def checkpoint_key(organization_id: UUID, user_id: UUID, conversation_id: UUID) -> str:
    """The LangGraph `thread_id` of a conversation: defence in depth, a faulty ownership check
    still could not land on the checkpoint of another user or organization."""
    return f"{organization_id}/{user_id}/{conversation_id}"
