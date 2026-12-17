"""Knowledge bases: API contract (spec 004, T020; plan « Schémas Pydantic »).

FR-1 (name), FR-5 (base roles and permissions), FR-10 (the administration view carries no document
name), FR-55 (a level is chosen at creation, with no default), AC-1, AC-14. The literals mirror
`app/core/authz.py` (roles, permissions) and the CHECK constraints of `app/db/tables.py`.
"""

from datetime import UTC, datetime
from typing import Any, get_args
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.core import authz
from app.db import tables
from app.schemas import knowledge_bases as kb
from app.schemas.drive import DriveMountsSummary
from app.schemas.knowledge_bases import (
    KnowledgeBaseAdminItem,
    KnowledgeBaseCreate,
    KnowledgeBaseDetail,
    KnowledgeBaseLevelUpdate,
    KnowledgeBaseMember,
    KnowledgeBaseMemberAdd,
    KnowledgeBaseMemberUpdate,
    KnowledgeBaseRename,
    KnowledgeBaseSummary,
)

NOW = datetime(2026, 12, 4, 9, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    "body",
    [
        {"name": "Contrats"},
        {"name": "Contrats", "level": None},
        {"name": "Contrats", "level": ""},
        {"name": "Contrats", "level": "secret"},
    ],
    ids=["missing", "null", "empty", "unknown"],
)
def test_create_requires_level(body: dict[str, Any]) -> None:
    """AC-1, FR-55: the level is chosen by the creator; there is no default."""
    with pytest.raises(ValidationError, match="level"):
        KnowledgeBaseCreate.model_validate(body)


@pytest.mark.parametrize("level", ["standard", "confidential"])
def test_create_accepts_each_level(level: str) -> None:
    created = KnowledgeBaseCreate.model_validate({"name": "Contrats", "level": level})
    assert (created.name, created.level) == ("Contrats", level)
    assert KnowledgeBaseCreate.model_fields["level"].is_required()


def test_create_refuses_unknown_fields() -> None:
    with pytest.raises(ValidationError, match="extra_forbidden"):
        KnowledgeBaseCreate.model_validate(
            {"name": "Contrats", "level": "standard", "owner_id": str(uuid4())}
        )


@pytest.mark.parametrize("schema", [KnowledgeBaseCreate, KnowledgeBaseRename])
@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Contrats", "Contrats"),
        ("  Contrats  ", "Contrats"),  # stripped before the length check
        ("x", "x"),
        ("x" * 100, "x" * 100),
        (" " + "x" * 100 + " ", "x" * 100),
        ("", None),
        ("   ", None),  # blank: refused like empty
        ("x" * 101, None),
    ],
    ids=["plain", "stripped", "one", "hundred", "hundred_stripped", "empty", "blank", "too_long"],
)
def test_name_bounds_and_strip(schema: Any, name: str, expected: str | None) -> None:
    """FR-1: a name of 1 to 100 characters, blanks removed at both ends (same bounds as the CHECK
    constraint `ck_knowledge_bases_name_length`)."""
    body = {"name": name, "level": "standard"} if schema is KnowledgeBaseCreate else {"name": name}
    if expected is None:
        with pytest.raises(ValidationError, match="name"):
            schema.model_validate(body)
    else:
        assert schema.model_validate(body).name == expected


def test_role_and_permission_literals_mirror_authz() -> None:
    """The contract mirrors `authz.py`, the only place that gives the base roles a meaning."""
    assert set(get_args(kb.KnowledgeBaseRoleName)) == {r.value for r in authz.KnowledgeBaseRole}
    assert set(get_args(kb.KnowledgeBasePermission)) == set(authz.KNOWLEDGE_BASE_PERMISSIONS)
    assert len(get_args(kb.KnowledgeBasePermission)) == len(authz.KNOWLEDGE_BASE_PERMISSIONS)


def test_role_check_in_tables_mirrors_authz() -> None:
    """The CHECK constraints of `knowledge_bases.level` and `knowledge_base_members.role`."""
    assert get_args(kb.KnowledgeBaseRoleName) == tables.KNOWLEDGE_BASE_ROLE_VALUES
    assert {r.value for r in authz.KnowledgeBaseRole} == set(tables.KNOWLEDGE_BASE_ROLE_VALUES)
    assert get_args(kb.KnowledgeBaseLevel) == tables.KNOWLEDGE_BASE_LEVEL_VALUES


