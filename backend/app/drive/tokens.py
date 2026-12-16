"""Encryption of the Drive refresh token (spec 006, plan P3; FR-5, FR-6, AC-2, AC-8).

The refresh token of a Drive connection is stored only encrypted, by Fernet (AES-128-CBC and
HMAC-SHA256, `cryptography`) with `DRIVE_TOKEN_ENCRYPTION_KEY`, which lives in `.env` and never in
the database: a copy of the database alone gives nothing. The encrypted payload is
`{"u": user_id, "t": refresh_token}`: a ciphertext copied onto another user's row is refused when
decrypted. The access tokens are never encrypted nor written: they stay in memory (`oauth.py`).
"""

import json
from typing import TYPE_CHECKING, Final, Self
from uuid import UUID

from cryptography.fernet import Fernet, InvalidToken

if TYPE_CHECKING:
    from app.core.config import Settings

_USER: Final = "u"
_TOKEN: Final = "t"


class UndecryptableToken(Exception):
    """The stored refresh token cannot be used: the key changed, or the row was corrupted or
    copied from another user. Closed: it carries nothing (neither the token, the key nor the
    library's error); the connection is then « to be renewed » (AC-8)."""

    def __init__(self) -> None:
        super().__init__()


class TokenCipher:
    """Encrypts and decrypts refresh tokens with the installation's key. Its representation
    shows nothing of the key."""

    __slots__ = ("_fernet",)

    def __init__(self, fernet: Fernet) -> None:
        self._fernet = fernet

    @classmethod
    def from_settings(cls, settings: "Settings") -> Self | None:
        """The cipher of `DRIVE_TOKEN_ENCRYPTION_KEY`, or None when the key is missing or is not
        a Fernet key: Drive is then not available (FR-6), and nothing is raised."""
        key = settings.drive_token_encryption_key
        if key is None:
            return None
        try:
            return cls(Fernet(key.get_secret_value()))
        except ValueError:  # not 32 url-safe base64-encoded bytes (binascii.Error included)
            return None

    def __repr__(self) -> str:
        return f"{type(self).__name__}(<key hidden>)"

    def encrypt(self, user_id: UUID, refresh_token: str) -> bytes:
        payload = json.dumps({_USER: str(user_id), _TOKEN: refresh_token}, separators=(",", ":"))
        return self._fernet.encrypt(payload.encode("utf-8"))

    def decrypt(self, user_id: UUID, ciphertext: bytes | memoryview) -> str:
        """The refresh token of `user_id`, or `UndecryptableToken` if the key cannot open the
        ciphertext or if it belongs to someone else."""
        try:
            payload = json.loads(self._fernet.decrypt(bytes(ciphertext)).decode("utf-8"))
        except (InvalidToken, ValueError):  # UnicodeDecodeError and JSONDecodeError included
            raise UndecryptableToken from None
        if not isinstance(payload, dict) or payload.get(_USER) != str(user_id):
            raise UndecryptableToken
        token = payload.get(_TOKEN)
        if not isinstance(token, str) or not token:
            raise UndecryptableToken
        return token
