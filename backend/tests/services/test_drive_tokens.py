"""Encryption of the Drive refresh token (spec 006, T012; plan P3; FR-5, FR-6, AC-2, AC-8), and
the access tokens kept in memory (T021; FR-5, FR-8).

The refresh token is stored encrypted by Fernet with `DRIVE_TOKEN_ENCRYPTION_KEY`, kept out of
the database. The ciphertext binds the token to its user (`{"u": user_id, "t": token}`): copied
onto another user's row, it is refused. A ciphertext the key cannot open (key changed, row
corrupted or copied) is one closed error, `UndecryptableToken`: the connection is then « to be
renewed », never an internal error. A missing or invalid key gives no cipher: Drive is not
available, and nothing fails at startup.
"""

import json
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass

import httpx
import pytest
from cryptography.fernet import Fernet

from app.drive.client import DriveError
from app.drive.oauth import DriveOAuth
from app.drive.tokens import AccessTokens, ReconnectRequired, TokenCipher, UndecryptableToken
from app.drive.transport import GoogleOnlyTransport
from tests.conftest import settings_for_tests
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
