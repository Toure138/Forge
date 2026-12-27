"""Encryption of the Drive refresh token (spec 006, T012; plan P3; FR-5, FR-6, AC-2, AC-8), and
the access tokens kept in memory (T021; FR-5, FR-8).

The refresh token is stored encrypted by Fernet with `DRIVE_TOKEN_ENCRYPTION_KEY`, kept out of
the database. The ciphertext binds the token to its user (`{"u": user_id, "t": token}`): copied
onto another user's row, it is refused. A ciphertext the key cannot open (key changed, row
corrupted or copied) is one closed error, `UndecryptableToken`: the connection is then « to be
renewed », never an internal error. A missing or invalid key gives no cipher: Drive is not
available, and nothing fails at startup.
"""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path
from typing import get_args

import httpx
import pytest
from cryptography.fernet import Fernet

from app.db import tables
from app.drive.client import DriveError
from app.drive.oauth import AccessToken, DriveOAuth, DrivePurpose
from app.drive.tokens import (
    AccessTokens,
    ConnectionGone,
    ReconnectRequired,
    TokenCipher,
    UndecryptableToken,
)
from app.drive.transport import GoogleOnlyTransport
from tests.conftest import (
    DRIVE_TEST_KEY,
    MIGRATION_TOOL_TABLES,
    live_row_counts,
    read_every_context,
    read_migration_tool_tables,
    settings_for_tests,
    unseen_rows,
)
from tests.db.conftest import set_context
from tests.factories import World
from tests.fakes.clock import FakeClock
from tests.fakes.google import (
    ACCESS_TOKEN_LIFETIME,
    CLIENT_ID,
    CLIENT_SECRET,
    TOKEN_ENDPOINT,
    FakeGoogle,
    GoogleAccount,
    OfflineGrant,
)

CAROLE = uuid.UUID("00000000-0000-4000-8000-00000000c0de")
EVE = uuid.UUID("00000000-0000-4000-8000-0000000000e5")
REFRESH_TOKEN = "1//0refresh-token-of-carole"
EVE_ACCOUNT = GoogleAccount(sub="200000000000000000005", email="eve@acme.example", name="Eve")
CAROLE_ACCOUNT = GoogleAccount(sub="200000000000000000003", email="carole@acme.example", name="C")


def cipher_with(key: str) -> TokenCipher:
    cipher = TokenCipher.from_settings(settings_for_tests(drive_token_encryption_key=key))
    assert cipher is not None
    return cipher


def test_round_trip_with_the_right_key() -> None:
    key = Fernet.generate_key().decode()
    cipher = cipher_with(key)
    ciphertext = cipher.encrypt(CAROLE, REFRESH_TOKEN)
    assert isinstance(ciphertext, bytes)
    # Neither the token nor the user is readable in the stored bytes.
    assert REFRESH_TOKEN.encode() not in ciphertext
    assert b"refresh" not in ciphertext
    assert str(CAROLE).encode() not in ciphertext
    # A fresh initialisation vector each time: two rows never look alike.
    assert cipher.encrypt(CAROLE, REFRESH_TOKEN) != ciphertext
    # The same key, in another process (another cipher object), reads it back.
    assert cipher_with(key).decrypt(CAROLE, ciphertext) == REFRESH_TOKEN
    assert cipher.decrypt(CAROLE, memoryview(ciphertext)) == REFRESH_TOKEN
    # Nothing of the key in the representation of the cipher.
    assert key not in repr(cipher)


def test_mail_purpose() -> None:
    assert tuple(get_args(DrivePurpose)) == tables.DRIVE_AUTHORIZATION_PURPOSE_VALUES
    cipher = cipher_with(Fernet.generate_key().decode())
    purposes: tuple[DrivePurpose, ...] = ("read", "export", "mail")
    for purpose in purposes:
        ciphertext = cipher.encrypt(CAROLE, REFRESH_TOKEN, purpose)
        assert cipher.decrypt(CAROLE, ciphertext, purpose) == REFRESH_TOKEN
        for other in purposes:
            if other != purpose:
                with pytest.raises(UndecryptableToken):
                    cipher.decrypt(CAROLE, ciphertext, other)


def test_other_key_cannot_decrypt() -> None:
    ciphertext = cipher_with(Fernet.generate_key().decode()).encrypt(CAROLE, REFRESH_TOKEN)
    other = cipher_with(Fernet.generate_key().decode())
    with pytest.raises(UndecryptableToken) as caught:
        other.decrypt(CAROLE, ciphertext)
    # A closed error: no token, no key, no library exception chained.
    assert caught.value.args == ()
    assert caught.value.__cause__ is None
    assert caught.value.__suppress_context__
    with pytest.raises(UndecryptableToken):
        other.decrypt(CAROLE, b"not a fernet token")


