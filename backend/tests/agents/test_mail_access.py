"""MailAccess only reads approved references and keeps segment passages."""

from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from app.auth.dependencies import Principal
from app.core.clock import SystemClock
from app.core.mail_refs import MailRefs
from app.drive.gmail import GmailClient, GmailResult
from app.services.google_grants import GrantConnection
from app.services.mail_access import MailAccess
from app.services.mail_connections import MailConnections
from app.services.personal_access import FoundItem, SourceUnavailable


@pytest.fixture
def access():
    principal = Principal(uuid4(), "a@example.test", "a@example.test", "A", None)
    run = uuid4()
    keys = MailRefs(b"a" * 32, b"b" * 32)
    gmail_id = "mail-private"
    email_id = keys.email_id(run, gmail_id)
    email = FoundItem(email_id, keys.seal_ref(principal.user_id, run, gmail_id))
    grants = MagicMock(spec=MailConnections)
    grants.available = True
    grants.current = AsyncMock(
        return_value=GrantConnection(uuid4(), "a@example.test", "connected", b"")
    )
    grants.refresh_token = AsyncMock(return_value="refresh")
    grants.tokens = MagicMock()
    grants.tokens.get = AsyncMock(return_value="access")
    gmail = MagicMock(spec=GmailClient)
    source = MailAccess(principal, run, [email], grants, gmail, keys, SystemClock())
    return source, email_id, gmail, grants


def message():
    return {
        "id": "mail-private",
        "internalDate": str(int(datetime.now(UTC).timestamp() * 1000)),
        "payload": {"mimeType": "text/plain", "body": {"data": "aGVsbG8"}},
    }


async def test_read_and_segment_cache(access):
    source, email_id, gmail, _ = access
    gmail.message.return_value = GmailResult("found", message())
    assert await source.read(uuid4(), max_characters=60000) is None
    text = await source.read(email_id, max_characters=60000)
    assert text is not None
    ids = [p.chunk_id for p in text.passages]
    assert await source.still_citable(ids) == set(ids)
    assert await source.passages(ids) == text.passages
    gmail.message.assert_awaited_once_with("access", "mail-private")


@pytest.mark.parametrize(("outcome", "attempts"), [("unreachable", 2), ("gone", 1)])
async def test_unread(access, outcome, attempts):
    source, email_id, gmail, _ = access
    gmail.message.return_value = GmailResult(outcome)
    assert await source.read(email_id, max_characters=60000) is None
    assert gmail.message.await_count == attempts


async def test_refused_requires_reconnect(access):
    source, email_id, gmail, grants = access
    gmail.message.return_value = GmailResult("refused")
    with pytest.raises(SourceUnavailable, match="mail_not_authorized"):
        await source.read(email_id, max_characters=60000)
    grants.to_be_renewed.assert_awaited_once()


async def test_expired_access_token_renews(access):
    source, email_id, gmail, grants = access
    gmail.message.side_effect = [
        GmailResult("refused", token_refused=True),
        GmailResult("found", message()),
    ]
    assert await source.read(email_id, max_characters=60000) is not None
    assert grants.tokens.get.await_count == 2
    grants.to_be_renewed.assert_not_awaited()
