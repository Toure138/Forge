"""The authorization to send a result to Google (spec 022, T009; plan P2; FR-19, FR-20, FR-22,
FR-26, AC-12).

A copy of the Drive connection of 006, in its own table and never mixed with it: read, replace,
remove (revoked at Google), mark « to be renewed ». The refresh token is stored encrypted with its
purpose: a ciphertext of the Drive connection does not open here, and conversely.
"""

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import timedelta

import httpx
import psycopg
import pytest

from app.auth.dependencies import Principal
from app.drive.oauth import DriveGrant
from app.drive.tokens import ReconnectRequired, TokenCipher, UndecryptableToken
from app.drive.transport import GoogleOnlyTransport
from app.schemas.drive import DriveExportConnection
from app.services import drive_connections, drive_export_connections
from app.services.drive_connections import DriveConnections
from app.services.drive_export_connections import DriveExportConnections
from tests.conftest import RequestDbFactory, create_test_engine, drive_test_settings
from tests.db.conftest import NOW, insert_user
from tests.fakes.clock import FakeClock
from tests.fakes.google import DRIVE_READONLY, USERINFO_EMAIL, FakeGoogle, GoogleAccount

DRIVE_FILE = "https://www.googleapis.com/auth/drive.file"
EXPORT_SCOPES = ("openid", USERINFO_EMAIL, DRIVE_FILE)


@dataclass
class Setup:
    google: FakeGoogle
    exports: DriveExportConnections
    drive: DriveConnections
    principal: Principal
    account: GoogleAccount
    cipher: TokenCipher


@pytest.fixture
async def setup(
    request_db_factory: RequestDbFactory, pg_app: psycopg.Connection
) -> AsyncIterator[Setup]:
    user_id = insert_user(pg_app, "Carole", "carole@acme.example")
    pg_app.commit()
    principal = Principal(
        user_id=user_id,
        email="carole@acme.example",
        email_normalized="carole@acme.example",
        name="Carole",
        picture_url=None,
        csrf_token="csrf",
        session_token_hash=b"session",
    )
    account = GoogleAccount(sub=f"sub-{user_id}", email="carole@acme.example", name="Carole")
    clock = FakeClock(NOW)
    google = FakeGoogle(clock)
    settings = drive_test_settings()
    cipher = TokenCipher.from_settings(settings)
    assert cipher is not None
    engine = create_test_engine()
    transport = GoogleOnlyTransport(httpx.MockTransport(google.handler))
    async with httpx.AsyncClient(transport=transport) as http:
        drive = DriveConnections(engine, settings, http, clock)
        yield Setup(
            google,
            DriveExportConnections(engine, settings, drive.oauth, clock),
            drive,
            principal,
            account,
            cipher,
        )
    await engine.dispose()


def export_grant(setup: Setup, scopes: tuple[str, ...] = EXPORT_SCOPES) -> DriveGrant:
    """A grant of the fake Google (export by default), as `exchange_code` would return it."""
    offline = setup.google.grant(setup.account, scopes)
    return DriveGrant(
        google_sub=setup.account.sub,
        google_email=setup.account.email,
        scopes=offline.scopes,
        refresh_token=offline.refresh_token,
        access_token=setup.google.issue_access_token(offline),
        access_expires_at=NOW + timedelta(hours=1),
    )


async def give(
    setup: Setup, factory: RequestDbFactory
) -> drive_export_connections.ExportConnection:
    grant = export_grant(setup)
    ciphertext = setup.cipher.encrypt(setup.principal.user_id, grant.refresh_token, "export")
    async with factory() as db:
        await db.set_user(setup.principal.user_id, setup.principal.email_normalized)
        await drive_export_connections.replace(db, grant, ciphertext, now=NOW)
        mine = await drive_export_connections.read_mine(db)
    assert mine is not None
    return mine


