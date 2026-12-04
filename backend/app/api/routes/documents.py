"""Documents of a knowledge base (spec 004, plan « Contrat API » and « Dépôt et contrôles »).

POST /knowledge-bases/{kb_id}/documents -> 201 `Document` (`pending`) (`kb:write`)

One file per request: raw body (`application/octet-stream`), `Content-Length` required, name in
`X-File-Name` (UTF-8, percent-encoded: never in the URL, so never in the access log), size of the
batch in `X-Upload-Batch-Size`. The gate and the headers are checked BEFORE the body is read; the
request's connection is then released, and the body streamed (`services/documents.py`).
"""

from typing import Annotated, Any

from fastapi import APIRouter, Request

from app.api.dependencies import ClockDep, SettingsDep, StoreDep
from app.core.authz import KbContext, require_kb
from app.db.context import RequestDbDep
from app.schemas.documents import Document
from app.services import documents

router = APIRouter(prefix="/knowledge-bases", tags=["documents"])

# The body is not a JSON model: it is described for the OpenAPI document only.
_RAW_BODY: dict[str, Any] = {
    "requestBody": {
        "required": True,
        "content": {"application/octet-stream": {"schema": {"type": "string", "format": "binary"}}},
    }
}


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
    upload = documents.read_upload_headers(request.headers, settings)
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
