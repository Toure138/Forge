"""Documents of a knowledge base (spec 004, plan « Contrat API » and « Dépôt et contrôles »).

GET    /knowledge-bases/{kb_id}/documents -> `DocumentPage`, the uploaded documents, newest first
                                             (`kb:read`)
POST   /knowledge-bases/{kb_id}/documents -> 201 `Document` (`pending`) (`kb:write`)
DELETE /knowledge-bases/{kb_id}/documents/{document_id} -> 204, real deletion (`kb:write`)
POST   /knowledge-bases/{kb_id}/documents/from-attachment -> 201 `Document` (`pending`), the copy of
                                             a file of one's own conversation (`kb:write`, spec 047)
GET    /knowledge-bases/{kb_id}/documents/{document_id}/original -> the file, as an attachment
                                                                     (`kb:read`)
GET    /knowledge-bases/{kb_id}/documents/{document_id}/drive-link -> `DriveLinkView` (`kb:read`)

One file per request: raw body (`application/octet-stream`), `Content-Length` required, name in
`X-File-Name` (UTF-8, percent-encoded: never in the URL, so never in the access log), size of the
batch in `X-Upload-Batch-Size`. The gate and the headers are checked BEFORE the body is read; the
request's connection is then released, and the body streamed (`services/documents.py`).

A document of another organization, or of another base than the path's, answers as a document
that does not exist (404 `document_not_found`): every query filters the organization, the base
of the path and the id. « administer » never lists, reads nor deletes a document (FR-13). The
deletion commits BEFORE the original is deleted (FR-35); the download releases the request's
connection before the file is sent, and is always an attachment, never `inline` (FR-60).

A Drive document (spec 006) is not in this list, has no original (404) and is not deleted here:
409 `drive_document_not_deletable` for who may open its file in Drive now, 404 for the others
(FR-15, FR-49, FR-61).
"""

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response
from fastapi.responses import FileResponse
from pydantic import AfterValidator

from app.api.dependencies import ClockDep, FileAccessDep, SettingsDep, StoreDep
from app.core.authz import KbContext, require_kb
from app.db.context import RequestDbDep
from app.schemas.documents import Document, DocumentPage, KeepAttachment
from app.schemas.drive import DriveLinkView
from app.services import attachments, documents, storage
from app.services.drive_access import FileAccess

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


async def _may_open(files: FileAccess, ctx: KbContext, source: documents.DriveSource) -> bool:
    """Whether the current user may open the file in Drive now. `db` is released before."""
    return await files.may_read(
        ctx.org.principal,
        ctx.org.organization_id,
        source.file_id,
        source.acl_emails,
        source.acl_uncertain,
        permitted="drive:connect" in ctx.org.permissions,
    )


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


@router.post(
    "/{kb_id}/documents/from-attachment",
    name="keep_attachment",
    response_model=Document,
    status_code=201,
)
async def keep_attachment(
    request: Request,
    body: KeepAttachment,
    ctx: Annotated[KbContext, require_kb("kb:write")],
    db: RequestDbDep,
    clock: ClockDep,
    settings: SettingsDep,
    store: StoreDep,
) -> Document:
    staged, upload = await attachments.copy_to_keep(
        db, ctx, body.conversation_id, body.attachment_id, store, settings, now=clock.now()
    )
    return await documents.create_document(
        staged,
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
    files: FileAccessDep,
) -> Response:
    source = await documents.find_drive_source(db, ctx, document_id)
    if source is not None:  # FR-15: refused, and said to be there only to who may open it
        await db.release()
        if await _may_open(files, ctx, source):
            raise documents.drive_document_not_deletable()
        raise documents.document_not_found()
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


@router.get(
    "/{kb_id}/documents/{document_id}/drive-link",
    name="open_in_drive",
    response_model=DriveLinkView,
)
async def open_in_drive(
    document_id: UUID,
    ctx: Annotated[KbContext, require_kb("kb:read")],
    db: RequestDbDep,
    files: FileAccessDep,
) -> DriveLinkView:
    """Spec 006, FR-49: the identifier of the file (never an address: P13), only if I may open it
    in Drive now."""
    source = await documents.find_drive_source(db, ctx, document_id)
    if source is None:
        raise documents.document_not_found()
    await db.release()
    if not await _may_open(files, ctx, source):
        return DriveLinkView(status="access_removed", file_id=None)
    return DriveLinkView(status="available", file_id=source.file_id)
