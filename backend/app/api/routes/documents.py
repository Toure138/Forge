"""Documents of a knowledge base (spec 004, plan « Contrat API » and « Dépôt et contrôles »).

GET    /knowledge-bases/{kb_id}/documents -> `DocumentPage`, newest first (`kb:read`)
POST   /knowledge-bases/{kb_id}/documents -> 201 `Document` (`pending`) (`kb:write`)
DELETE /knowledge-bases/{kb_id}/documents/{document_id} -> 204, real deletion (`kb:write`)
GET    /knowledge-bases/{kb_id}/documents/{document_id}/original -> the file, as an attachment
                                                                     (`kb:read`)

One file per request: raw body (`application/octet-stream`), `Content-Length` required, name in
`X-File-Name` (UTF-8, percent-encoded: never in the URL, so never in the access log), size of the
batch in `X-Upload-Batch-Size`. The gate and the headers are checked BEFORE the body is read; the
request's connection is then released, and the body streamed (`services/documents.py`).

A document of another organization, or of another base than the path's, answers as a document
that does not exist (404 `document_not_found`): every query filters the organization, the base
of the path and the id. « administer » never lists, reads nor deletes a document (FR-13). The
deletion commits BEFORE the original is deleted (FR-35); the download releases the request's
connection before the file is sent, and is always an attachment, never `inline` (FR-60).
"""

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response
from fastapi.responses import FileResponse
from pydantic import AfterValidator

from app.api.dependencies import ClockDep, SettingsDep, StoreDep
from app.core.authz import KbContext, require_kb
from app.db.context import RequestDbDep
from app.schemas.documents import Document, DocumentPage
from app.services import documents, storage

router = APIRouter(prefix="/knowledge-bases", tags=["documents"])

# The body is not a JSON model: it is described for the OpenAPI document only.
_RAW_BODY: dict[str, Any] = {
    "requestBody": {
        "required": True,
        "content": {"application/octet-stream": {"schema": {"type": "string", "format": "binary"}}},
    }
}


def _valid_cursor(cursor: str) -> str:
    documents.decode_cursor(cursor)  # ValueError -> 422
    return cursor


DocumentCursor = Annotated[str, AfterValidator(_valid_cursor)]


@router.get("/{kb_id}/documents", name="list_documents", response_model=DocumentPage)
async def list_documents(
    ctx: Annotated[KbContext, require_kb("kb:read")],
    db: RequestDbDep,
    before: Annotated[DocumentCursor | None, Query(max_length=documents.CURSOR_MAX_LENGTH)] = None,
    limit: Annotated[
        int, Query(ge=1, le=documents.DOCUMENT_PAGE_MAX)
    ] = documents.DOCUMENT_PAGE_DEFAULT,
) -> DocumentPage:
    return await documents.list_documents(db, ctx, before=before, limit=limit)


@router.post(
    "/{kb_id}/documents",
    name="upload_document",
    response_model=Document,
    status_code=201,
    openapi_extra=_RAW_BODY,
)
async def upload_document(
    request: Request,
    ctx: Annotated[KbContext, require_kb("kb:write")],
    db: RequestDbDep,
    clock: ClockDep,
    settings: SettingsDep,
    store: StoreDep,
) -> Document:
    upload = await documents.accept_upload_headers(
        db, ctx, request.headers, settings, now=clock.now()
    )
    # Nothing is held while the body arrives (it may take minutes): no connection, no lock.
    await db.release()
    return await documents.upload_document(
        request.stream(),
        upload,
        ctx,
        engine=request.app.state.engine,
        store=store,
        settings=settings,
        clock=clock,
    )


@router.delete(
    "/{kb_id}/documents/{document_id}",
    name="delete_document",
    status_code=204,
    response_class=Response,
)
async def delete_document(
    document_id: UUID,
    ctx: Annotated[KbContext, require_kb("kb:write")],
    db: RequestDbDep,
    clock: ClockDep,
    store: StoreDep,
) -> Response:
    await documents.delete_document(db, ctx, document_id, now=clock.now())
    # Committed BEFORE the file is touched (FR-35): from here, the document is nowhere.
    await db.release()
    await storage.delete_originals(store, ctx.org.organization_id, [document_id])
    return Response(status_code=204)


@router.get(
    "/{kb_id}/documents/{document_id}/original",
    name="download_original",
    response_class=FileResponse,
    responses={200: {"content": {"application/octet-stream": {}}}},
)
async def download_original(
    document_id: UUID,
    ctx: Annotated[KbContext, require_kb("kb:read")],
    db: RequestDbDep,
    store: StoreDep,
) -> FileResponse:
    document = await documents.find_document(db, ctx, document_id)
    if document is None:
        raise documents.document_not_found()
    # Nothing is held while the file is sent (it may take minutes): no connection, no lock.
    await db.release()
    return await documents.original_response(store, ctx, document)
