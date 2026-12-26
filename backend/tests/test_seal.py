"""The seal of a workflow result (spec 022, T005; plan P1; FR-12, H1, AC-7).

Forge does not keep a result: it seals the one it sends to the page, for this run, this person and
this organization, and recognizes it when the page sends it back. Any change, or the same result in
another context, is refused; without the installation's key, nothing is sealed.
"""

import uuid
from typing import Any

import pytest
from cryptography.fernet import Fernet

from app.core.config import Settings
from app.core.seal import SealKey, check, seal
from app.schemas.workflows import WorkflowFinal

KEY = Fernet.generate_key().decode()

RUN, USER, ORG = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()


def result(**fields: Any) -> WorkflowFinal:
    values: dict[str, Any] = {
        "text": "# Bilan\n\n| Mois | Loyer |\n|---|---|\n| Janvier | 1 200 |\n\nTrois mois [1]",
        "outcome": "answered",
        "citations": [],
        "readings": [],
        "limits": [],
        "incomplete": False,
        "truncated": False,
        "failed_step": None,
        "cost_usd": 0.0123,
    }
    return WorkflowFinal.model_validate(values | fields)


def settings(drive_key: str | None = KEY) -> Settings:
    return Settings(_env_file=None, drive_token_encryption_key=drive_key)  # type: ignore[call-arg, arg-type]


def key() -> SealKey:
    found = SealKey.from_settings(settings())
    assert found is not None
    return found


def sealed(final: WorkflowFinal, **context: Any) -> WorkflowFinal:
    ids = {"run_id": RUN, "user_id": USER, "organization_id": ORG} | context
    return final.model_copy(update={"seal": seal(final, key=key(), **ids)})


def checked(final: WorkflowFinal, **context: Any) -> bool:
    ids = {"run_id": RUN, "user_id": USER, "organization_id": ORG} | context
    return check(final, key=key(), **ids)


def test_same_result_is_recognized_also_after_a_round_trip() -> None:
    final = sealed(result())
    assert final.seal is not None and len(final.seal) <= 128
    assert checked(final)
    # What the page sends back: the JSON it received, read again.
    back = WorkflowFinal.model_validate_json(final.model_dump_json())
    assert checked(back)
    # The seal does not depend on itself, nor on the order of the fields.
    assert seal(back, key=key(), run_id=RUN, user_id=USER, organization_id=ORG) == final.seal


@pytest.mark.parametrize(
    "changed",
    [
        {"text": "# Bilan\n\n| Mois | Loyer |\n|---|---|\n| Janvier | 1 201 |\n\nTrois mois [1]"},
        {"incomplete": True, "limits": ["cost"]},
        {"cost_usd": 0.0124},
        {"outcome": "no_documents"},
    ],
    ids=["one_character", "flags", "cost", "outcome"],
)
def test_a_changed_result_is_refused(changed: dict[str, Any]) -> None:
    final = sealed(result())
    assert not checked(final.model_copy(update=changed))


@pytest.mark.parametrize("other", ["run_id", "user_id", "organization_id"])
def test_another_context_is_refused(other: str) -> None:
    """A seal copied into another run, another person's session or another organization."""
    final = sealed(result())
    assert not checked(final, **{other: uuid.uuid4()})


def test_missing_wrong_or_foreign_seal_is_refused() -> None:
    final = result()
    assert not checked(final)  # never sealed
    assert not checked(final.model_copy(update={"seal": "v1.AAAA"}))
    assert not checked(final.model_copy(update={"seal": "v1.é" + "A" * 40}))  # not even ASCII
    # Sealed with another key: another installation.
    other = SealKey.from_settings(settings(Fernet.generate_key().decode()))
    assert other is not None
    foreign = seal(final, key=other, run_id=RUN, user_id=USER, organization_id=ORG)
    assert not checked(final.model_copy(update={"seal": foreign}))


@pytest.mark.parametrize("value", [None, "", "canary-not-a-fernet-key-0123456789"])
def test_no_key_no_seal(value: str | None) -> None:
    """Without a valid key, nothing is sealed: sending is then unavailable, as Drive is."""
    assert SealKey.from_settings(settings(value)) is None


def test_the_key_is_never_shown() -> None:
    assert KEY not in repr(key())
    assert KEY not in str(key())
