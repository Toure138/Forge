"""MCP secrets, encrypted with a domain-specific key and bound to the server row (P5); and the
passwords of the databases (spec 052, FR-5), likewise with a key of their own; and what connects a
person to a server (spec 056, ADR-0044)."""

import base64
import json
from datetime import datetime
from typing import ClassVar, Self
from uuid import UUID

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from pydantic import ConfigDict, SecretStr, TypeAdapter

from app.core.config import Settings
from app.schemas.data_sources import Password
from app.schemas.tool_servers import SecretInput
from app.tool_servers.oauth import Tokens

SECRET_INFO = b"forge/tool-server-secret/v1"
SECRET_VALIDATOR: TypeAdapter[SecretStr] = TypeAdapter(
    SecretInput, config=ConfigDict(hide_input_in_errors=True)
)


class UndecryptableSecret(Exception):
    """The encrypted value cannot be used; no key, secret or ciphertext in the error."""

    def __init__(self) -> None:
        super().__init__("Tool server secret is unavailable.")


def _derived(settings: Settings, info: bytes) -> Fernet | None:
    """A key of its own for each use, from that of the installation; None without a valid one."""
    secret = settings.drive_token_encryption_key
    if secret is None:
        return None
    material = secret.get_secret_value()
    try:
        Fernet(material)
        raw = base64.urlsafe_b64decode(material)
    except (ValueError, TypeError):
        return None
    hkdf = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=info)
    return Fernet(base64.urlsafe_b64encode(hkdf.derive(raw)))


class SecretCipher:
    __slots__ = ("_fernet",)
    info: ClassVar[bytes] = SECRET_INFO
    accepted: ClassVar[TypeAdapter[SecretStr]] = SECRET_VALIDATOR

    def __init__(self, fernet: Fernet) -> None:
        self._fernet = fernet

    @classmethod
    def from_settings(cls, settings: Settings) -> Self | None:
        derived = _derived(settings, cls.info)
        return None if derived is None else cls(derived)

    def __repr__(self) -> str:
        return f"{type(self).__name__}(<key hidden>)"

    def encrypt(self, organization_id: UUID, server_id: UUID, secret: SecretStr) -> bytes:
        value = self.accepted.validate_python(secret).get_secret_value()
        data = json.dumps({"o": str(organization_id), "s": str(server_id), "t": value})
        return self._fernet.encrypt(data.encode("utf-8"))

    def decrypt(
        self, organization_id: UUID, server_id: UUID, ciphertext: bytes | memoryview
    ) -> SecretStr:
        try:
            payload = json.loads(self._fernet.decrypt(bytes(ciphertext)))
            if (
                not isinstance(payload, dict)
                or payload.get("o") != str(organization_id)
                or payload.get("s") != str(server_id)
                or not isinstance(payload.get("t"), str)
            ):
                raise UndecryptableSecret()
            return self.accepted.validate_python(payload["t"])
        except (InvalidToken, ValueError, TypeError, RecursionError):
            raise UndecryptableSecret() from None


class DatabasePasswordCipher(SecretCipher):
    """Bound to the row of its data source: moved to another one, it opens nothing."""

    __slots__ = ()
    info = b"forge/database-password/v1"
    accepted = TypeAdapter(Password, config=ConfigDict(hide_input_in_errors=True))


class AppSecretCipher(SecretCipher):
    """The secret of the application declared at a publisher, bound to its server."""

    __slots__ = ()
    info = b"forge/tool-server-app/v1"


class TokensCipher:
    """The tokens of a person, bound to their connection: on another row, they open nothing."""

    __slots__ = ("_fernet",)
    info: ClassVar[bytes] = b"forge/tool-server-tokens/v1"

    def __init__(self, fernet: Fernet) -> None:
        self._fernet = fernet

    @classmethod
    def from_settings(cls, settings: Settings) -> Self | None:
        derived = _derived(settings, cls.info)
        return None if derived is None else cls(derived)

    def __repr__(self) -> str:
        return f"{type(self).__name__}(<key hidden>)"

    def encrypt(
        self,
        organization_id: UUID,
        server_id: UUID,
        user_id: UUID,
        connection_id: UUID,
        held: Tokens,
    ) -> bytes:
        content = {
            "b": [str(one) for one in (organization_id, server_id, user_id, connection_id)],
            "a": held.access.get_secret_value(),
            "r": None if held.refresh is None else held.refresh.get_secret_value(),
            "e": None if held.expires_at is None else held.expires_at.isoformat(),
        }
        return self._fernet.encrypt(json.dumps(content).encode("utf-8"))

    def decrypt(
        self,
        organization_id: UUID,
        server_id: UUID,
        user_id: UUID,
        connection_id: UUID,
        ciphertext: bytes | memoryview,
    ) -> Tokens:
        try:
            content = json.loads(self._fernet.decrypt(bytes(ciphertext)))
            bound = [str(one) for one in (organization_id, server_id, user_id, connection_id)]
            if content["b"] != bound:
                raise UndecryptableSecret()
            return Tokens(
                SecretStr(content["a"]),
                None if content["r"] is None else SecretStr(content["r"]),
                None if content["e"] is None else datetime.fromisoformat(content["e"]),
            )
        except (InvalidToken, ValueError, TypeError, KeyError):
            raise UndecryptableSecret() from None