async def test_replace_read_and_mark(setup: Setup, request_db_factory: RequestDbFactory) -> None:
    """FR-19, FR-22: none, then active with its address; a new grant replaces it with a new
    generation; « to be renewed » once, for this generation only. The database says `connected`,
    the API `active`."""
    user = setup.principal
    async with request_db_factory() as db:
        await db.set_user(user.user_id, user.email_normalized)
        assert await drive_export_connections.read_mine(db) is None
    assert drive_export_connections.view(None) == DriveExportConnection(
        status="none", google_email=None
    )

    first = await give(setup, request_db_factory)
    second = await give(setup, request_db_factory)
    assert second.connection_id != first.connection_id
    assert (second.status, second.google_email) == ("connected", setup.account.email)
    assert drive_export_connections.view(second).model_dump() == {
        "status": "active",
        "google_email": setup.account.email,
    }

    async with request_db_factory() as db:
        await db.set_user(user.user_id, user.email_normalized)
        mark = drive_export_connections.mark_reconnect_required
        assert not await mark(db, first.connection_id, now=NOW)  # an old generation
        assert await mark(db, second.connection_id, now=NOW)
        assert not await mark(db, second.connection_id, now=NOW)  # already
        mine = await drive_export_connections.read_mine(db)
    assert mine is not None
    assert drive_export_connections.view(mine).status == "reconnect_required"


async def test_remove_revokes_at_google_and_leaves_the_drive_connection(
    setup: Setup, request_db_factory: RequestDbFactory
) -> None:
    """FR-19, FR-20, AC-12: removing the authorization to send deletes it and revokes its token at
    Google; the Drive connection stays. Google unreachable: removed here all the same, and said."""
    user = setup.principal
    read_grant = export_grant(setup, ("openid", USERINFO_EMAIL, DRIVE_READONLY))
    read_ciphertext = setup.cipher.encrypt(user.user_id, read_grant.refresh_token)
    async with request_db_factory() as db:
        await db.set_user(user.user_id, user.email_normalized)
        await drive_connections._replace(db, read_grant, read_ciphertext, NOW)
    exported = await give(setup, request_db_factory)
    refresh_token = setup.cipher.decrypt(user.user_id, exported.refresh_token_ciphertext, "export")

    async with request_db_factory() as db:
        await db.set_user(user.user_id, user.email_normalized)
        assert await setup.exports.remove(db, user) is True
    assert setup.google.revoked_tokens == [refresh_token]
    async with request_db_factory() as db:
        await db.set_user(user.user_id, user.email_normalized)
        assert await drive_export_connections.read_mine(db) is None
        assert await drive_connections.read_mine(db) is not None
        assert await setup.exports.remove(db, user) is True  # nothing left: nothing to do
    assert setup.google.revocation_requests == [refresh_token]

    await give(setup, request_db_factory)
    setup.google.revoke_failure = "network"
    async with request_db_factory() as db:
        await db.set_user(user.user_id, user.email_normalized)
        assert await setup.exports.remove(db, user) is False
    async with request_db_factory() as db:
        await db.set_user(user.user_id, user.email_normalized)
        assert await drive_export_connections.read_mine(db) is None


async def test_ciphertexts_do_not_cross(setup: Setup, request_db_factory: RequestDbFactory) -> None:
    """FR-19, FR-26: a ciphertext carries its purpose; a Drive connection's does not open as an
    authorization to send, nor the reverse. Used here, the authorization becomes « to be
    renewed » and gives no token."""
    user_id = setup.principal.user_id
    cipher = setup.cipher
    read = cipher.encrypt(user_id, "1//read-token")
    export = cipher.encrypt(user_id, "1//export-token", "export")
    assert cipher.decrypt(user_id, read) == "1//read-token"
    assert cipher.decrypt(user_id, export, "export") == "1//export-token"
    with pytest.raises(UndecryptableToken):
        cipher.decrypt(user_id, export)
    with pytest.raises(UndecryptableToken):
        cipher.decrypt(user_id, read, "export")
    with pytest.raises(UndecryptableToken):
        cipher.decrypt(uuid.uuid4(), export, "export")

    grant = export_grant(setup)
    async with request_db_factory() as db:
        await db.set_user(user_id, setup.principal.email_normalized)
        await drive_export_connections.replace(db, grant, read, now=NOW)  # a 006 ciphertext
        mine = await drive_export_connections.read_mine(db)
    assert mine is not None
    with pytest.raises(ReconnectRequired):
        await setup.exports.refresh_token(setup.principal, mine)
    async with request_db_factory() as db:
        await db.set_user(user_id, setup.principal.email_normalized)
        again = await drive_export_connections.read_mine(db)
    assert again is not None and again.status == "reconnect_required"
    assert setup.google.requests == []
    assert DRIVE_READONLY not in grant.scopes
