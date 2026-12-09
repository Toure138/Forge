"""Conversations (spec 004, T051; FR-49, FR-63; plan « Contrat API », « Ouvrir une citation »).

GET /conversations/{conversation_id}/messages/{message_id}/citations/{n} -> `CitationView`

Needs `agents:use` in the active organization, like the agent routes that made the conversation;
the conversation must be the current user's (`conversation_not_found` otherwise, the same answer
as one that does not exist), the message one of its answers and `n` one of that answer's citations
(`citation_not_found` otherwise). The rights are checked again at EVERY opening
(`conversations.open_citation`): `available` with the passage's text, its document's name and its
address read now; `document_deleted` or `access_removed`, without anything of the passage; for an
Owner or Admin of the organization who is not a member of the base, 403
`not_a_knowledge_base_member`, audited (FR-13, decision (a) of 2026-12-09). Only a
passage given to the user, and cited by that answer, can be opened: no id of a passage is ever
taken from the request.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Path

from app.api.dependencies import ClockDep
from app.core.authz import OrgContext, require
from app.db.context import RequestDbDep
from app.schemas.search import CitationView
from app.services import conversations

router = APIRouter(prefix="/conversations", tags=["conversations"])


@router.get(
    "/{conversation_id}/messages/{message_id}/citations/{n}",
    name="open_citation",
    response_model=CitationView,
)
async def open_citation(
    conversation_id: UUID,
    message_id: UUID,
    n: Annotated[int, Path(ge=1, description="The number of the citation in the answer, from 1.")],
    ctx: Annotated[OrgContext, require("agents:use")],
    db: RequestDbDep,
    clock: ClockDep,
) -> CitationView:
    return await conversations.open_citation(
        db, ctx, conversation_id, message_id, n, now=clock.now()
    )
