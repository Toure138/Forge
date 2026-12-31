"""Private attachment upload checks (spec 017, T005)."""

from collections.abc import AsyncIterator
from pathlib import Path
from urllib.parse import quote

import pytest

from app.core.config import Settings
from app.core.errors import ApiError
from app.services import attachments
from app.services.storage import OriginalStore
from tests.db.conftest import insert, org_row, set_context
from tests.services.test_search import as_user


def headers(
    name: str, size: int, level: str = "standard", reading: str | None = "indexed"
) -> dict[str, str]:
    """`reading`: that of the spec 017, asked for in so many words since the 047; None: not said."""
    given = {} if reading is None else {"x-attachment-reading": reading}
    return given | {
        "x-file-name": quote(name),
        "content-length": str(size),
        "x-attachment-level": level,
    }


def test_attachment_headers_are_bounded_and_level_required() -> None:
    settings = Settings(_env_file=None)
    for fields, code in (
        (headers("file.pdf", 21 * 1024 * 1024), "file_too_large"),
        (headers("file.pdf", 1, ""), "attachment_level_required"),
        (headers("file.pdf", 1, "private"), "attachment_level_required"),
    ):
        with pytest.raises(ApiError) as refused:
            attachments.read_headers(fields, settings)
        assert refused.value.code == code
    name = "../<img>.pdf"
    upload = attachments.read_headers(headers(name, 3), settings)
    assert upload.file.name == name and upload.level == "standard"


@pytest.mark.parametrize(
    "name,body,code",
    [
        ("program.pdf", b"MZ executable", "file_type_mismatch"),
        ("binary.txt", b"\x00\xff\xfe", "invalid_text_file"),
    ],
)
async def test_invalid_attachment_body_leaves_no_files(
    tmp_path: Path,
    name: str,
    body: bytes,
    code: str,
) -> None:
    settings = Settings(_env_file=None)
    store = OriginalStore(tmp_path / "originals", tmp_path / "staging")
    upload = attachments.read_headers(headers(name, len(body)), settings)

    async def content() -> AsyncIterator[bytes]:
        yield body

    with pytest.raises(ApiError) as refused:
        await attachments.receive_checked(content(), upload, store, settings)
    assert refused.value.code == code
    assert list(store.staging.glob("*")) == []
    assert list(store.root.glob("**/*")) == []


async def test_attachment_count_personal_and_organization_quota(world, request_db_factory) -> None:
    conversations = {}
    for person, size in ((world.carole, 40), (world.alice, 60)):
        set_context(world.conn, org=world.acme, user=person.id)
        conversation = org_row("conversations", world.acme, person.id, agent_name="rag")
        insert(world.conn, "conversations", conversation)
        insert(
            world.conn,
            "documents",
            org_row(
                "documents",
                world.acme,
                person.id,
                conversation_id=conversation["id"],
                knowledge_base_id=None,
                attachment_level="standard",
                size_bytes=size,
            ),
        )
        conversations[person.id] = conversation["id"]
        world.conn.commit()
    settings = Settings(
        _env_file=None,
        attachment_max_per_conversation=1,
        attachment_personal_quota_bytes=50,
        organization_storage_quota_bytes=110,
    )
    audit_before = world.audit(world.acme)
    async with request_db_factory() as db:
        await as_user(db, world.carole, world.acme)
        with pytest.raises(ApiError) as refused:
            await attachments.check_room(db, conversations[world.carole.id], 1, settings)
        assert refused.value.code == "too_many_attachments"
        with pytest.raises(ApiError) as refused:
            await attachments.check_room(db, None, 11, settings)
        assert refused.value.code == "attachment_quota_full"
        assert (refused.value.used_bytes, refused.value.limit_bytes) == (40, 50)
        larger_personal = settings.model_copy(update={"attachment_personal_quota_bytes": 100})
        with pytest.raises(ApiError) as refused:
            await attachments.check_room(db, None, 11, larger_personal)
        assert refused.value.code == "storage_full"
        await attachments.check_room(db, None, 10, settings)
    assert world.audit(world.acme) == audit_before
