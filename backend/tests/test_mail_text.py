"""Mail headers and decoded body are bounded text only (spec 023, T011)."""

import base64
from datetime import UTC, datetime
from uuid import UUID, uuid4, uuid5

from app.drive.mail_text import NO_BASE, mail_text

NOW = datetime(2026, 12, 26, 12, tzinfo=UTC)


def part(
    mime: str, data: bytes, *, filename: str = "", charset: str = "utf-8", attached: bool = False
) -> dict:
    body = {"data": base64.urlsafe_b64encode(data).decode().rstrip("=")}
    if attached:
        body["attachmentId"] = "secret-attachment"
    return {
        "mimeType": mime,
        "filename": filename,
        "headers": [{"name": "Content-Type", "value": f"{mime}; charset={charset}"}],
        "body": body,
    }


def message(*parts: dict) -> dict:
    return {
        "id": "gmail-secret-id",
        "internalDate": str(int(NOW.timestamp() * 1000)),
        "payload": {
            "mimeType": "multipart/mixed",
            "headers": [
                {"name": "From", "value": "a@example.test"},
                {"name": "To", "value": "b@example.test"},
                {"name": "Cc", "value": "c@example.test"},
                {"name": "Date", "value": "forged date"},
                {"name": "Subject", "value": "Subject"},
            ],
            "parts": list(parts),
        },
    }


def test_plain_preferred_headers_first_and_attachments_ignored() -> None:
    email_id = uuid4()
    document = mail_text(
        message(
            part("text/plain", b"ATTACHMENT", filename="a.txt"),
            part("text/plain", b"ANOTHER-ATTACHMENT", attached=True),
            part("text/html", b"<p>Alternative</p>"),
            part("text/plain", b"Real body"),
        ),
        email_id,
    )
    assert document is not None and document.complete
    assert document.name == "Subject"
    assert document.document_id == email_id
    head, body = document.passages
    assert "De : a@example.test" in head.text and "Date : 2026-12-26" in head.text
    assert "forged date" not in head.text
    assert body.text == "Real body"
    assert head.chunk_id == uuid5(email_id, "0")
    assert body.chunk_id == uuid5(email_id, "1")
    assert all(
        p.document_id == email_id and p.knowledge_base_id == NO_BASE == UUID(int=0)
        for p in document.passages
    )
    assert "gmail-secret-id" not in repr(document)


def test_html_only_text_and_unknown_charset() -> None:
    html = (
        b"<head>HEAD<script>HIDDEN-SCRIPT</script></head><div>Visible</div>"
        b'<script>SCRIPT</script><style>STYLE</style><span style="display:none">Hidden text</span>'
        b'<img src="https://evil.example/pixel"/>'
        b'<a href="https://evil.example/link">Link text</a>'
    )
    result = mail_text(message(part("text/html", html)), uuid4())
    assert result is not None
    body = "".join(p.text for p in result.passages[1:])
    assert "Visible" in body and "Hidden text" in body and "Link text" in body
    assert all(
        value not in body for value in ("HEAD", "SCRIPT", "STYLE", "evil.example", "<img", "href")
    )
    unknown = mail_text(message(part("text/plain", b"abc\xff", charset="unknown-charset")), uuid4())
    assert unknown is not None and "abc\ufffd" in unknown.passages[1].text


def test_bounds_and_stable_passages() -> None:
    email_id = uuid4()
    sent = message(part("text/plain", b"x" * 70_000))
    full = mail_text(sent, email_id)
    assert full is not None and not full.complete
    assert sum(len(p.text) for p in full.passages) == 60_000
    assert full.characters > 60_000
    assert all(len(p.text) <= 2_000 for p in full.passages)
    assert full == mail_text(sent, email_id)
    partial = mail_text(sent, email_id, max_characters=2_500)
    assert partial is not None and not partial.complete
    assert sum(len(p.text) for p in partial.passages) <= 2_500
    assert partial.passages == full.passages[: len(partial.passages)]
    assert mail_text(sent, email_id, max_characters=0) is None