def test_admin_item_has_no_document_field() -> None:
    """AC-14, FR-10: the administration view has exactly these fields, none of them a document
    (no name, no passage, no excerpt); its members are the members of the base."""
    assert set(KnowledgeBaseAdminItem.model_fields) == {
        "id",
        "name",
        "level",
        "members",
        "document_count",
        "size_bytes",
        "created_at",
        "ownerless",
        "drive_mounts",  # spec 006 (FR-16): how many, in which state; never a name
    }
    assert set(DriveMountsSummary.model_fields) == {"count", "statuses"}
    assert set(KnowledgeBaseMember.model_fields) == {
        "user_id",
        "name",
        "email",
        "role",
        "added_as_admin_at",
    }
    item = KnowledgeBaseAdminItem(
        id=uuid4(),
        name="RH",
        level="confidential",
        members=[
            KnowledgeBaseMember(
                user_id=uuid4(),
                name="Alice Martin",
                email="alice@acme.example",
                role="owner",
                added_as_admin_at=None,
            )
        ],
        document_count=2,
        size_bytes=2048,
        created_at=NOW,
        ownerless=False,
        drive_mounts=DriveMountsSummary(
            count=1, statuses={"up_to_date": 1, "syncing": 0, "delayed": 0, "suspended": 0}
        ),
    )
    assert item.model_dump()["members"][0]["role"] == "owner"


def test_summary_and_detail_fields() -> None:
    """FR-4: my bases with my role, their level and their number of documents; the detail adds
    the creation date and my permissions in the base."""
    assert set(KnowledgeBaseSummary.model_fields) == {
        "id",
        "name",
        "level",
        "my_role",
        "document_count",
    }
    assert set(KnowledgeBaseDetail.model_fields) == set(KnowledgeBaseSummary.model_fields) | {
        "created_at",
        "permissions",
    }
    detail = KnowledgeBaseDetail(
        id=uuid4(),
        name="Contrats",
        level="standard",
        my_role="reader",
        document_count=0,
        created_at=NOW,
        permissions=["kb:read"],
    )
    assert detail.permissions == ["kb:read"]
    with pytest.raises(ValidationError):
        KnowledgeBaseDetail.model_validate(
            detail.model_dump() | {"permissions": ["knowledge_bases:use"]}
        )


@pytest.mark.parametrize(
    ("schema", "body", "valid"),
    [
        (KnowledgeBaseLevelUpdate, {"level": "confidential"}, True),
        (KnowledgeBaseLevelUpdate, {}, False),
        (KnowledgeBaseLevelUpdate, {"level": "secret"}, False),
        (KnowledgeBaseMemberAdd, {"email": "eve@acme.example", "role": "reader"}, True),
        (KnowledgeBaseMemberAdd, {"email": "eve@acme.example"}, False),
        (KnowledgeBaseMemberAdd, {"email": "eve@acme.example", "role": "admin"}, False),
        (KnowledgeBaseMemberAdd, {"email": "not an address", "role": "reader"}, False),
        (KnowledgeBaseMemberAdd, {"email": "e@" + "x" * 315 + ".fr", "role": "reader"}, True),
        (KnowledgeBaseMemberAdd, {"email": "e@" + "x" * 316 + ".fr", "role": "reader"}, False),
        (KnowledgeBaseMemberUpdate, {"role": "editor"}, True),
        (KnowledgeBaseMemberUpdate, {"role": "guest"}, False),
    ],
    ids=lambda v: getattr(v, "__name__", None) or str(v)[:40],
)
def test_request_bodies(schema: Any, body: dict[str, Any], valid: bool) -> None:
    """Request bodies refuse a missing or unknown level or role, and any other field."""
    if valid:
        schema.model_validate(body)
        with pytest.raises(ValidationError, match="extra_forbidden"):
            schema.model_validate(body | {"unexpected": 1})
    else:
        with pytest.raises(ValidationError):
            schema.model_validate(body)
