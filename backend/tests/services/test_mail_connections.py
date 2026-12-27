"""Personal mail grants are independent of Drive and export grants (spec 023, T007)."""

from collections.abc import AsyncIterator

import pytest

from app.auth.provider import code_challenge_s256, new_code_verifier
from app.drive.oauth import GMAIL_READONLY_SCOPE
from app.drive.tokens import ReconnectRequired, UndecryptableToken
from app.services import drive_export_connections, mail_connections
from app.services.drive_connections import PendingAuthorization
from app.services.mail_connections import MailConnections
from tests.conftest import RequestDbFactory, create_test_engine, drive_test_settings
from tests.db.conftest import NOW
from tests.fakes.clock import FakeClock
from tests.fakes.google import USERINFO_EMAIL
from tests.services.test_drive_export_connections import Setup, export_grant, give
from tests.services.test_drive_export_connections import setup as setup


@pytest.fixture
async def mail(setup: Setup) -> AsyncIterator[MailConnections]:
    engine = create_test_engine()
    try:
        yield MailConnections(engine, drive_test_settings(), setup.drive.oauth, FakeClock(NOW))
    finally:
        await engine.dispose()


async def authorize(setup: Setup, mail: MailConnections) -> None:
    verifier = new_code_verifier()
    pending = PendingAuthorization("state", "nonce", verifier, "mail")
    url = await mail.oauth.consent_url(
        state=pending.state,
        nonce=pending.nonce,
        code_challenge=code_challenge_s256(verifier),
        login_hint=setup.account.email,
        purpose="mail",
    )
    code = setup.google.authorize(url, setup.account)
    assert (
        await mail.complete(setup.principal, pending, code=code, google_sub=setup.account.sub)
        == "connected"
    )


async def test_replace_read_and_renew_mail(
    setup: Setup,
    mail: MailConnections,
    request_db_factory: RequestDbFactory,
) -> None:
    user = setup.principal
    async with request_db_factory() as db:
        await db.set_user(user.user_id, user.email_normalized)
        assert await mail_connections.read_mine(db) is None
    assert mail_connections.view(None, can_connect=True, available=True).status == "none"
    await authorize(setup, mail)
    async with request_db_factory() as db:
        await db.set_user(user.user_id, user.email_normalized)
        first = await mail_connections.read_mine(db)
    assert first is not None
    assert mail_connections.view(first, can_connect=True, available=True).status == "active"
    assert user.user_id in mail.tokens
    assert await mail.refresh_token(user, first) == setup.cipher.decrypt(
        user.user_id, first.refresh_token_ciphertext, "mail"
    )
    with pytest.raises(UndecryptableToken):
        setup.cipher.decrypt(user.user_id, first.refresh_token_ciphertext, "export")
    await authorize(setup, mail)
    async with request_db_factory() as db:
        await db.set_user(user.user_id, user.email_normalized)
        current = await mail_connections.read_mine(db)
        assert current is not None and current.connection_id != first.connection_id
        assert not await mail_connections.mark_reconnect_required(db, first.connection_id, now=NOW)
    await mail.to_be_renewed(user, current)
    async with request_db_factory() as db:
        await db.set_user(user.user_id, user.email_normalized)
        renewed = await mail_connections.read_mine(db)
    assert renewed is not None and renewed.status == "reconnect_required"
    with pytest.raises(ReconnectRequired):
        await mail.refresh_token(user, renewed)


async def test_remove_mail_revokes_only_mail_and_survives_failure(
    setup: Setup,
    mail: MailConnections,
    request_db_factory: RequestDbFactory,
) -> None:
    exported = await give(setup, request_db_factory)
    user = setup.principal
    await authorize(setup, mail)
    async with request_db_factory() as db:
        await db.set_user(user.user_id, user.email_normalized)
        connection = await mail_connections.read_mine(db)
        assert connection is not None
        token = setup.cipher.decrypt(user.user_id, connection.refresh_token_ciphertext, "mail")
        assert await mail.remove(db, user)
    assert setup.google.revoked_tokens == [token]
    assert user.user_id not in mail.tokens
    async with request_db_factory() as db:
        await db.set_user(user.user_id, user.email_normalized)
        assert await mail_connections.read_mine(db) is None
        assert await drive_export_connections.read_mine(db) == exported
    await authorize(setup, mail)
    setup.google.revoke_failure = "network"
    async with request_db_factory() as db:
        await db.set_user(user.user_id, user.email_normalized)
        assert not await mail.remove(db, user)
    assert user.user_id not in mail.tokens
    async with request_db_factory() as db:
        await db.set_user(user.user_id, user.email_normalized)
        assert await mail_connections.read_mine(db) is None
        assert await drive_export_connections.read_mine(db) == exported


async def test_wrong_ciphertext_is_marked_for_renewal(
    setup: Setup,
    mail: MailConnections,
    request_db_factory: RequestDbFactory,
) -> None:
    user = setup.principal
    grant = export_grant(setup, ("openid", USERINFO_EMAIL, GMAIL_READONLY_SCOPE))
    ciphertext = setup.cipher.encrypt(user.user_id, grant.refresh_token, "export")
    async with request_db_factory() as db:
        await db.set_user(user.user_id, user.email_normalized)
        await mail_connections.replace(db, grant, ciphertext, now=NOW)
        connection = await mail_connections.read_mine(db)
    assert connection is not None
    with pytest.raises(ReconnectRequired):
        await mail.refresh_token(user, connection)
    async with request_db_factory() as db:
        await db.set_user(user.user_id, user.email_normalized)
        renewed = await mail_connections.read_mine(db)
    assert renewed is not None and renewed.status == "reconnect_required"
    assert setup.google.requests == []
