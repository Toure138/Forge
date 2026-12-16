"""Encryption of the Drive refresh token (spec 006, plan P3; FR-5, FR-6, AC-2, AC-8).

The refresh token of a Drive connection is stored only encrypted, by Fernet (AES-128-CBC and
HMAC-SHA256, `cryptography`) with `DRIVE_TOKEN_ENCRYPTION_KEY`, which lives in `.env` and never in
the database: a copy of the database alone gives nothing. The encrypted payload is
`{"u": user_id, "t": refresh_token}`: a ciphertext copied onto another user's row is refused when
decrypted. The access tokens are never encrypted nor written: they stay in memory
(`AccessTokens`, T021).
"""

import asyncio
import json
from dataclasses import dataclass, field
from datetime import timedelta
from typing import TYPE_CHECKING, Final, Self
from uuid import UUID

from cryptography.fernet import Fernet, InvalidToken

from app.core.clock import Clock
from app.drive.oauth import AccessToken, InvalidGrant

if TYPE_CHECKING:
    from app.core.config import Settings
    from app.drive.oauth import DriveOAuth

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


# --- access tokens in memory (T021; FR-5, FR-8; plan « Connexion Drive ») ---

MIN_VALIDITY: Final = timedelta(minutes=5)


class ReconnectRequired(Exception):
    """Google refused the connection's refresh token (`invalid_grant`): the connection is « to be
    renewed » (FR-8). Closed: it carries nothing."""

    def __init__(self) -> None:
        super().__init__()


@dataclass(frozen=True)
class _Held:
    connection_id: UUID
    access: AccessToken = field(repr=False)


class AccessTokens:
    """The access tokens of the Drive connections, in this process's memory only: never in the
    database nor in a file (P3). One per user, tied to the `connection_id` it was obtained for:
    a new connection (renewal, another grant) never gets the token of the old one. A token is
    served while it stays valid at least `MIN_VALIDITY` more (injected clock), and renewed
    otherwise. Google unreachable is the `DriveError` of `DriveOAuth.refresh` (« Drive
    unreachable »); `invalid_grant` is `ReconnectRequired`, and the token is dropped."""

    def __init__(self, oauth: "DriveOAuth", clock: Clock) -> None:
        self.oauth = oauth
        self._clock = clock
        self._held: dict[UUID, _Held] = {}
        self._locks: dict[UUID, asyncio.Lock] = {}

    def __repr__(self) -> str:
        return f"{type(self).__name__}(<{len(self._held)} tokens hidden>)"

    def __contains__(self, user_id: object) -> bool:
        return user_id in self._held

    def remember(self, user_id: UUID, connection_id: UUID, access: AccessToken) -> None:
        """Keep the first access token of a new connection (given at the exchange)."""
        self._held[user_id] = _Held(connection_id, access)

    def forget(self, user_id: UUID) -> None:
        """Drop the user's token (disconnection, connection « to be renewed »)."""
        self._held.pop(user_id, None)

    def _usable(self, user_id: UUID, connection_id: UUID) -> str | None:
        held = self._held.get(user_id)
        if held is None:
            return None
        if held.connection_id != connection_id:
            self.forget(user_id)
            return None
        if held.access.expires_at - self._clock.now() < MIN_VALIDITY:
            return None
        return held.access.token

    async def get(self, user_id: UUID, connection_id: UUID, refresh_token: str) -> str:
        """A valid access token of the connection `connection_id` of `user_id`, renewed with
        `refresh_token` when needed."""
        token = self._usable(user_id, connection_id)
        if token is not None:
            return token
        lock = self._locks.setdefault(user_id, asyncio.Lock())
        async with lock:
            token = self._usable(user_id, connection_id)  # renewed meanwhile by another task
            if token is not None:
                return token
            try:
                access = await self.oauth.refresh(refresh_token)
            except InvalidGrant:
                self.forget(user_id)
                raise ReconnectRequired() from None
            self.remember(user_id, connection_id, access)
            return access.token
