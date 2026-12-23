"""Direct search in knowledge bases (spec 004, T040; plan « Contrat API », P10, R8; FR-37 to FR-40,
FR-52, FR-67).

POST /knowledge-bases/search  body `SearchRequest` -> `SearchResults` (`knowledge_bases:use`, then
                                                    `kb:read` on every base asked for)

1. The gate `require("knowledge_bases:use")` (session, CSRF, active organization).
2. The operator's bounds, when lower than the contract's (`RAG_MAX_KNOWLEDGE_BASES`,
   `SEARCH_MAX_RESULTS`): 422 of validation.
3. Every base readable (`knowledge_bases.require_readable`): the first one that is not refuses the
   whole request with its own answer (404 as a base that does not exist, 403 for an organization
   Owner or Admin who is not a member), BEFORE the question is turned into a vector (FR-40,
   AC-47).
4. The request's transaction is committed and its connection released: nothing is held while
   the embedding service computes the vector (up to `EMBEDDING_QUERY_TIMEOUT_SECONDS`).
5. The vector, locally (FR-39, FR-52): 503 `embedding_model_unavailable` when the service is down
   or too slow, with no search and no usage entry (R8).
6. The hybrid search of the question, its text and its vector (spec 007: the sense and the exact
   words, fused; membership filtered again in the SQL, P10), in short transactions. The optional
   reranker orders the authorized passages after those transactions. The route then records its
   usage entry (`knowledge_base.search`, never the question, FR-67).

No chat model is called. The router is included in `app/main.py` BEFORE the bases' one, whose
`/{kb_id}` would otherwise capture « search » (RP20). The query never goes in a URL.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Request
from fastapi.exceptions import RequestValidationError

from app.api.dependencies import ClockDep, EmbedderDep, SettingsDep
from app.core.authz import OrgContext, require
from app.core.config import Settings
from app.db.context import RequestDbDep, organization_transaction
from app.schemas.search import PassageAddress, SearchHit, SearchRequest, SearchResults
from app.services import drive_access, knowledge_bases, search

router = APIRouter(prefix="/knowledge-bases", tags=["search"])


def _check_operator_bounds(body: SearchRequest, settings: Settings) -> None:
    """The contract's bounds are the platform defaults; an operator may set lower ones."""
    errors: list[dict[str, Any]] = []
    if len(body.knowledge_base_ids) > settings.rag_max_knowledge_bases:
        errors.append(
            {
                "type": "too_long",
                "loc": ("body", "knowledge_base_ids"),
                "msg": f"List should have at most {settings.rag_max_knowledge_bases} items",
                "input": None,
            }
        )
    if body.limit > settings.search_max_results:
        errors.append(
            {
                "type": "less_than_equal",
                "loc": ("body", "limit"),
                "msg": f"Input should be less than or equal to {settings.search_max_results}",
                "input": body.limit,
            }
        )
    if errors:
        raise RequestValidationError(errors)


def _hit(rank: int, passage: search.Passage) -> SearchHit:
    return SearchHit(
        rank=rank,
        score=passage.score,
        chunk_id=passage.chunk_id,
        document_id=passage.document_id,
        document_name=passage.document_name,
        knowledge_base_id=passage.knowledge_base_id,
        address=PassageAddress(
            location_kind=passage.location_kind,  # type: ignore[arg-type]  # CHECK constraint
            page_start=passage.page_start,
            page_end=passage.page_end,
            heading_path=passage.heading_path,
        ),
        text=passage.text,
        embedding_model=passage.embedding_model,
        drive_path=passage.drive_path,
    )


@router.post("/search", name="search_knowledge_bases", response_model=SearchResults)
async def search_knowledge_bases(
    request: Request,
    body: SearchRequest,
    ctx: Annotated[OrgContext, require("knowledge_bases:use")],
    db: RequestDbDep,
    clock: ClockDep,
    settings: SettingsDep,
    embedder: EmbedderDep,
) -> SearchResults:
    _check_operator_bounds(body, settings)
    await knowledge_bases.require_readable(db, ctx, body.knowledge_base_ids, now=clock.now())
    await db.release()
    vector = await search.embed_question(
        embedder,
        body.query,
        timeout_seconds=settings.embedding_query_timeout_seconds,
        organization_id=ctx.organization_id,
        user_id=ctx.principal.user_id,
    )
    engine = request.app.state.engine
    # Spec 006: the intersection, as for the agent (FR-46): no connection held while Google is
    # asked, a passage left out replaced by the next one.
    retrieval = await drive_access.readable_passages(
        engine,
        ctx.principal,
        ctx.organization_id,
        body.knowledge_base_ids,
        vector,
        embedder.model_id,
        body.limit,
        question=body.query,
        drive=getattr(request.app.state, "drive", None),
        permitted="drive:connect" in ctx.permissions,
        settings=settings,
        clock=clock,
        reranker=request.app.state.reranker,
    )
    passages = retrieval.passages
    async with organization_transaction(engine, ctx.principal, ctx.organization_id) as tx:
        await search.record_search(
            tx,
            knowledge_base_ids=body.knowledge_base_ids,
            passages=passages,
            now=clock.now(),
            drive=drive_access.usage_details(retrieval.usage),
        )
    return SearchResults(
        hits=[_hit(rank, p) for rank, p in enumerate(passages, start=1)],
        drive_notice=retrieval.notice,
    )
