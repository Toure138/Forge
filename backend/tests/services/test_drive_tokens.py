"""Encryption of the Drive refresh token (spec 006, T012; plan P3; FR-5, FR-6, AC-2, AC-8).

The refresh token is stored encrypted by Fernet with `DRIVE_TOKEN_ENCRYPTION_KEY`, kept out of
the database. The ciphertext binds the token to its user (`{"u": user_id, "t": token}`): copied
onto another user's row, it is refused. A ciphertext the key cannot open (key changed, row
corrupted or copied) is one closed error, `UndecryptableToken`: the connection is then « to be
renewed », never an internal error. A missing or invalid key gives no cipher: Drive is not
available, and nothing fails at startup.
"""

import json
import uuid

import pytest
from cryptography.fernet import Fernet

from app.drive.tokens import TokenCipher, UndecryptableToken
from tests.conftest import settings_for_tests

CAROLE = uuid.UUID("00000000-0000-4000-8000-00000000c0de")
EVE = uuid.UUID("00000000-0000-4000-8000-0000000000e5")
REFRESH_TOKEN = "1//0refresh-token-of-carole"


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