def test_ciphertext_of_another_user_is_refused() -> None:
    key = Fernet.generate_key()
    cipher = cipher_with(key.decode())
    carole_row = cipher.encrypt(CAROLE, REFRESH_TOKEN)
    # Copied onto Eve's row: the right key, the wrong user.
    with pytest.raises(UndecryptableToken):
        cipher.decrypt(EVE, carole_row)
    # Encrypted with the right key, but not a payload of ours: refused as well.
    fernet = Fernet(key)
    for payload in (
        REFRESH_TOKEN.encode(),
        json.dumps({"t": REFRESH_TOKEN}).encode(),
        json.dumps({"u": str(CAROLE)}).encode(),
        json.dumps({"u": str(CAROLE), "t": ""}).encode(),
        json.dumps({"u": str(CAROLE), "t": 42}).encode(),
        json.dumps([str(CAROLE), REFRESH_TOKEN]).encode(),
        b"\xff\xfe",
    ):
        with pytest.raises(UndecryptableToken):
            cipher.decrypt(CAROLE, fernet.encrypt(payload))
    assert cipher.decrypt(CAROLE, carole_row) == REFRESH_TOKEN


@pytest.mark.parametrize(
    "key",
    [
        pytest.param(None, id="sans_cle"),
        pytest.param("", id="cle_vide"),
        pytest.param("not-a-fernet-key", id="cle_invalide"),
        pytest.param("c2hvcnQ=", id="cle_trop_courte"),
    ],
)
def test_missing_or_invalid_key_gives_no_cipher(key: str | None) -> None:
    settings = settings_for_tests(drive_token_encryption_key=key)
    assert settings.drive_available() is False
    assert TokenCipher.from_settings(settings) is None


# --- access tokens in memory (T021; FR-5, FR-8; plan « Connexion Drive ») ---


@dataclass
class Tokens:
    google: FakeGoogle
    clock: FakeClock
    tokens: AccessTokens
    grant: OfflineGrant

    def refreshes(self) -> int:
        """Token requests with `grant_type=refresh_token` received by the fake Google."""
        return sum(
            1
            for r in self.google.requests
            if str(r.url) == TOKEN_ENDPOINT and b"grant_type=refresh_token" in r.content
        )


@pytest.fixture
async def access_tokens() -> AsyncIterator[Tokens]:
    clock = FakeClock()
    google = FakeGoogle(clock)
    transport = GoogleOnlyTransport(httpx.MockTransport(google.handler))
    settings = settings_for_tests(
        google_client_id=CLIENT_ID,
        google_client_secret=CLIENT_SECRET,
        drive_oauth_redirect_uri="https://testserver/api/drive/callback",
        drive_token_encryption_key=Fernet.generate_key().decode(),
    )
    async with httpx.AsyncClient(transport=transport) as http:
        oauth = DriveOAuth(settings, http, clock)
        yield Tokens(google, clock, AccessTokens(oauth, clock), google.grant(EVE_ACCOUNT))


async def test_access_tokens_live_in_memory_by_connection(access_tokens: Tokens) -> None:
    """An access token is asked of Google once, then reused while it is valid for at least
    5 more minutes; it is renewed below that. It lives in this object only: never in the
    database nor in a file (the class has no store, its `repr` shows no token)."""
    t = access_tokens
    connection = uuid.uuid4()
    first = await t.tokens.get(EVE, connection, t.grant.refresh_token)
    info = t.google.access_token_info(first)
    assert info is not None and info.account == EVE_ACCOUNT
    assert t.refreshes() == 1

    t.clock.advance(seconds=ACCESS_TOKEN_LIFETIME.total_seconds() - 5 * 60 - 1)
    assert await t.tokens.get(EVE, connection, t.grant.refresh_token) == first
    assert t.refreshes() == 1
    t.clock.advance(seconds=2)  # less than 5 minutes left: renewed
    second = await t.tokens.get(EVE, connection, t.grant.refresh_token)
    assert second != first
    assert t.refreshes() == 2

    # Another person has their own token; a first token given at the connection is reused.
    carole_grant = t.google.grant(CAROLE_ACCOUNT)
    carole_connection = uuid.uuid4()
    first_token = await t.tokens.oauth.refresh(carole_grant.refresh_token)  # as at the callback
    t.tokens.remember(CAROLE, carole_connection, first_token)
    refreshes = t.refreshes()
    carole_token = await t.tokens.get(CAROLE, carole_connection, carole_grant.refresh_token)
    assert t.refreshes() == refreshes
    info = t.google.access_token_info(carole_token)
    assert info is not None and info.account == CAROLE_ACCOUNT

    for secret in (first, second, carole_token, t.grant.refresh_token):
        assert secret not in repr(t.tokens)

    t.tokens.forget(EVE)  # disconnection: the token is dropped at once
    assert await t.tokens.get(EVE, connection, t.grant.refresh_token) not in (first, second)


