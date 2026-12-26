"""The seal of a workflow result (spec 022, plan P1; FR-12, H1).

Forge keeps no result once a run is over (spec 018, FR-34): to send one to Google, the page sends
back the result it received. Forge recognizes it by its seal, an HMAC-SHA256 that it computed when
it sent the result: over the canonical JSON of `WorkflowFinal` without `seal`, with the run, the
person and the organization. A changed character, another run, another person or another
organization: the seal no longer matches.

The key is derived (HKDF-SHA256, its own `info`) from `DRIVE_TOKEN_ENCRYPTION_KEY`: never the key
of the tokens itself. Without a valid key, nothing is sealed and sending is unavailable, as Drive
is. A seal is never logged.
"""

import base64
import hashlib
import hmac
import json
from typing import TYPE_CHECKING, Final, Self
from uuid import UUID

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.schemas.workflows import WorkflowFinal

if TYPE_CHECKING:
    from app.core.config import Settings

SEAL_INFO: Final = b"forge/result-seal/v1"
_VERSION: Final = "v1."


class SealKey:
    """The key of the seals of this installation. Its representation shows nothing of it."""

    __slots__ = ("_key",)

    def __init__(self, key: bytes) -> None:
        self._key = key

    @classmethod
    def from_settings(cls, settings: "Settings") -> Self | None:
        """The key derived from `DRIVE_TOKEN_ENCRYPTION_KEY`, or None when that key is missing or
        is not a Fernet key: nothing is then sealed, and nothing is raised."""
        secret = settings.drive_token_encryption_key
        if secret is None:
            return None
        material = secret.get_secret_value()
        try:
            Fernet(material)  # 32 url-safe base64-encoded bytes, or ValueError
        except ValueError:
            return None
        hkdf = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=SEAL_INFO)
        return cls(hkdf.derive(base64.urlsafe_b64decode(material)))

    def __repr__(self) -> str:
        return f"{type(self).__name__}(<key hidden>)"

    __str__ = __repr__

    def digest(self, message: bytes) -> bytes:
        return hmac.new(self._key, message, hashlib.sha256).digest()


def seal(
    payload: WorkflowFinal, *, key: SealKey, run_id: UUID, user_id: UUID, organization_id: UUID
) -> str:
    """The seal of `payload` for this run, person and organization; its own `seal` is ignored."""
    message = _canonical(payload, run_id=run_id, user_id=user_id, organization_id=organization_id)
    return _VERSION + base64.urlsafe_b64encode(key.digest(message)).decode("ascii").rstrip("=")


def check(
    payload: WorkflowFinal, *, key: SealKey, run_id: UUID, user_id: UUID, organization_id: UUID
) -> bool:
    """Whether `payload.seal` is the seal of `payload` for this run, person and organization."""
    given = payload.seal
    if given is None:
        return False
    expected = seal(
        payload, key=key, run_id=run_id, user_id=user_id, organization_id=organization_id
    )
    return hmac.compare_digest(expected.encode("ascii"), given.encode("utf-8"))


def _canonical(
    payload: WorkflowFinal, *, run_id: UUID, user_id: UUID, organization_id: UUID
) -> bytes:
    """Sorted keys, compact separators: the same bytes whatever the order the page sends."""
    document = {
        "organization_id": str(organization_id),
        "result": payload.model_dump(mode="json", exclude={"seal"}),
        "run_id": str(run_id),
        "user_id": str(user_id),
    }
    text = json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return text.encode("utf-8")
