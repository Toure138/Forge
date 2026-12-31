"""The emails that wait for their person and the rules that send some (spec 045), encrypted, and the
traces of those that left (spec 041, plan P7 and P13; ADR-0034, points 2 and 6). Each key is derived
from that of the Google tokens, with a label of its own."""

import base64
import hmac
import secrets
from hashlib import sha256
from typing import Final, Self
from uuid import UUID

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.core.config import Settings

_NONCE: Final = 12


class EmailSeal:
    def __init__(self, content_key: bytes, trace_key: bytes) -> None:
        """`content_key`: of the batches, or of the rules (`from_settings`)."""
        self._content, self._trace = AESGCM(content_key), trace_key

    def __repr__(self) -> str:
        return "EmailSeal()"

    @classmethod
    def from_settings(cls, settings: Settings, *, rules: bool = False) -> Self | None:
        secret = settings.drive_token_encryption_key
        if secret is None:
            return None
        try:
            raw = base64.urlsafe_b64decode(secret.get_secret_value())
        except ValueError:
            return None
        if len(raw) != 32:
            return None

        def derive(info: bytes) -> bytes:
            return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=info).derive(raw)

        content = b"forge/email-rule/v1" if rules else b"forge/email-content/v1"
        return cls(derive(content), derive(b"forge/email-trace/v1"))

    def close(self, user_id: UUID, batch_id: UUID, content: bytes) -> bytes:
        """Bound to the person and to the batch: moved to another row, it no longer opens."""
        nonce = secrets.token_bytes(_NONCE)
        return nonce + self._content.encrypt(nonce, content, user_id.bytes + batch_id.bytes)

    def open(self, user_id: UUID, batch_id: UUID, sealed: bytes) -> bytes | None:
        bound = user_id.bytes + batch_id.bytes
        try:
            return self._content.decrypt(sealed[:_NONCE], sealed[_NONCE:], bound)
        except (InvalidTag, ValueError):
            return None

    def trace(self, user_id: UUID, *parts: str) -> bytes:
        """The same for the same email of the same person, and nothing that can be read back."""
        told = b"".join(_digest(part) for part in parts)
        return hmac.new(self._trace, user_id.bytes + told, sha256).digest()


def _digest(part: str) -> bytes:
    return sha256(part.encode("utf-8", "surrogatepass")).digest()