async def test_invalid_grant_means_reconnect_required(access_tokens: Tokens) -> None:
    """FR-8: Google refuses the refresh token (`invalid_grant`): `ReconnectRequired`, and no
    token of that connection is kept; Google unreachable is a `DriveError` (« Drive
    unreachable »), not a reconnection."""
    t = access_tokens
    connection = uuid.uuid4()
    await t.tokens.get(EVE, connection, t.grant.refresh_token)

    t.google.refresh_failure = "network"
    t.clock.advance(seconds=ACCESS_TOKEN_LIFETIME.total_seconds())
    with pytest.raises(DriveError) as unreachable:
        await t.tokens.get(EVE, connection, t.grant.refresh_token)
    assert unreachable.value.category == "network"
    assert not isinstance(unreachable.value, ReconnectRequired)
    t.google.refresh_failure = None

    t.google.revoke_grants_of(EVE_ACCOUNT)
    with pytest.raises(ReconnectRequired):
        await t.tokens.get(EVE, connection, t.grant.refresh_token)
    assert EVE not in t.tokens


async def test_new_connection_id_discards_old_access_tokens(access_tokens: Tokens) -> None:
    """A new connection (renewal, another grant) has a new `connection_id`: the access token of
    the old one is never served for it, even if still valid."""
    t = access_tokens
    old_connection = uuid.uuid4()
    old = await t.tokens.get(EVE, old_connection, t.grant.refresh_token)
    new_grant = t.google.grant(EVE_ACCOUNT)
    new = await t.tokens.get(EVE, uuid.uuid4(), new_grant.refresh_token)
    assert new != old
    info = t.google.access_token_info(new)
    assert info is not None and info.refresh_token == new_grant.refresh_token
    # Back with the old connection id (a stale reader): no token of the new one either.
    again = await t.tokens.get(EVE, old_connection, t.grant.refresh_token)
    assert again not in (old, new)


@dataclass
class SlowRefresh:
    """`DriveOAuth.refresh`, whose answer is held back until `resume` is set."""

    started: asyncio.Event
    resume: asyncio.Event


@pytest.fixture
def slow_refresh(access_tokens: Tokens, monkeypatch: pytest.MonkeyPatch) -> SlowRefresh:
    slow = SlowRefresh(asyncio.Event(), asyncio.Event())
    real = access_tokens.tokens.oauth.refresh

    async def refresh(refresh_token: str) -> AccessToken:
        access = await real(refresh_token)  # Google answered: the token exists
        slow.started.set()
        await slow.resume.wait()
        return access

    monkeypatch.setattr(access_tokens.tokens.oauth, "refresh", refresh)
    return slow


async def test_disconnection_during_a_refresh_keeps_no_token(
    access_tokens: Tokens, slow_refresh: SlowRefresh
) -> None:
    """FR-9 (T025): the person disconnects while a request of theirs waits for a new access
    token: the token that arrives afterwards is neither given nor put back in memory."""
    t, connection = access_tokens, uuid.uuid4()
    request = asyncio.create_task(t.tokens.get(EVE, connection, t.grant.refresh_token))
    await slow_refresh.started.wait()

    t.tokens.disconnect(EVE, connection)
    slow_refresh.resume.set()

    with pytest.raises(ConnectionGone) as gone:
        await request
    assert gone.value.args == ()
    assert EVE not in t.tokens


async def test_late_refresh_of_an_old_connection_leaves_the_new_one(
    access_tokens: Tokens, slow_refresh: SlowRefresh
) -> None:
    """Disconnected then connected again during the same refresh: the late token of the old
    connection does not take the place of the new one's."""
    t, old, new = access_tokens, uuid.uuid4(), uuid.uuid4()
    request = asyncio.create_task(t.tokens.get(EVE, old, t.grant.refresh_token))
    await slow_refresh.started.wait()
    t.tokens.disconnect(EVE, old)
    first = AccessToken("first-token-of-the-new-connection", t.clock.now() + ACCESS_TOKEN_LIFETIME)
    t.tokens.remember(EVE, new, first)
    slow_refresh.resume.set()

    with pytest.raises(ConnectionGone):
        await request
    assert await t.tokens.get(EVE, new, "unused") == first.token
    assert t.refreshes() == 1


async def test_disconnected_connection_never_gets_a_token_again(access_tokens: Tokens) -> None:
    """A reader that still holds the row read just before the disconnection, and the callback that
    has just written it: nothing is asked of Google, nothing is kept."""
    t, connection = access_tokens, uuid.uuid4()
    token = await t.tokens.get(EVE, connection, t.grant.refresh_token)
    t.tokens.disconnect(EVE, connection)
    assert EVE not in t.tokens

    t.tokens.remember(EVE, connection, AccessToken(token, t.clock.now() + ACCESS_TOKEN_LIFETIME))
    assert EVE not in t.tokens
    with pytest.raises(ConnectionGone):
        await t.tokens.get(EVE, connection, t.grant.refresh_token)
    assert t.refreshes() == 1


