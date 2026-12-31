"""MCP secrets, encrypted with a domain-specific key and bound to the server row (P5); and the
passwords of the databases (spec 052, FR-5), likewise with a key of their own."""

import base64
import json
from typing import ClassVar, Self
from uuid import UUID

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from pydantic import ConfigDict, SecretStr, TypeAdapter

from app.core.config import Settings
from app.schemas.data_sources import Password
from app.schemas.tool_servers import SecretInput

SECRET_INFO = b"forge/tool-server-secret/v1"
SECRET_VALIDATOR: TypeAdapter[SecretStr] = TypeAdapter(
    SecretInput, config=ConfigDict(hide_input_in_errors=True)
)


class UndecryptableSecret(Exception):
    """The encrypted value cannot be used; no key, secret or ciphertext in the error."""

    def __init__(self) -> None:
        super().__init__("Tool server secret is unavailable.")


class SecretCipher:
    __slots__ = ("_fernet",)
    info: ClassVar[bytes] = SECRET_INFO
    accepted: ClassVar[TypeAdapter[SecretStr]] = SECRET_VALIDATOR

    def __init__(self, fernet: Fernet) -> None:
        self._fernet = fernet

    @classmethod
    def from_settings(cls, settings: Settings) -> Self | None:
        secret = settings.drive_token_encryption_key
        if secret is None:
            return None
        material = secret.get_secret_value()
        try:
            Fernet(material)
            raw = base64.urlsafe_b64decode(material)
        except (ValueError, TypeError):
            return None
        hkdf = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=cls.info)
        return cls(Fernet(base64.urlsafe_b64encode(hkdf.derive(raw))))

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
