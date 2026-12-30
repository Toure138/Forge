"""Pure conversion of a Gmail message to the document passages understood by Forge (spec 023).

MIME attachments are ignored. HTML becomes text without resolving links, images or external data.
"""

import base64
from collections.abc import Iterator
from email.message import Message
from typing import Any, Final
from uuid import UUID, uuid5

from app.drive.gmail import internal_date, message_headers
from app.drive.plain_text import MAX_PASSAGE_CHARACTERS, NO_BASE, cut, html_text, safe_text
from app.services.search import DocumentText, Passage

MAX_MAIL_CHARACTERS: Final = 60_000


def _parts(payload: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """The inline MIME parts, depth first, without recursion or attached subtrees."""
    stack = [payload]
    while stack:
        part = stack.pop()
        body = part.get("body")
        if part.get("filename") or (isinstance(body, dict) and "attachmentId" in body):
            continue
        yield part
        children = part.get("parts")
        if isinstance(children, list):
            stack.extend(child for child in reversed(children) if isinstance(child, dict))


def _decoded(part: dict[str, Any]) -> str | None:
    body = part.get("body")
    data = body.get("data") if isinstance(body, dict) else None
    if not isinstance(data, str):
        return None
    try:
        raw = base64.b64decode(data + "=" * (-len(data) % 4), altchars=b"-_", validate=True)
    except ValueError:
        return None
    content_type = Message()
    content_type["Content-Type"] = message_headers({"payload": part}).get("content-type", "")
    charset = content_type.get_content_charset() or "utf-8"
    try:
        return raw.decode(charset, errors="replace")
    except (LookupError, UnicodeError, ValueError):
        return raw.decode("utf-8", errors="replace")


def _body(payload: dict[str, Any]) -> str:
    html: str | None = None
    for part in _parts(payload):
        mime = part.get("mimeType")
        if not isinstance(mime, str):
            continue
        kind = mime.split(";", 1)[0].strip().lower()
        if kind == "text/plain":
            plain = _decoded(part)
            if plain is not None:
                return plain
        elif kind == "text/html" and html is None:
            html = _decoded(part)
    return html_text(html) if html is not None else ""


def mail_text(
    message: dict[str, Any], email_id: UUID, *, max_characters: int = MAX_MAIL_CHARACTERS
) -> DocumentText | None:
    """Stable passages of the approved email; no Gmail identifier enters the document.

    Chunks are fixed at the mail limit, then a smaller reading budget selects whole chunks. The
    declared character count is the actual text length before that limit, so `complete` is false
    whenever any of it was left out.
    """
    payload = message.get("payload")
    date = internal_date(message)
    if max_characters <= 0 or not isinstance(payload, dict) or date is None:
        return None
    headers = message_headers(message)
    subject = safe_text(headers.get("subject", ""))
    name = subject or "(sans objet)"
    heading = safe_text(
        f"De : {headers.get('from', '')}\nÀ : {headers.get('to', '')}\n"
        f"Cc : {headers.get('cc', '')}\nDate : {date.isoformat()}\nObjet : {subject}"
    )[:MAX_PASSAGE_CHARACTERS]
    text = safe_text(_body(payload))
    characters = len(heading) + len(text)
    budget = min(max_characters, MAX_MAIL_CHARACTERS)
    chunks = [heading, *cut(text[: MAX_MAIL_CHARACTERS - len(heading)])]
    passages = []
    used = 0
    for rank, chunk in enumerate(chunks):
        if used + len(chunk) > budget:
            break
        passages.append(
            Passage(
                chunk_id=uuid5(email_id, str(rank)),
                document_id=email_id,
                document_name=name,
                knowledge_base_id=NO_BASE,
                text=chunk,
                heading_path=[],
                page_start=None,
                page_end=None,
                location_kind="none",
                embedding_model="",
                score=0.0,
            )
        )
        used += len(chunk)
    return DocumentText(email_id, name, characters, passages) if passages else None