# --- AC-2: nothing in clear in what the platform stores (T026; RP1) ---


def test_refresh_token_is_never_stored_in_clear(
    drive_world: World, fake_google: FakeGoogle, tmp_path: Path
) -> None:
    """AC-2 (FR-5): after Carole connected her Drive, the refresh token, the access and ID
    tokens, the code and the verifier are in no row of any table, nor in any data file.

    No role bypasses RLS (decision of 2026-12-16): every table is read under each person and
    organization, as `forge_app` then `forge_worker`, and Postgres's own counts of live rows prove
    that no row was missed. With the right key, the connection works; with another, the token
    cannot be read."""
    world = drive_world
    # Rows visible in some contexts only: to one person, to one organization, to the worker.
    stored = world.indexed_document(world.contrats, ["Clause de résiliation"], name="Contrat.pdf")
    original = world.original(stored)
    world.document(world.ventes, "Tarifs.pdf")
    world.add_invitation(world.globex, "invitee@example.com", "member", world.gina)
    eve = world.client_as(world.eve, world.acme, replies=["Bonjour"])
    said = eve.post("/api/agents/assistant/invoke", json={"message": "Bonjour"})
    assert said.status_code == 200, said.text
    alice = world.client_as(world.alice, world.acme)
    assert alice.post("/api/drive/authorizations").status_code == 204  # still in progress
    world.connect_drive(world.gina)

    carole = world.client_as(world.carole, world.acme)
    assert carole.post("/api/drive/authorizations").status_code == 204
    sent = carole.get("/api/drive/authorize", follow_redirects=False)
    consent = fake_google.consent(sent.headers["location"], world.google_account(world.carole))
    back = carole.get("/api/drive/callback", params=consent, follow_redirects=False)
    assert back.headers["location"].endswith("/?drive=connected")
    refresh_token = fake_google.issued_refresh_tokens[-1]
    # With the right key, another process reads Carole's Drive from what is stored.
    other_process = world.client_as(world.carole, world.acme)
    folders = other_process.get("/api/drive/folders", params={"location": "my_drive"})
    assert [f["name"] for f in folders.json()["folders"]] == ["Contrats partagés", "Privé"]
    secrets = fake_google.issued_secrets()
    assert refresh_token in secrets and len(secrets) == 7

    world.close()  # the applications' sessions end: Postgres's counts are final
    people: list[tuple[uuid.UUID | None, str | None]] = [(None, None)]
    people += [(p.id, p.email) for p in world.people.values()]
    contexts = [
        (user_id, email, organization_id)
        for user_id, email in people
        for organization_id in (None, *world.organizations.values())
    ]
    rows = read_every_context(contexts)
    live = live_row_counts(world.conn)

    # Coverage: every live row of every table was read, Alembic's own table by its owner.
    assert set(rows) == set(tables.metadata.tables)
    assert set(live) - set(rows) == MIGRATION_TOOL_TABLES
    rows |= read_migration_tool_tables()
    assert unseen_rows(rows, live) == {}
    for name in ("drive_connections", "conversations", "checkpoints", "chunks", "ingestion_jobs"):
        assert live[name] > 0, name
    # The proof itself, seen red: without Gina nor Globex, rows are missed and it is noticed.
    partial = read_every_context([c for c in contexts if c[0] == world.carole.id])
    assert {"drive_connections", "conversations", "drive_authorization_requests"} <= set(
        unseen_rows(partial, live)
    )

    everything = "\n".join(text for table in rows.values() for text in table.values())
    for secret in secrets:
        assert secret not in everything
        assert secret.encode().hex() not in everything  # a `bytea` column, read in hexadecimal
    # The search does find what is stored: the ciphertext, which another key cannot open.
    set_context(world.conn, user=world.carole.id)
    (ciphertext,) = world.conn.execute(
        "SELECT refresh_token_ciphertext FROM drive_connections"
    ).fetchone() or (b"",)
    world.conn.commit()
    assert bytes(ciphertext).hex() in everything
    assert cipher_with(DRIVE_TEST_KEY).decrypt(world.carole.id, ciphertext) == refresh_token
    with pytest.raises(UndecryptableToken):
        cipher_with(Fernet.generate_key().decode()).decrypt(world.carole.id, ciphertext)

    files = [path for path in tmp_path.rglob("*") if path.is_file()]
    assert original in files
    for path in files:
        content = path.read_bytes()
        assert [s for s in secrets if s.encode() in content] == [], path
