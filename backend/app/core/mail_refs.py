"""Run-scoped opaque IDs and encrypted references of the items of a person's own source: emails
(spec 023, P6) and events (spec 029, P6). Each source has its own keys and its own form of ID."""

import base64
import hashlib
import hmac
import json
from typing import ClassVar, Self
from uuid import UUID

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.core.config import Settings
from app.drive.calendar import is_event_ref
from app.drive.gmail import is_gmail_id


class MailRefs:
    label: ClassVar[str] = "mail"

    @staticmethod
    def valid(value: object) -> bool:
        return is_gmail_id(value)

    def __init__(self, id_key: bytes, ref_key: bytes) -> None:
        self._id_key = id_key
        self._fernet = Fernet(base64.urlsafe_b64encode(ref_key))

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

        def derive(info: bytes) -> bytes:
            return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=info).derive(raw)

        return cls(*(derive(f"forge/{cls.label}-{key}/v1".encode()) for key in ("id", "ref")))

    def email_id(self, run_id: UUID, source_id: str) -> UUID:
        if not self.valid(source_id):
            raise ValueError("invalid source identifier")
        digest = hmac.new(self._id_key, run_id.bytes + source_id.encode("ascii"), hashlib.sha256)
        return UUID(bytes=digest.digest()[:16])

    def seal_ref(self, user_id: UUID, run_id: UUID, source_id: str) -> str:
        if not self.valid(source_id):
            raise ValueError("invalid source identifier")
        data = json.dumps({"u": str(user_id), "r": str(run_id), "m": source_id})
        return self._fernet.encrypt(data.encode()).decode("ascii")

    def open_ref(self, user_id: UUID, run_id: UUID, ref: str) -> str | None:
        try:
            data = json.loads(self._fernet.decrypt(ref.encode("ascii")))
        except (InvalidToken, ValueError, TypeError, RecursionError):
            return None
        if (
            isinstance(data, dict)
            and data.get("u") == str(user_id)
            and data.get("r") == str(run_id)
            and self.valid(data.get("m"))
        ):
            return str(data["m"])
        return None


class CalendarRefs(MailRefs):
    label = "calendar"

    @staticmethod
    def valid(value: object) -> bool:
        return is_event_ref(value)
