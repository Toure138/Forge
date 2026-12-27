"""Pure conversion of a Gmail message to the document passages understood by Forge (spec 023).

MIME attachments are ignored. HTML becomes text without resolving links, images or external data.
"""

import base64
from collections.abc import Iterator
from email.message import Message
from html.parser import HTMLParser
from typing import Any, Final
from uuid import UUID, uuid5

from app.drive.gmail import internal_date, message_headers
from app.services.search import DocumentText, Passage

MAILBOX: Final = UUID(int=0)
MAX_MAIL_CHARACTERS: Final = 60_000
MAX_PASSAGE_CHARACTERS: Final = 2_000
_IGNORED = frozenset({"script", "style", "head"})
_BLOCKS = frozenset(
    {
        "address",
        "article",
        "aside",
        "blockquote",
        "br",
        "div",
        "footer",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "header",
        "hr",
        "li",
        "main",
        "ol",
        "p",
        "pre",
        "section",
        "table",
        "td",
        "th",
        "tr",
        "ul",
    }
)


class _HTMLText(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._ignored: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _IGNORED:
            self._ignored.append(tag)
        elif not self._ignored and tag in _BLOCKS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if self._ignored:
            if self._ignored[-1] == tag:
                self._ignored.pop()
        elif tag in _BLOCKS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._ignored:
            self.parts.append(data)


def _html_text(html: str) -> str:
    parser = _HTMLText()
    try:
        parser.feed(html)
        parser.close()
    except (ValueError, AssertionError):
        # A broken HTML declaration cannot turn back into markup or load a resource.
        pass
    return "".join(parser.parts).strip()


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
    return _html_text(html) if html is not None else ""


def _safe_text(value: str) -> str:
    # The provider must receive valid Unicode, even for broken surrogate pairs or NULs.
    return (
        value.replace("\r\n", "\n")
        .replace("\r", "\n")
        .replace("\x00", "\ufffd")
        .encode("utf-8", "replace")
        .decode("utf-8")
    )


def _passages(text: str) -> Iterator[str]:
    """Keep every character, preferring paragraph boundaries and cutting long paragraphs."""
    start = 0
    while start < len(text):
        end = min(start + MAX_PASSAGE_CHARACTERS, len(text))
        if end < len(text):
            boundary = text.rfind("\n\n", start, end)
            if boundary > start:
                end = boundary + 2
        yield text[start:end]
        start = end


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
    subject = _safe_text(headers.get("subject", ""))
    name = subject or "(sans objet)"
    heading = _safe_text(
        f"De : {headers.get('from', '')}\nÀ : {headers.get('to', '')}\n"
        f"Cc : {headers.get('cc', '')}\nDate : {date.isoformat()}\nObjet : {subject}"
    )[:MAX_PASSAGE_CHARACTERS]
    text = _safe_text(_body(payload))
    characters = len(heading) + len(text)
    budget = min(max_characters, MAX_MAIL_CHARACTERS)
    chunks = [heading, *_passages(text[: MAX_MAIL_CHARACTERS - len(heading)])]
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
                knowledge_base_id=MAILBOX,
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
