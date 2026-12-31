"""The public data for the interface (spec 051, plan P2): the switch of an organization, what may be
taken, and where it comes from."""

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from typing import Final
from uuid import UUID

from sqlalchemy import select, update

from app.core.authz import OrgContext
from app.core.config import Settings
from app.core.errors import ApiError
from app.db import tables
from app.db.context import RequestDb
from app.public_data import download
from app.public_data.client import PAGE_SIZE
from app.public_data.reading import Dataset, Found, Preview, PublicDataError, PublicFile
from app.schemas.public_data import (
    PublicDatasetHit,
    PublicDatasets,
    PublicDatasetView,
    PublicFileChoice,
    PublicFileProblem,
    PublicFileView,
    PublicOrigin,
    PublicPreview,
)
from app.services import audit, documents
from app.services.file_checks import FileCheckError, check_file_name, media_type_for

logger = logging.getLogger("forge.public_data")
MAX_NAME: Final = 150


def require_enabled(ctx: OrgContext, settings: Settings) -> None:
    """FR-10: read again at each call, so a change holds at once."""
    if not (settings.public_data_enabled and ctx.public_data):
        raise ApiError(403, "public_data_disabled", "Public data is turned off.")


@contextmanager
def refusals() -> Iterator[None]:
    """A closed error for each failure; only its kind is written to the log (AC-11)."""
    try:
        yield
    except PublicDataError as error:
        logger.warning("public_data_failed kind=%s", error.kind)
        match error.kind:
            case "timeout":
                refused = ApiError(504, "public_data_timeout", "The public service took too long.")
            case "not_found":
                refused = file_not_found()
            case "elsewhere":
                refused = ApiError(
                    422, "public_file_elsewhere", "This file is not on data.gouv.fr itself."
                )
            case "too_large":
                refused = documents.file_too_large()
            case "unreachable":
                refused = ApiError(
                    502, "public_data_unreachable", "The public service does not answer."
                )
        raise refused from None


def file_not_found() -> ApiError:
    return ApiError(404, "public_file_not_found", "Public file or dataset not found.")


def results(found: Found, page: int) -> PublicDatasets:
    return PublicDatasets(
        total=found.total,
        page=page,
        has_more=page * PAGE_SIZE < found.total and len(found.datasets) > 0,
        datasets=[
            PublicDatasetHit(id=one.id, title=one.title, publisher=one.publisher)
            for one in found.datasets
        ],
    )


def view(about: Dataset, files: tuple[PublicFile, ...], settings: Settings) -> PublicDatasetView:
    return PublicDatasetView(
        id=about.id,
        title=about.title,
        publisher=about.publisher,
        description=about.description,
        updated_at=about.updated_at,
        license=about.license,
        address=about.address,
        files=[
            PublicFileView(
                id=one.id,
                title=one.title,
                format=one.format,
                size_bytes=one.size_bytes,
                problem=problem(one, settings),
            )
            for one in files
        ],
    )


def previewed(found: Preview | None) -> PublicPreview:
    if found is None:
        return PublicPreview(columns=[], rows=[], total_rows=None)
    return PublicPreview(
        columns=list(found.columns),
        rows=[list(row) for row in found.rows],
        total_rows=found.total_rows,
    )


def file_name(file: PublicFile) -> str | None:
    """Its title, with the extension of its format; None: Forge does not read this format. The
    title is untrusted: one that is not a safe name is replaced."""
    title = file.title[:MAX_NAME].replace("/", "-").replace("\\", "-")
    for name in (title, f"{title}.{file.format}", f"donnees-publiques.{file.format}"):
        try:
            checked = check_file_name(name)
            media_type_for(checked)
        except FileCheckError:
            continue
        return checked
    return None


def problem(file: PublicFile, settings: Settings) -> PublicFileProblem | None:
    if file_name(file) is None:
        return "format"
    try:
        download.checked(file.address)
    except PublicDataError:
        return "elsewhere"
    if file.size_bytes is not None and file.size_bytes > settings.attachment_max_file_bytes:
        return "too_large"
    return None


def origin(about: Dataset, choice: PublicFileChoice, now: datetime) -> PublicOrigin:
    return PublicOrigin(
        publisher=about.publisher,
        dataset=about.title,
        address=about.address,
        updated_at=about.updated_at,
        license=about.license,
        taken_at=now,
        dataset_id=choice.dataset_id,
        file_id=choice.file_id,
    )


async def change(db: RequestDb, *, enabled: bool, now: datetime) -> None:
    """FR-10; nothing changed, nothing written."""
    organization_id: UUID | None = db.organization_id
    if organization_id is None:
        raise RuntimeError("the setting needs the active organization (set_organization)")
    o = tables.organizations
    mine = o.c.id == organization_id
    before = await db.connection.scalar(select(o.c.public_data).where(mine).with_for_update())
    if before == enabled:
        return
    await db.connection.execute(update(o).where(mine).values(public_data=enabled))
    await audit.record(
        db,
        action="organization.public_data_changed",
        outcome="success",
        now=now,
        target_type="organization",
        target_id=str(organization_id),
        details={"enabled": enabled},
    )
