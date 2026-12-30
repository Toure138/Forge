"""Opaque references belong to one person and run (spec 023, T012)."""

from dataclasses import asdict, fields
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet

from app.core.config import Settings
from app.core.mail_refs import MailRefs
from app.services.personal_access import FoundItem

KEY = Fernet.generate_key().decode()


def keys(key: str | None = KEY) -> MailRefs | None:
    return MailRefs.from_settings(Settings(_env_file=None, drive_token_encryption_key=key))  # type: ignore[call-arg, arg-type]


def test_refs_are_opaque_and_bound() -> None:
    refs = keys()
    assert refs is not None
    run, user = uuid4(), uuid4()
    gmail_id = "private-gmail-identifier"
    email_id = refs.email_id(run, gmail_id)
    ref = refs.seal_ref(user, run, gmail_id)
    assert email_id == refs.email_id(run, gmail_id)
    assert email_id != refs.email_id(uuid4(), gmail_id)
    assert refs.open_ref(user, run, ref) == gmail_id
    assert refs.open_ref(uuid4(), run, ref) is None
    assert refs.open_ref(user, uuid4(), ref) is None
    assert refs.open_ref(user, run, ref[:-10]) is None
    assert refs.open_ref(user, run, "é") is None
    found = FoundItem(email_id, ref)
    assert {field.name for field in fields(found)} == {"email_id", "ref", "characters"}
    assert gmail_id not in str(asdict(found))
    assert ref not in repr(found)


@pytest.mark.parametrize("key", [None, "", "invalid"])
def test_missing_or_invalid_key(key: str | None) -> None:
    assert keys(key) is None
